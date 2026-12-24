"""Generic background worker for blocking service calls.

Qt widgets must never run database, network or engine work on the GUI thread.
TaskWorker executes one callable in a QThread and reports the result or error
through signals.
"""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QThread, pyqtSignal


class TaskWorker(QThread):
    """Execute one arbitrary callable off the GUI thread."""

    finishedResult = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any], *, parent: Any = None) -> None:
        super().__init__(parent)
        self._fn = fn
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            result = self._fn()
            if not self._cancelled:
                self.finishedResult.emit(result)
        except Exception as exc:
            if not self._cancelled:
                self.failed.emit(str(exc) or "Tác vụ nền gặp lỗi.")


__all__ = ["TaskWorker"]
