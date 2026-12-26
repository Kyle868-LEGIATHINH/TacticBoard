"""Stockfish UCI adapter with safe fallback to the built-in engine.

Stockfish is launched as a child process. One adapter instance owns exactly one
Stockfish process and is intended to be used by one analysis task at a time;
concurrent tasks must create separate adapters. The adapter restarts a crashed
process automatically on the next request.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    AnalysisLine,
    EngineAnalysis,
    EngineBase,
    normalize_engine_name,
    select_engine,
)
from ..board import Board
from ..constants import START_FEN
from ..search import Searcher, SearchResult, format_score
from chess_project.i18n import t

CONFIG_CANDIDATES = (
    Path(__file__).resolve().parent.parent.parent / "stockfish.json",
    Path.cwd() / "stockfish.json",
    Path.home() / ".config" / "neon-chess" / "stockfish.json",
)


class StockfishUnavailable(RuntimeError):
    """Raised when no usable Stockfish binary can be found or started."""


def default_threads() -> int:
    try:
        cores = int(os.cpu_count() or 2)
    except (TypeError, ValueError):
        cores = 2
    return max(1, cores // 2)


DEFAULT_HASH_MB = 128


@dataclass(slots=True)
class StockfishConfig:
    binary: str | None = None
    threads: int = field(default_factory=default_threads)
    hash_mb: int = DEFAULT_HASH_MB
    default_movetime_ms: int = 500
    default_depth: int = 12


@dataclass(slots=True)
class StockfishStrength:
    """UI-agnostic strength configuration for one Stockfish engine."""

    mode: str = "full"
    elo: int = 1600
    skill: int = 10
    depth: int | None = None
    movetime_ms: int | None = None
    threads: int = 0
    hash_mb: int = DEFAULT_HASH_MB

    def resolved_threads(self) -> int:
        return max(1, int(self.threads)) if self.threads and int(self.threads) > 0 else default_threads()

    def resolved_hash_mb(self) -> int:
        return max(1, int(self.hash_mb)) if self.hash_mb and int(self.hash_mb) > 0 else DEFAULT_HASH_MB

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "elo": int(self.elo),
            "skill": int(self.skill),
            "depth": int(self.depth) if self.depth else None,
            "movetime_ms": int(self.movetime_ms) if self.movetime_ms else None,
            "threads": int(self.threads),
            "hash_mb": int(self.hash_mb),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "StockfishStrength":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("mode") or "full").strip().lower()
        if mode not in {"elo", "skill", "full"}:
            mode = "full"
        def _optional_int(key: str) -> int | None:
            value = data.get(key)
            if value in (None, "", 0, "0"):
                return None
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                return None
            return parsed if parsed > 0 else None
        return cls(
            mode=mode,
            elo=int(data.get("elo") or 1600),
            skill=max(0, min(20, int(data.get("skill") if data.get("skill") is not None else 10))),
            depth=_optional_int("depth"),
            movetime_ms=_optional_int("movetime_ms"),
            threads=max(0, int(data.get("threads") or 0)),
            hash_mb=max(1, int(data.get("hash_mb") or DEFAULT_HASH_MB)),
        )


@dataclass(slots=True)
class StockfishBinaryInfo:
    """Metadata read from one Stockfish binary during the UCI handshake."""

    name: str
    path: str
    source: str = ""
    options: dict[str, dict[str, Any]] = field(default_factory=dict)
    elo_min: int | None = None
    elo_max: int | None = None
    skill_min: int = 0
    skill_max: int = 20

    @property
    def display_name(self) -> str:
        return self.name or Path(self.path).name or "Stockfish"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.display_name,
            "path": self.path,
            "source": self.source,
            "options": self.options,
            "elo_min": self.elo_min,
            "elo_max": self.elo_max,
            "skill_min": self.skill_min,
            "skill_max": self.skill_max,
        }


EngineLine = AnalysisLine

_PROBE_CACHE: dict[tuple[str, int, int], StockfishBinaryInfo | None] = {}
_PROBE_LOCK = threading.Lock()


def _parse_uci_option_lines(lines: list[str]) -> dict[str, dict[str, Any]]:
    options: dict[str, dict[str, Any]] = {}
    for line in lines:
        if not line.startswith("option name "):
            continue
        rest = line[len("option name "):]
        if " type " not in rest:
            continue
        name, tail = rest.split(" type ", 1)
        parts = tail.split()
        if not parts:
            continue
        option: dict[str, Any] = {"type": parts[0]}
        for token, key in ((" default ", "default"), (" min ", "min"), (" max ", "max")):
            if token in line:
                value = line.split(token, 1)[1].split(" ", 1)[0]
                try:
                    option[key] = int(value)
                except ValueError:
                    option[key] = value
        options[name.strip()] = option
    return options


def _parse_uci_id_name(lines: list[str]) -> str:
    for line in lines:
        if line.startswith("id name "):
            return line[len("id name "):].strip()
    return ""


def _binary_info_from_lines(
    binary: str,
    lines: list[str],
    *,
    source: str = "",
    preferred_name: str = "",
) -> StockfishBinaryInfo:
    options = _parse_uci_option_lines(lines)
    detected = _parse_uci_id_name(lines) or preferred_name or Path(binary).name or "Stockfish"
    elo = options.get("UCI_Elo") or {}
    skill = options.get("Skill Level") or {}
    elo_min = int(elo["min"]) if isinstance(elo.get("min"), int) else None
    elo_max = int(elo["max"]) if isinstance(elo.get("max"), int) else None
    skill_min = int(skill["min"]) if isinstance(skill.get("min"), int) else 0
    skill_max = int(skill["max"]) if isinstance(skill.get("max"), int) else 20
    return StockfishBinaryInfo(
        name=detected,
        path=str(Path(binary).expanduser()),
        source=source,
        options=options,
        elo_min=elo_min,
        elo_max=elo_max,
        skill_min=skill_min,
        skill_max=skill_max,
    )


def probe_stockfish_binary(
    binary: str | Path,
    *,
    timeout: float = 4.0,
    source: str = "",
    preferred_name: str = "",
    use_cache: bool = True,
) -> StockfishBinaryInfo | None:
    """Run only a UCI handshake (uci -> uciok -> quit) and cache the result."""
    path = Path(binary).expanduser()
    try:
        if not path.is_file() or not os.access(path, os.X_OK):
            return None
        stat = path.stat()
    except OSError:
        return None
    cache_key = (str(path.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    if use_cache:
        with _PROBE_LOCK:
            if cache_key in _PROBE_CACHE:
                cached = _PROBE_CACHE[cache_key]
                if cached is None:
                    return None
                return StockfishBinaryInfo(
                    name=cached.name,
                    path=cached.path,
                    source=source or cached.source,
                    options=dict(cached.options),
                    elo_min=cached.elo_min,
                    elo_max=cached.elo_max,
                    skill_min=cached.skill_min,
                    skill_max=cached.skill_max,
                )

    process: subprocess.Popen[str] | None = None
    info: StockfishBinaryInfo | None = None
    try:
        process = subprocess.Popen(
            [str(path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            universal_newlines=True,
        )
        assert process.stdin is not None and process.stdout is not None
        lines_queue: queue.Queue[str | None] = queue.Queue()

        def _reader() -> None:
            assert process is not None and process.stdout is not None
            try:
                for raw in process.stdout:
                    lines_queue.put(raw.strip())
            except (OSError, ValueError):
                pass
            finally:
                lines_queue.put(None)

        reader = threading.Thread(target=_reader, daemon=True)
        reader.start()
        process.stdin.write("uci\n")
        process.stdin.flush()
        deadline = time.monotonic() + max(0.2, float(timeout))
        collected: list[str] = []
        uci_ok = False
        while time.monotonic() < deadline:
            remaining = max(0.01, deadline - time.monotonic())
            try:
                line = lines_queue.get(timeout=min(0.2, remaining))
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            if line is None:
                break
            if line:
                collected.append(line)
            if line.startswith("uciok"):
                uci_ok = True
                break
        if uci_ok:
            info = _binary_info_from_lines(
                str(path),
                collected,
                source=source,
                preferred_name=preferred_name,
            )
    except (OSError, ValueError, BrokenPipeError):
        info = None
    finally:
        if process is not None:
            try:
                if process.stdin is not None and process.poll() is None:
                    process.stdin.write("quit\n")
                    process.stdin.flush()
            except (OSError, ValueError, BrokenPipeError):
                pass
            try:
                process.wait(timeout=0.7)
            except subprocess.TimeoutExpired:
                try:
                    process.terminate()
                    process.wait(timeout=0.5)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        process.kill()
                    except OSError:
                        pass
            for stream in (process.stdin, process.stdout):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass
    with _PROBE_LOCK:
        _PROBE_CACHE[cache_key] = info
    return info


def _read_config_entries(config_file: Path) -> list[tuple[str, str]]:
    try:
        data = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries: list[tuple[str, str]] = []
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            path = item.get("path") or item.get("binary") or item.get("stockfish_path")
            if isinstance(path, str) and path.strip():
                entries.append((path.strip(), str(item.get("name") or "")))
    elif isinstance(data, dict):
        binaries = data.get("binaries")
        if isinstance(binaries, list):
            for item in binaries:
                if not isinstance(item, dict):
                    continue
                path = item.get("path") or item.get("binary") or item.get("stockfish_path")
                if isinstance(path, str) and path.strip():
                    entries.append((path.strip(), str(item.get("name") or "")))
        else:
            path = data.get("stockfish_path") or data.get("binary") or data.get("path")
            if isinstance(path, str) and path.strip():
                entries.append((path.strip(), str(data.get("name") or "")))
    return entries


def _config_files(config_path: str | Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    if config_path is not None:
        candidates.append(Path(config_path))
    candidates.extend(CONFIG_CANDIDATES)
    seen: set[Path] = set()
    files: list[Path] = []
    for candidate in candidates:
        resolved = candidate.expanduser()
        try:
            key = resolved.resolve()
        except OSError:
            key = resolved
        if key in seen or not resolved.is_file():
            continue
        seen.add(key)
        files.append(resolved)
    return files


def _discovery_candidates(config_path: str | Path | None = None) -> list[tuple[Path, str, str]]:
    candidates: list[tuple[Path, str, str]] = []
    for config_file in _config_files(config_path):
        for raw_path, preferred_name in _read_config_entries(config_file):
            candidates.append((Path(raw_path).expanduser(), f"config:{config_file}", preferred_name))
    env_binary = os.environ.get("STOCKFISH_PATH", "").strip()
    if env_binary:
        candidates.append((Path(env_binary).expanduser(), "STOCKFISH_PATH", ""))
    which_binary = shutil.which("stockfish")
    if which_binary:
        candidates.append((Path(which_binary).expanduser(), "PATH", ""))
    if not os.environ.get("NEON_CHESS_NO_STOCKFISH_DISCOVERY"):
        candidates.append((Path("/opt/homebrew/bin/stockfish"), "homebrew", ""))
        candidates.append((Path("/usr/local/bin/stockfish"), "usr-local", ""))
        for root in (Path.home() / "Chess" / "engines", Path.home() / "engines"):
            try:
                if root.is_dir():
                    for item in sorted(root.glob("stockfish*")):
                        if item.is_file():
                            candidates.append((item, "engines-dir", ""))
            except OSError:
                continue
    return candidates


def discover_stockfish_binaries(config_path: str | Path | None = None) -> list[StockfishBinaryInfo]:
    """Discover usable Stockfish binaries and return cached UCI metadata."""
    discovered: list[StockfishBinaryInfo] = []
    seen_paths: set[str] = set()
    for raw_path, source, preferred_name in _discovery_candidates(config_path):
        try:
            if not raw_path.is_file() or not os.access(raw_path, os.X_OK):
                continue
            key = str(raw_path.resolve())
        except OSError:
            continue
        if key in seen_paths:
            continue
        seen_paths.add(key)
        info = probe_stockfish_binary(
            raw_path,
            source=source,
            preferred_name=preferred_name,
        )
        if info is None:
            continue
        info.path = key
        discovered.append(info)
    return discovered


def add_stockfish_binary(
    config_path: str | Path,
    binary_path: str | Path,
    *,
    name: str | None = None,
) -> StockfishBinaryInfo:
    """Validate one executable with the UCI handshake and append it to stockfish.json."""
    path = Path(binary_path).expanduser()
    info = probe_stockfish_binary(path, preferred_name=name or "", use_cache=False)
    if info is None:
        raise StockfishUnavailable(t("engine.binary_invalid"))
    config_file = Path(config_path).expanduser()
    entries: list[dict[str, str]] = []
    if config_file.is_file():
        try:
            raw = json.loads(config_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and isinstance(item.get("path"), str):
                    entries.append({"name": str(item.get("name") or ""), "path": item["path"]})
        elif isinstance(raw, dict):
            binaries = raw.get("binaries")
            if isinstance(binaries, list):
                for item in binaries:
                    if isinstance(item, dict) and isinstance(item.get("path"), str):
                        entries.append({"name": str(item.get("name") or ""), "path": item["path"]})
            else:
                old_path = raw.get("stockfish_path") or raw.get("binary") or raw.get("path")
                if isinstance(old_path, str) and old_path.strip():
                    entries.append({"name": str(raw.get("name") or ""), "path": old_path})
    resolved = str(path.resolve())
    entry_name = info.display_name or (name or path.name)
    for entry in entries:
        if str(Path(entry["path"]).expanduser().resolve()) == resolved:
            entry["name"] = entry_name
            entry["path"] = resolved
            break
    else:
        entries.append({"name": entry_name, "path": resolved})
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    info.path = resolved
    return info


def find_stockfish_binary(config_path: str | Path | None = None) -> tuple[str | None, str]:
    """Locate Stockfish in config, env, PATH, Homebrew and local folders."""
    seen: set[str] = set()
    for path, source, _name in _discovery_candidates(config_path):
        expanded = path.expanduser()
        try:
            key = str(expanded.resolve())
        except OSError:
            key = str(expanded)
        if key in seen:
            continue
        seen.add(key)
        if source == "PATH":
            return str(expanded), source
        try:
            if expanded.is_file() and os.access(expanded, os.X_OK):
                return str(expanded), source
        except OSError:
            continue
    return None, "not_found"


def find_usable_stockfish_binary(config_path: str | Path | None = None) -> tuple[str | None, str]:
    """Return the first discovered binary that passes the cached UCI handshake."""
    seen: set[str] = set()
    for path, source, preferred_name in _discovery_candidates(config_path):
        expanded = path.expanduser()
        try:
            if not expanded.is_file() or not os.access(expanded, os.X_OK):
                continue
            key = str(expanded.resolve())
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        info = probe_stockfish_binary(expanded, source=source, preferred_name=preferred_name)
        if info is not None:
            return str(expanded), source
    return None, "not_found"


def stockfish_available(config_path: str | Path | None = None) -> tuple[bool, str | None, str]:
    binary, source = find_usable_stockfish_binary(config_path)
    return binary is not None, binary, source


class StockfishProcess:
    """Owns one Stockfish child process and implements the UCI protocol."""

    def __init__(
        self,
        binary: str,
        *,
        threads: int | None = None,
        hash_mb: int | None = None,
        startup_timeout: float = 5.0,
    ) -> None:
        self.binary = binary
        self.threads = max(1, int(threads) if threads else default_threads())
        self.hash_mb = max(1, int(hash_mb) if hash_mb else DEFAULT_HASH_MB)
        self.startup_timeout = startup_timeout
        self.process: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._stderr_reader: threading.Thread | None = None
        self._stderr_tail: list[str] = []
        self._lock = threading.Lock()
        self._closed = False
        self.supported_options: dict[str, dict[str, Any]] = {}
        self.id_name = ""
        self._last_bestmove: str | None = None

    def start(self) -> None:
        with self._lock:
            if self._closed:
                raise StockfishUnavailable("Adapter đã đóng.")
            if self.process is not None and self.process.poll() is None:
                return
            self._spawn_locked()

    def _spawn_locked(self) -> None:
        try:
            self.process = subprocess.Popen(
                [self.binary],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                universal_newlines=True,
            )
        except OSError as exc:
            self.process = None
            raise StockfishUnavailable(f"Không thể khởi động Stockfish: {exc}") from exc
        self._lines = queue.Queue()
        self._stderr_tail = []
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_reader.start()
        self._send_locked("uci")
        handshake_lines = self._read_until_locked("uciok", timeout=self.startup_timeout)
        self._parse_options(handshake_lines)
        self.id_name = _parse_uci_id_name(handshake_lines)
        self._send_locked(f"setoption name Threads value {self.threads}")
        self._send_locked(f"setoption name Hash value {self.hash_mb}")
        self._send_locked("isready")
        self._read_until_locked("readyok", timeout=self.startup_timeout)
        self._send_locked("ucinewgame")

    def _read_stdout(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        try:
            for line in process.stdout:
                self._lines.put(line.strip())
        except (OSError, ValueError):
            pass
        finally:
            self._lines.put(None)

    def _read_stderr(self) -> None:
        process = self.process
        if process is None or process.stderr is None:
            return
        try:
            for line in process.stderr:
                self._stderr_tail.append(line.strip())
                if len(self._stderr_tail) > 20:
                    self._stderr_tail.pop(0)
        except (OSError, ValueError):
            pass

    def _send_locked(self, command: str) -> None:
        process = self.process
        if process is None or process.stdin is None or process.poll() is not None:
            raise StockfishUnavailable("Tiến trình Stockfish đã dừng.")
        try:
            process.stdin.write(command + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            self._kill_locked()
            raise StockfishUnavailable("Không ghi được lệnh tới Stockfish.") from exc

    def send(self, command: str) -> None:
        with self._lock:
            self._send_locked(command)

    def _read_until_locked(self, token: str, timeout: float) -> list[str]:
        deadline = time.monotonic() + timeout
        collected: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._kill_locked()
                raise StockfishUnavailable(f"Stockfish quá thời gian chờ {token}.")
            try:
                line = self._lines.get(timeout=min(0.25, remaining))
            except queue.Empty:
                if self.process is not None and self.process.poll() is not None:
                    self._kill_locked()
                    raise StockfishUnavailable("Stockfish thoát bất ngờ.")
                continue
            if line is None:
                self._kill_locked()
                raise StockfishUnavailable("Stockfish đóng luồng xuất.")
            collected.append(line)
            if line == token or line.startswith(token):
                return collected

    def _parse_options(self, lines: list[str]) -> None:
        self.supported_options = {}
        self.supported_options.update(_parse_uci_option_lines(lines))

    def handshake(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            self._send_locked("uci")
            lines = self._read_until_locked("uciok", timeout=self.startup_timeout)
            self._parse_options(lines)
            self.id_name = _parse_uci_id_name(lines)
        return dict(self.supported_options)

    def new_game(self) -> None:
        with self._lock:
            self._send_locked("ucinewgame")
            self._send_locked("isready")
            self._read_until_locked("readyok", timeout=self.startup_timeout)

    def set_option(self, name: str, value: str | int | bool) -> None:
        text = "true" if value is True else "false" if value is False else str(value)
        self.send(f"setoption name {name} value {text}")

    def set_position(self, fen: str = START_FEN, moves: list[str] | None = None) -> None:
        parts = ["position fen", fen]
        if moves:
            parts.append("moves")
            parts.extend(moves)
        self.send(" ".join(parts))

    def go(
        self,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
        nodes: int | None = None,
        multipv: int = 1,
        timeout_ms: int | None = None,
    ) -> tuple[str | None, list[EngineLine], list[str]]:
        # Always send MultiPV so a previous multi-line search never leaks into
        # a later single-line search on the same Stockfish process.
        self.set_option("MultiPV", max(1, multipv))
        commands: list[str] = ["go"]
        if depth is not None:
            commands.append(f"depth {max(1, depth)}")
        if movetime_ms is not None:
            commands.append(f"movetime {max(10, movetime_ms)}")
        if nodes is not None:
            commands.append(f"nodes {max(1, nodes)}")
        if len(commands) == 1:
            commands.append(f"movetime {500}")
        self.send(" ".join(commands))
        wait_ms = timeout_ms if timeout_ms is not None else ((movetime_ms or 2000) + 4000)
        deadline = time.monotonic() + wait_ms / 1000.0
        info_by_pv: dict[int, EngineLine] = {}
        best_move: str | None = None
        raw_tail: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.send("stop")
                try:
                    self._wait_bestmove(deadline=time.monotonic() + 1.0, info_by_pv=info_by_pv)
                except StockfishUnavailable:
                    self.restart()
                best_move = self._last_bestmove
                break
            try:
                line = self._lines.get(timeout=min(0.2, remaining))
            except queue.Empty:
                if self.process is not None and self.process.poll() is not None:
                    self.restart()
                    raise StockfishUnavailable("Stockfish bị lỗi và đã khởi động lại.")
                continue
            if line is None:
                self.restart()
                raise StockfishUnavailable("Stockfish bị lỗi và đã khởi động lại.")
            raw_tail.append(line)
            if len(raw_tail) > 50:
                raw_tail.pop(0)
            if line.startswith("info "):
                parsed = self._parse_info(line)
                if parsed is not None:
                    info_by_pv[parsed.multipv] = parsed
            elif line.startswith("bestmove"):
                parts = line.split()
                best_move = parts[1] if len(parts) > 1 else None
                self._last_bestmove = best_move
                break
        lines = [info_by_pv[key] for key in sorted(info_by_pv)]
        return best_move, lines, raw_tail

    def _wait_bestmove(self, *, deadline: float, info_by_pv: dict[int, EngineLine]) -> None:
        while time.monotonic() < deadline:
            try:
                line = self._lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                raise StockfishUnavailable("Stockfish đóng luồng xuất.")
            if line.startswith("info "):
                parsed = self._parse_info(line)
                if parsed is not None:
                    info_by_pv[parsed.multipv] = parsed
            elif line.startswith("bestmove"):
                parts = line.split()
                self._last_bestmove = parts[1] if len(parts) > 1 else None
                return
        raise StockfishUnavailable("Không nhận được bestmove sau khi stop.")

    @staticmethod
    def _parse_info(line: str) -> EngineLine | None:
        tokens = line.split()
        depth = 0
        seldepth = 0
        multipv = 1
        score_cp: int | None = None
        mate_in: int | None = None
        nodes = 0
        nps = 0
        time_ms = 0
        pv: list[str] = []
        index = 1
        while index < len(tokens):
            token = tokens[index]
            if token == "depth" and index + 1 < len(tokens):
                try:
                    depth = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "seldepth" and index + 1 < len(tokens):
                try:
                    seldepth = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "multipv" and index + 1 < len(tokens):
                try:
                    multipv = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "score" and index + 2 < len(tokens):
                kind = tokens[index + 1]
                try:
                    value = int(tokens[index + 2])
                except ValueError:
                    value = 0
                if kind == "cp":
                    score_cp = value
                elif kind == "mate":
                    mate_in = value
                index += 3
            elif token == "nodes" and index + 1 < len(tokens):
                try:
                    nodes = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "nps" and index + 1 < len(tokens):
                try:
                    nps = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "time" and index + 1 < len(tokens):
                try:
                    time_ms = int(tokens[index + 1])
                except ValueError:
                    pass
                index += 2
            elif token == "pv":
                pv = tokens[index + 1 :]
                break
            else:
                index += 1
        if score_cp is None and mate_in is None:
            return None
        return EngineLine(
            multipv=multipv,
            depth=depth,
            score_cp=score_cp,
            mate_in=mate_in,
            pv=pv,
            nodes=nodes,
            nps=nps,
            time_ms=time_ms,
        )

    def stop(self) -> None:
        with self._lock:
            if self.process is not None and self.process.poll() is None:
                try:
                    self._send_locked("stop")
                except StockfishUnavailable:
                    pass

    def _kill_locked(self) -> None:
        process = self.process
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    process.kill()
        except OSError:
            pass
        for stream in (process.stdin, process.stdout, process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        self.process = None

    def restart(self) -> None:
        with self._lock:
            self._kill_locked()
            if not self._closed:
                self._spawn_locked()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            process = self.process
            if process is not None and process.poll() is None:
                try:
                    self._send_locked("quit")
                    process.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired, StockfishUnavailable):
                    pass
            self._closed = True
            self._kill_locked()

    def __enter__(self) -> "StockfishProcess":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


class StockfishEngine(EngineBase):
    """One analysis task = one Stockfish process, with crash recovery."""

    name = STOCKFISH_ENGINE
    label = "Stockfish"

    def __init__(
        self,
        binary: str,
        *,
        threads: int | None = None,
        hash_mb: int | None = None,
        strength: StockfishStrength | None = None,
    ) -> None:
        self.binary = binary
        self.process = StockfishProcess(binary, threads=threads, hash_mb=hash_mb)
        self.supported_options: dict[str, dict[str, Any]] = {}
        self.id_name = ""
        self.started = False
        self._fen = START_FEN
        self._moves: list[str] = []
        self._strength_level = 3
        self._strength_elo: int | None = None
        self.strength = strength or StockfishStrength(
            threads=threads or 0,
            hash_mb=hash_mb or DEFAULT_HASH_MB,
        )

    def start(self) -> None:
        if not self.started or self.process.process is None or self.process.process.poll() is not None:
            self.process.start()
            self.supported_options = dict(self.process.supported_options)
            self.id_name = self.process.id_name
            self.started = True
            self._apply_strength(self.strength)

    def configure_strength(self, strength: StockfishStrength) -> None:
        """Apply Elo, skill or full-strength settings and runtime resource limits."""
        if not self.started:
            self.strength = strength
            self.start()
            return
        self.strength = strength
        self._apply_strength(strength)

    def _apply_strength(self, strength: StockfishStrength) -> None:
        self.strength = strength
        options = self.supported_options
        mode = str(strength.mode or "full").lower()
        if mode == "elo":
            if "UCI_LimitStrength" in options:
                self.process.set_option("UCI_LimitStrength", True)
            if "UCI_Elo" in options:
                bounds = options.get("UCI_Elo", {})
                low = int(bounds.get("min", 1320))
                high = int(bounds.get("max", 3190))
                self.process.set_option("UCI_Elo", max(low, min(high, int(strength.elo))))
            if "Skill Level" in options:
                self.process.set_option("Skill Level", self._skill_bounds()[1])
        elif mode == "skill":
            if "UCI_LimitStrength" in options:
                self.process.set_option("UCI_LimitStrength", False)
            if "Skill Level" in options:
                low, high = self._skill_bounds()
                self.process.set_option("Skill Level", max(low, min(high, int(strength.skill))))
            if "UCI_Elo" in options:
                self.process.set_option("UCI_Elo", self._elo_bounds()[0])
        else:
            if "UCI_LimitStrength" in options:
                self.process.set_option("UCI_LimitStrength", False)
            if "Skill Level" in options:
                self.process.set_option("Skill Level", self._skill_bounds()[1])
            if "UCI_Elo" in options:
                self.process.set_option("UCI_Elo", self._elo_bounds()[1])
        if "Threads" in options:
            self.process.set_option("Threads", strength.resolved_threads())
        if "Hash" in options:
            self.process.set_option("Hash", strength.resolved_hash_mb())
        if "MultiPV" in options:
            self.process.set_option("MultiPV", 1)

    def _elo_bounds(self) -> tuple[int, int]:
        bounds = self.supported_options.get("UCI_Elo", {})
        low = int(bounds.get("min", 1320))
        high = int(bounds.get("max", 3190))
        return low, high

    def _skill_bounds(self) -> tuple[int, int]:
        bounds = self.supported_options.get("Skill Level", {})
        low = int(bounds.get("min", 0))
        high = int(bounds.get("max", 20))
        return low, high

    def elo_bounds(self) -> dict[str, int | None]:
        self.start()
        low, high = self._elo_bounds() if "UCI_Elo" in self.supported_options else (None, None)
        return {"min": low, "max": high}

    def skill_bounds(self) -> dict[str, int]:
        self.start()
        low, high = self._skill_bounds()
        return {"min": low, "max": high}

    def configure_bot(self, level: int, elo: int | None = None) -> None:
        """Compatibility helper for callers that only know bot level and Elo."""
        elo_value = int(elo if elo is not None else 1600)
        strength = StockfishStrength(mode="elo", elo=elo_value, skill=max(0, min(20, (int(level) - 1) * 3)))
        self.configure_strength(strength)

    def set_position(self, fen: str, moves: list[str] | None = None) -> None:
        self._fen = fen
        self._moves = list(moves or [])
        if self.started:
            self.process.set_position(fen, self._moves)

    def set_strength(self, level: int, elo: int | None = None) -> None:
        self._strength_level = max(1, min(8, int(level)))
        self._strength_elo = elo
        self.configure_bot(self._strength_level, self._strength_elo)

    def strength_bounds(self) -> dict[str, dict[str, Any]]:
        self.start()
        return {
            name: dict(self.supported_options[name])
            for name in ("UCI_LimitStrength", "UCI_Elo", "Skill Level")
            if name in self.supported_options
        }

    def best_move(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
    ) -> str | None:
        configured_depth = depth if depth is not None else self.strength.depth
        configured_movetime = movetime_ms if movetime_ms is not None else self.strength.movetime_ms
        if board is not None:
            self.set_position(board.fen())
        elif self._fen:
            self.set_position(self._fen, self._moves)
        analysis = self.analyse(
            board,
            depth=configured_depth or 8,
            movetime_ms=configured_movetime or 500,
            multipv=1,
        )
        return analysis.best_move

    def stop(self) -> None:
        self.process.stop()

    def analyze(
        self,
        fen: str,
        *,
        moves: list[str] | None = None,
        depth: int | None = None,
        movetime_ms: int | None = None,
        nodes: int | None = None,
        multipv: int = 1,
        timeout_ms: int | None = None,
    ) -> EngineAnalysis:
        self.start()
        try:
            self.process.set_position(fen, moves)
            best, lines, _raw = self.process.go(
                depth=depth,
                movetime_ms=movetime_ms,
                nodes=nodes,
                multipv=max(1, multipv),
                timeout_ms=timeout_ms,
            )
        except StockfishUnavailable:
            self.process.restart()
            self.supported_options = dict(self.process.supported_options)
            self.id_name = self.process.id_name
            self._apply_strength(self.strength)
            self.process.set_position(fen, moves)
            best, lines, _raw = self.process.go(
                depth=depth,
                movetime_ms=movetime_ms,
                nodes=nodes,
                multipv=max(1, multipv),
                timeout_ms=timeout_ms,
            )
        top = lines[0] if lines else None
        best_move = best if best and best not in {"(none)", "0000"} else (top.pv[0] if top and top.pv else None)
        return EngineAnalysis(
            engine=STOCKFISH_ENGINE,
            best_move=best_move,
            score_cp=top.score_cp if top else None,
            mate_in=top.mate_in if top else None,
            depth=max((line.depth for line in lines), default=0),
            lines=lines,
            nodes=max((line.nodes for line in lines), default=0),
            time_ms=max((line.time_ms for line in lines), default=0),
        )

    def analyse(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
        multipv: int = 1,
        nodes: int | None = None,
    ) -> EngineAnalysis:
        if board is not None:
            fen = board.fen()
            moves: list[str] | None = None
        else:
            fen = self._fen
            moves = self._moves or None
        return self.analyze(
            fen,
            moves=moves,
            depth=depth,
            movetime_ms=movetime_ms,
            nodes=nodes,
            multipv=multipv,
            timeout_ms=(movetime_ms or 2000) + 4000,
        )

    def close(self) -> None:
        self.process.close()

    def __enter__(self) -> "StockfishEngine":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


class UnifiedEngine:
    """Backward-compatible selector; delegates to engine.base factory."""

    def __init__(
        self,
        preference: str = "stockfish",
        *,
        config_path: str | Path | None = None,
        fallback_message: str | None = None,
    ) -> None:
        self.preference = normalize_engine_name(preference)
        self.config_path = config_path
        self.fallback_message = fallback_message
        self.active_engine = ORIGINAL_MODEL
        self._binary: str | None = None
        self._source = "not_found"

    def resolve(self) -> tuple[str, str | None]:
        """Return (engine_name, fallback_reason)."""
        preference = normalize_engine_name(self.preference)
        selected, message, binary = select_engine(preference, config_path=str(self.config_path) if self.config_path else None)
        self._binary = binary
        self.active_engine = STOCKFISH_ENGINE if selected == STOCKFISH_ENGINE else ORIGINAL_MODEL
        self._source = "stockfish" if binary else "not_found"
        return self.active_engine, (self.fallback_message or message)

    def analyze(
        self,
        board: Board,
        *,
        depth: int = 3,
        movetime_ms: int | None = 300,
        multipv: int = 1,
    ) -> EngineAnalysis:
        engine_name, _reason = self.resolve()
        if engine_name == "stockfish" and self._binary:
            try:
                with StockfishEngine(self._binary) as stockfish:
                    return stockfish.analyze(
                        board.fen(),
                        depth=depth,
                        movetime_ms=movetime_ms,
                        multipv=multipv,
                        timeout_ms=(movetime_ms or 2000) + 4000,
                    )
            except StockfishUnavailable as exc:
                self.active_engine = ORIGINAL_MODEL
                self.fallback_message = f"Stockfish gặp lỗi ({exc}); đã chuyển sang engine nội bộ."
        from ..native_engine import NativeEngine
        return NativeEngine().analyse(board, depth=depth, movetime_ms=movetime_ms, multipv=multipv)

    def _analyze_builtin(
        self, board: Board, *, depth: int, movetime_ms: int | None, multipv: int
    ) -> EngineAnalysis:
        searcher = Searcher()
        result: SearchResult = searcher.search(board, depth=depth, movetime_ms=movetime_ms, multi_pv=multipv)
        lines: list[EngineLine] = []
        for index, (move, score, pv) in enumerate(result.multipv or ([(result.best_move, result.score, result.pv)] if result.best_move else [])):
            mate_in = Searcher._mate_distance(score)
            score_cp = None if mate_in is not None else score
            pv_uci: list[str] = []
            temp = board.copy()
            for pv_move in pv:
                if pv_move not in temp.legal_moves():
                    break
                pv_uci.append(temp.uci_for_move(pv_move))
                temp.make_move(pv_move)
            lines.append(
                EngineLine(
                    multipv=index + 1,
                    depth=result.depth,
                    score_cp=score_cp,
                    mate_in=mate_in,
                    pv=pv_uci,
                    nodes=result.nodes,
                    nps=result.nps,
                    time_ms=result.time_ms,
                )
            )
        top = lines[0] if lines else None
        return EngineAnalysis(
            engine=ORIGINAL_MODEL,
            best_move=board.uci_for_move(result.best_move) if result.best_move is not None else None,
            score_cp=top.score_cp if top else None,
            mate_in=top.mate_in if top else None,
            depth=result.depth,
            lines=lines,
            nodes=result.nodes,
            time_ms=result.time_ms,
        )


def analyze_in_background(
    board: Board,
    *,
    preference: str = "stockfish",
    depth: int = 3,
    movetime_ms: int | None = 300,
    multipv: int = 1,
    callback: Any = None,
    config_path: str | Path | None = None,
) -> threading.Thread:
    """Run analysis in a daemon thread so a UI event loop never blocks."""
    def runner() -> None:
        result = UnifiedEngine(preference, config_path=config_path).analyze(
            board, depth=depth, movetime_ms=movetime_ms, multipv=multipv
        )
        if callable(callback):
            callback(result)

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    return thread


__all__ = [
    "StockfishConfig",
    "StockfishStrength",
    "StockfishBinaryInfo",
    "StockfishUnavailable",
    "StockfishProcess",
    "StockfishEngine",
    "EngineLine",
    "EngineAnalysis",
    "UnifiedEngine",
    "find_stockfish_binary",
    "find_usable_stockfish_binary",
    "discover_stockfish_binaries",
    "probe_stockfish_binary",
    "add_stockfish_binary",
    "default_threads",
    "DEFAULT_HASH_MB",
    "stockfish_available",
    "analyze_in_background",
    "AnalysisLine",
    "EngineAnalysis",
    "EngineBase",
]
