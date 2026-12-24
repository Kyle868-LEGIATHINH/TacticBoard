"""Async subprocess runner for isolated engine tasks.

Every task runs in a fresh ``chess_project.web.engine_worker`` child process.
The runner streams newline-delimited JSON progress messages to callers (used
by WebSocket analysis) and enforces a hard timeout by killing the whole process
group if the worker or its Stockfish child does not finish in time.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[2]

ProgressCallback = Callable[[dict[str, Any]], Any] | None

MODE_TIMEOUTS: dict[str, float] = {
    "best_move": 20.0,
    "hint": 15.0,
    "analyse": 30.0,
    "review": 150.0,
    "verify": 20.0,
}


class EngineTimeout(RuntimeError):
    """Raised when an isolated engine task exceeds its hard deadline."""


class EngineTaskError(RuntimeError):
    """Raised when the isolated engine worker fails."""


def _kill_process(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except (OSError, ProcessLookupError):
        try:
            process.kill()
        except OSError:
            pass


def _resolve_timeout(task: dict[str, Any], timeout_seconds: float | None) -> float:
    if timeout_seconds is not None:
        return max(0.5, float(timeout_seconds))
    requested = task.get("timeout_seconds")
    if requested is not None:
        return max(0.5, float(requested))
    mode = str(task.get("mode") or "analyse")
    base = MODE_TIMEOUTS.get(mode, 30.0)
    movetime = task.get("movetime_ms")
    if movetime is not None and mode in {"best_move", "hint", "analyse", "verify"}:
        return min(base, max(3.0, float(movetime) / 1000.0 + 4.0))
    return base


async def _emit_progress(callback: ProgressCallback, payload: dict[str, Any]) -> None:
    if callback is None:
        return
    result = callback(payload)
    if isinstance(result, Awaitable):
        await result


async def stream_engine_task(
    task: dict[str, Any],
    *,
    timeout_seconds: float | None = None,
    on_progress: ProgressCallback = None,
) -> dict[str, Any]:
    """Run one isolated engine task and stream progress updates.

    Returns the final JSON payload from the worker (always contains ``ok``).
    Progress messages (``{"type": "progress", ...}``) are delivered to
    ``on_progress`` and are not returned as the final result.
    """
    timeout = _resolve_timeout(task, timeout_seconds)
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + existing if existing else "")
    env.setdefault("PYTHONUNBUFFERED", "1")

    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "chess_project.web.engine_worker",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(PROJECT_ROOT),
        env=env,
        start_new_session=(os.name == "posix"),
    )
    stderr_task = asyncio.create_task(process.stderr.read()) if process.stderr else None
    final: dict[str, Any] | None = None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout

    async def _pump() -> None:
        nonlocal final
        assert process.stdout is not None
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError
            raw = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("type") == "progress":
                await _emit_progress(on_progress, payload)
            elif "ok" in payload:
                final = payload

    try:
        assert process.stdin is not None
        process.stdin.write(json.dumps(task, ensure_ascii=False).encode("utf-8"))
        await process.stdin.drain()
        process.stdin.close()
        await asyncio.wait_for(_pump(), timeout=max(0.1, deadline - loop.time()))
        await asyncio.wait_for(process.wait(), timeout=2.0)
    except asyncio.TimeoutError as exc:
        _kill_process(process)
        try:
            await asyncio.wait_for(process.wait(), timeout=2.0)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass
        raise EngineTimeout("Engine vượt quá giới hạn thời gian.") from exc
    except Exception:
        _kill_process(process)
        raise
    finally:
        stderr_bytes = b""
        if stderr_task is not None:
            try:
                stderr_bytes = await asyncio.wait_for(stderr_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                stderr_task.cancel()
        if process.returncode is None:
            _kill_process(process)

    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
    if final is None:
        if process.returncode not in (0, None):
            raise EngineTaskError(
                f"Tiến trình engine thất bại: {stderr_text[-300:] or process.returncode}"
            )
        raise EngineTaskError("Engine không trả về kết quả hợp lệ.")
    if not final.get("ok"):
        raise EngineTaskError(str(final.get("error") or "Engine gặp lỗi."))
    return final


async def run_engine_task(
    task: dict[str, Any],
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run one isolated engine task and return its final result."""
    return await stream_engine_task(task, timeout_seconds=timeout_seconds)


__all__ = [
    "EngineTimeout",
    "EngineTaskError",
    "MODE_TIMEOUTS",
    "stream_engine_task",
    "run_engine_task",
]
