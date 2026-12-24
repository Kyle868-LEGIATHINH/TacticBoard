"""Background LAN server/client workers used by the Play page."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from chess_project.services.lan import LanClient, LanError, LanServer


class LanServerWorker(QThread):
    """Runs a LAN game server off the UI thread."""

    started = pyqtSignal(int)
    update = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, port: int = 0, fen: str = "", parent: Any = None) -> None:
        super().__init__(parent)
        self.requested_port = port
        self.fen = fen
        self.server: LanServer | None = None

    def run(self) -> None:  # noqa: D401
        try:
            kwargs: dict[str, Any] = {"host": "0.0.0.0", "port": self.requested_port}
            if self.fen:
                kwargs["fen"] = self.fen
            server = LanServer(**kwargs)
            server.on_update = lambda payload: self.update.emit(dict(payload))
            actual_port = server.start()
            self.server = server
            self.started.emit(int(actual_port))
            while not self.isInterruptionRequested():
                self.msleep(150)
        except Exception as exc:
            self.failed.emit(str(exc) or "Không thể mở phòng LAN.")
        finally:
            if self.server is not None:
                self.server.stop()
                self.server = None

    def stop(self) -> None:
        if self.server is not None:
            self.server.stop()
        self.requestInterruption()
        self.wait(1500)


class LanClientWorker(QThread):
    """Connects to a LAN host and forwards incoming messages to the UI."""

    welcome = pyqtSignal(dict)
    message = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, host: str, port: int, parent: Any = None) -> None:
        super().__init__(parent)
        self.host = host
        self.port = port
        self.client: LanClient | None = None

    def run(self) -> None:  # noqa: D401
        try:
            client = LanClient()
            welcome = client.connect(self.host, self.port)
            self.client = client
            self.welcome.emit(dict(welcome))
            while not self.isInterruptionRequested():
                payload = client.receive(timeout=0.25)
                if payload is None:
                    continue
                self.message.emit(dict(payload))
        except (LanError, OSError) as exc:
            self.failed.emit(str(exc) or "Không thể kết nối LAN.")
        finally:
            if self.client is not None:
                self.client.close()
                self.client = None

    def send_move(self, uci: str) -> None:
        if self.client is not None:
            try:
                self.client.move(uci)
            except LanError as exc:
                self.failed.emit(str(exc))

    def send(self, payload: dict[str, Any]) -> None:
        if self.client is not None:
            try:
                self.client.send(payload)
            except LanError as exc:
                self.failed.emit(str(exc))

    def stop(self) -> None:
        if self.client is not None:
            self.client.close()
        self.requestInterruption()
        self.wait(1500)


__all__ = ["LanServerWorker", "LanClientWorker"]
