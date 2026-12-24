"""Global signal hub used by widgets and pages to show status messages."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class NotificationBus(QObject):
    message = pyqtSignal(str, str)

    def info(self, text: str) -> None:
        self.message.emit(text, "info")

    def success(self, text: str) -> None:
        self.message.emit(text, "success")

    def error(self, text: str) -> None:
        self.message.emit(text, "error")


__all__ = ["NotificationBus"]
