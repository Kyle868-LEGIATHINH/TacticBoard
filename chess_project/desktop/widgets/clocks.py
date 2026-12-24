"""Chess clock widget with active/low-time highlighting."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from chess_project.desktop.widgets.utils import format_clock


class ClockWidget(QLabel):
    def __init__(self, parent: object | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Clock")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(92)
        self._ms = 0
        self._active = False
        self._low = False
        self._refresh_style()

    @property
    def ms(self) -> int:
        return self._ms

    @property
    def active(self) -> bool:
        return self._active

    def set_time(self, ms: int | float) -> None:
        self._ms = max(0, int(ms or 0))
        self.setText(format_clock(self._ms))
        self._low = self._ms < 20_000
        self._refresh_style()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._refresh_style()

    def _refresh_style(self) -> None:
        if self._active and self._low:
            background, border, color = "#3a1919", "#eb5757", "#ffb4b4"
        elif self._active:
            background, border, color = "rgba(126, 231, 135, 0.16)", "#7ee787", "#eef6f0"
        elif self._low:
            background, border, color = "#2a1818", "#8a3d3d", "#eb9a9a"
        else:
            background, border, color = "#151e19", "#2b3a31", "#c2d2c7"
        self.setStyleSheet(
            f"QLabel#Clock {{ background: {background}; border: 1px solid {border}; "
            f"border-radius: 9px; padding: 7px 10px; color: {color}; "
            "font-family: 'JetBrains Mono', Menlo, monospace; font-size: 17px; font-weight: 750; }"
        )


__all__ = ["ClockWidget"]
