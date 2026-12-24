"""Local desktop configuration, paths and persisted preferences."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

DESKTOP_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = DESKTOP_ROOT.parent.parent
ASSETS_DIR = DESKTOP_ROOT / "assets"
DEFAULT_DB_PATH = DESKTOP_ROOT.parent / "data" / "neon_chess.db"
CONFIG_PATH = DESKTOP_ROOT.parent / "stockfish.json"


def _config_dir() -> Path:
    try:
        from PyQt6.QtCore import QStandardPaths

        location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
        if location:
            return Path(location) / "neon-chess"
    except Exception:
        pass
    return Path.home() / ".config" / "neon-chess"


SETTINGS_FILE = _config_dir() / "desktop-settings.json"


@dataclass
class DesktopSettings:
    board_theme: str = "ocean"
    piece_set: str = "classic"
    light_mode: bool = False
    accent_theme: str = "neon"
    sound: bool = True
    show_coordinates: bool = True
    auto_promote: bool = False
    analysis_engine: str = "auto"
    stockfish_binary: str = ""
    stockfish_version: str = ""
    strength_mode: str = "full"
    strength_elo: int = 1600
    strength_skill: int = 10
    strength_depth: int | None = None
    strength_movetime_ms: int | None = None
    strength_threads: int = 0
    strength_hash_mb: int = 128
    bot_level: int = 3
    bot_speed: str = "human"
    bot_seed: int | None = None
    kids_mode: bool = False
    board_arrows: bool = True
    animation: bool = True
    animation_mode: str = "normal"
    particles: bool = True
    language: str = "vi"
    window_width: int = 1440
    window_height: int = 920

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DesktopSettings":
        allowed = {field for field in cls.__dataclass_fields__}
        filtered = {key: value for key, value in data.items() if key in allowed}
        return cls(**filtered)


def load_settings() -> DesktopSettings:
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return DesktopSettings.from_dict(raw)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return DesktopSettings()


def save_settings(settings: DesktopSettings) -> None:
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def apply_strength_to_settings(settings: DesktopSettings, strength: dict[str, Any] | None) -> None:
    """Persist a StockfishStrength-compatible payload into desktop settings."""
    if not isinstance(strength, dict):
        return
    mode = str(strength.get("mode") or settings.strength_mode or "full").strip().lower()
    if mode not in {"elo", "skill", "full"}:
        mode = "full"
    settings.strength_mode = mode
    settings.strength_elo = int(strength.get("elo") or settings.strength_elo or 1600)
    settings.strength_skill = max(0, min(20, int(strength.get("skill") if strength.get("skill") is not None else settings.strength_skill)))
    depth = strength.get("depth")
    settings.strength_depth = int(depth) if depth not in (None, "", 0, "0") else None
    movetime = strength.get("movetime_ms")
    settings.strength_movetime_ms = int(movetime) if movetime not in (None, "", 0, "0") else None
    settings.strength_threads = max(0, int(strength.get("threads") or 0))
    settings.strength_hash_mb = max(1, int(strength.get("hash_mb") or settings.strength_hash_mb or 128))


__all__ = [
    "DESKTOP_ROOT",
    "PROJECT_ROOT",
    "ASSETS_DIR",
    "DEFAULT_DB_PATH",
    "CONFIG_PATH",
    "SETTINGS_FILE",
    "DesktopSettings",
    "load_settings",
    "save_settings",
    "apply_strength_to_settings",
]
