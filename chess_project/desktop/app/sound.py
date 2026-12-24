"""Original generated sound effects via QtMultimedia with safe fallback."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtMultimedia import QSoundEffect

from chess_project.desktop.app.config import ASSETS_DIR


class SoundManager:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._effects: dict[str, QSoundEffect] = {}
        self._dir = ASSETS_DIR / "sounds"

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def _effect(self, name: str) -> QSoundEffect | None:
        path = self._dir / f"{name}.wav"
        if not path.is_file():
            return None
        if name not in self._effects:
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.setVolume(0.42)
            self._effects[name] = effect
        return self._effects[name]

    def play(self, name: str) -> None:
        if not self.enabled:
            return
        try:
            effect = self._effect(name)
            if effect is not None:
                effect.play()
        except Exception:
            pass

    def close(self) -> None:
        for effect in self._effects.values():
            try:
                effect.stop()
            except Exception:
                pass
        self._effects.clear()


__all__ = ["SoundManager"]
