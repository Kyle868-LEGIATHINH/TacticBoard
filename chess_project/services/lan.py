"""LAN multiplayer using a small newline-delimited JSON TCP protocol.

The protocol is intentionally interface-independent so both the terminal app
and tests can drive it. All moves are validated against the authoritative
Board state before broadcasting.
"""

from __future__ import annotations

import json
import socket
import threading
from typing import Any, Callable

from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN


class LanError(RuntimeError):
    """Raised on LAN transport failures."""


class LanServer:
    def __init__(self, host: str = "0.0.0.0", port: int = 8765, fen: str = START_FEN) -> None:
        self.host = host
        self.port = port
        self.board = Board(fen)
        self.players: dict[str, int] = {"white": 0, "black": 0}
        self.clients: dict[socket.socket, dict[str, Any]] = {}
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._lock = threading.Lock()
        self.history_uci: list[str] = []
        self.on_update: Callable[[dict[str, Any]], None] | None = None

    def start(self) -> int:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.host, self.port))
        server.listen(4)
        server.settimeout(0.5)
        self._server = server
        self.port = server.getsockname()[1]
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self.port

    def _accept_loop(self) -> None:
        while self._running and self._server is not None:
            try:
                client, address = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            client.settimeout(0.5)
            thread = threading.Thread(target=self._client_loop, args=(client, address), daemon=True)
            thread.start()

    def _client_loop(self, client: socket.socket, address: Any) -> None:
        color = None
        with self._lock:
            if self.players["white"] == 0:
                color = "white"
                self.players["white"] = 1
            elif self.players["black"] == 0:
                color = "black"
                self.players["black"] = 1
            if color is not None:
                self.clients[client] = {"color": color, "address": address}
        try:
            if color is None:
                self._send(client, {"type": "error", "message": "Phòng LAN đã đủ hai người."})
                return
            self._send(client, {"type": "welcome", "color": color, "fen": self.board.fen(), "moves": self.history_uci})
            self._broadcast_state()
            buffer = b""
            while self._running:
                try:
                    chunk = client.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buffer += chunk
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    if not raw.strip():
                        continue
                    try:
                        message = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        self._send(client, {"type": "error", "message": "Thông điệp không hợp lệ."})
                        continue
                    self._handle_message(client, color, message)
        finally:
            with self._lock:
                self.clients.pop(client, None)
                if color is not None:
                    self.players[color] = 0
            try:
                client.close()
            except OSError:
                pass

    def _handle_message(self, client: socket.socket, color: str, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "move":
            with self._lock:
                turn = "white" if self.board.turn == 0 else "black"
                if turn != color:
                    self._send(client, {"type": "error", "message": "Chưa đến lượt của bạn."})
                    return
                try:
                    move = self.board.parse_uci(str(message.get("uci", "")))
                except ValueError:
                    self._send(client, {"type": "error", "message": "Nước đi không hợp lệ."})
                    return
                san = self.board.move_to_san(move)
                uci = self.board.uci_for_move(move)
                self.board.make_move(move)
                self.history_uci.append(uci)
                self._broadcast_state(last_move={"uci": uci, "san": san})
        elif kind == "resign":
            with self._lock:
                result = "0-1" if color == "white" else "1-0"
                self._broadcast({"type": "game_over", "result": result, "reason": "resignation", "fen": self.board.fen()})
        elif kind == "draw_offer":
            self._broadcast({"type": "draw_offer", "from": color})
        elif kind == "draw_accept":
            self._broadcast({"type": "game_over", "result": "1/2-1/2", "reason": "agreement", "fen": self.board.fen()})
        elif kind == "ping":
            self._send(client, {"type": "pong"})

    def _broadcast_state(self, last_move: dict[str, str] | None = None) -> None:
        payload = {
            "type": "state",
            "fen": self.board.fen(),
            "turn": "white" if self.board.turn == 0 else "black",
            "moves": self.history_uci,
            "last_move": last_move,
            "game_over": self.board.is_game_over(),
        }
        self._broadcast(payload)
        if self.on_update:
            self.on_update(payload)

    def _broadcast(self, payload: dict[str, Any]) -> None:
        with self._lock:
            clients = list(self.clients.keys())
        for client in clients:
            self._send(client, payload)

    @staticmethod
    def _send(client: socket.socket, payload: dict[str, Any]) -> None:
        try:
            client.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            pass

    def stop(self) -> None:
        self._running = False
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
        with self._lock:
            clients = list(self.clients.keys())
            self.clients.clear()
        for client in clients:
            try:
                client.close()
            except OSError:
                pass
        self.players = {"white": 0, "black": 0}


class LanClient:
    def __init__(self) -> None:
        self.socket: socket.socket | None = None
        self.buffer = b""
        self.color: str | None = None
        self.state: dict[str, Any] = {}
        self.messages: list[dict[str, Any]] = []

    def connect(self, host: str, port: int, timeout: float = 5.0) -> dict[str, Any]:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.settimeout(0.5)
        self.socket = sock
        welcome = self.receive(timeout=timeout)
        if welcome and welcome.get("type") == "welcome":
            self.color = welcome.get("color")
        return welcome or {}

    def receive(self, timeout: float = 2.0) -> dict[str, Any] | None:
        import time
        if self.socket is None:
            return None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                try:
                    message = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if message.get("type") == "state":
                    self.state = message
                self.messages.append(message)
                return message
            try:
                chunk = self.socket.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            self.buffer += chunk
        return None

    def send(self, payload: dict[str, Any]) -> None:
        if self.socket is None:
            raise LanError("Chưa kết nối tới máy chủ LAN.")
        try:
            self.socket.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError as exc:
            raise LanError("Mất kết nối LAN.") from exc

    def move(self, uci: str) -> None:
        self.send({"type": "move", "uci": uci})

    def close(self) -> None:
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass
            self.socket = None


__all__ = ["LanServer", "LanClient", "LanError"]
