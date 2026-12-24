"""Shared application state, room management and game serialization."""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    available_engines,
    engine_available,
    normalize_engine_name,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import BLACK, START_FEN, WHITE
from chess_project.engine.move import (
    MOVE_CAPTURE,
    MOVE_CASTLE,
    MOVE_EP,
    move_flags,
    move_from,
    move_to,
)
from chess_project.online.admin_service import AdminService
from chess_project.online.afk import AfkService
from chess_project.online.matchmaking import MatchmakingService
from chess_project.online.ratings import RatingService
from chess_project.online.realtime import create_transport
from chess_project.online.settings_service import SettingsService
from chess_project.online.stateless_games import StatelessGameService
from chess_project.online.storage.base import Storage
from chess_project.services.accounts import AccountService
from chess_project.services.analysis_service import AnalysisService
from chess_project.services.community import CommunityService
from chess_project.services.database import Database
from chess_project.services.game_service import GameError, GameService, GameSession
from chess_project.services.learning import LearningService
from chess_project.services.puzzles import PuzzleService, VisionService
from chess_project.services.rate_limit import RateLimiter
from chess_project.services.spectate import SpectateService

WEB_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_ROOT.parent.parent
STATIC_DIR = WEB_ROOT / "static"
DEFAULT_DB_PATH = Path(os.environ.get("NEON_CHESS_DB") or (WEB_ROOT / "data" / "neon_chess.db"))
DEFAULT_CONFIG_PATH = os.environ.get("STOCKFISH_CONFIG") or None

PIECE_BY_INDEX = ["P", "N", "B", "R", "Q", "K", "p", "n", "b", "r", "q", "k"]


@dataclass
class GameMeta:
    """Web-layer metadata that complements the domain GameSession."""

    public_id: str
    start_fen: str = START_FEN
    engine_requested: str = ORIGINAL_MODEL
    engine_message: str | None = None
    engine_fallback: bool = False
    move_engines: list[str] = field(default_factory=list)
    chess960: bool = False
    bot_speed: str = "human"
    bot_think_ms: int | None = None
    created_at: float = field(default_factory=time.time)


class Room:
    """In-memory lobby room connecting two human players."""

    def __init__(self, code: str, host_id: int | None, host_name: str, game_id: int, color: str) -> None:
        self.code = code
        self.host_id = host_id
        self.host_name = host_name
        self.guest_id: int | None = None
        self.guest_name: str | None = None
        self.game_id = game_id
        self.color = color
        self.created_at = time.time()
        self.host_token = secrets.token_urlsafe(24)
        self.guest_token: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "host": self.host_name,
            "guest": self.guest_name,
            "game_id": self.game_id,
            "color": self.color,
            "open": self.guest_id is None,
        }


class RoomManager:
    def __init__(self, games: GameService) -> None:
        self.games = games
        self.rooms: dict[str, Room] = {}

    def create(
        self,
        host_id: int | None,
        host_name: str,
        color: str = "white",
        game_id: int | None = None,
    ) -> Room:
        code = secrets.token_hex(3).upper()
        while code in self.rooms:
            code = secrets.token_hex(3).upper()
        if game_id is None:
            session = self.games.create_game(
                mode="online",
                color=color if color in {"white", "black"} else "white",
                user_id=host_id,
                user_name=host_name,
                opponent_name="Đang chờ đối thủ",
                rated=False,
                engine=ORIGINAL_MODEL,
            )
            game_id = int(session.id or 0)
        room = Room(code, host_id, host_name, game_id, color if color in {"white", "black"} else "white")
        self.rooms[code] = room
        return room

    def join(self, code: str, user_id: int | None, user_name: str) -> Room:
        room = self.rooms.get(code.strip().upper())
        if room is None:
            raise GameError("Không tìm thấy phòng. Hãy kiểm tra lại mã phòng.")
        if room.guest_id is not None:
            raise GameError("Phòng đã đủ người.")
        room.guest_id = user_id
        room.guest_name = user_name
        room.guest_token = secrets.token_urlsafe(24)
        session = self.games.get_session(room.game_id)
        if room.color == "white":
            session.black_id = user_id
            session.black_name = user_name
            session.human_color = "white"
        else:
            session.white_id = user_id
            session.white_name = user_name
            session.human_color = "black"
        session.last_move_at = time.time()
        return room


class AppState:
    def __init__(self, db: Database | Storage, config_path: str | None = None) -> None:
        self.db = db
        self.config_path = config_path
        self.engine_mode = (
            os.environ.get("ENGINE_MODE")
            or ("browser" if os.environ.get("VERCEL") else "server")
        ).strip().lower()
        self.accounts = AccountService(db)
        self.settings = SettingsService(db)
        self.ratings = RatingService(db)
        self.afk = AfkService(db)
        self.transport = create_transport()
        self.online_games = StatelessGameService(
            db, ratings=self.ratings, afk=self.afk, transport=self.transport
        )
        self.matchmaking = MatchmakingService(
            db,
            games=self.online_games,
            ratings=self.ratings,
            afk=self.afk,
            transport=self.transport,
        )
        self.admin = AdminService(
            db,
            accounts=self.accounts,
            ratings=self.ratings,
            afk=self.afk,
            games=self.online_games,
            matchmaking=self.matchmaking,
        )
        self.games = GameService(db, self.accounts)
        self.analysis = AnalysisService(db)
        self.puzzles = PuzzleService(db)
        self.learning = LearningService(db)
        self.community = CommunityService(db)
        self.spectate = SpectateService(db)
        self.rate_limiter = RateLimiter(db)
        self.rooms = RoomManager(self.games)
        self.vision = VisionService()
        self.connections: dict[int | str, set[WebSocket]] = {}
        # Stable external keys decouple the browser from GameSession.id, which
        # the domain service replaces with the SQLite id once a game finishes.
        self.public_games: dict[str, int] = {}
        self.meta: dict[str, GameMeta] = {}
        self._engine_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def register_game(self, session: GameSession, meta: GameMeta) -> GameMeta:
        self.public_games[meta.public_id] = int(session.id or 0)
        self.meta[meta.public_id] = meta
        return meta

    def resolve_public_id(self, public_id: str) -> int:
        session_id = self.public_games.get(public_id)
        if session_id is None:
            raise GameError("Không tìm thấy ván đấu.")
        return session_id

    def session_for(self, public_id: str) -> GameSession:
        return self.games.get_session(self.resolve_public_id(public_id))

    def meta_for(self, public_id: str) -> GameMeta:
        return self.meta.get(public_id) or GameMeta(public_id=public_id)

    def engine_catalog(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        """Return engine choices with availability; cached briefly for UI polling."""
        cached = self._engine_cache.get("catalog")
        now = time.time()
        if cached and not refresh and now - cached[0] < 5.0:
            return cached[1]
        engines = available_engines(self.config_path)
        self._engine_cache["catalog"] = (now, engines)
        return engines

    def selected_engine(self, preference: str | None, *, default_stockfish: bool = True) -> tuple[str, str | None, bool]:
        """Resolve an engine preference and report whether fallback happened."""
        requested = normalize_engine_name(preference or (STOCKFISH_ENGINE if default_stockfish else ORIGINAL_MODEL))
        selected, message, _binary = select_engine(requested, config_path=self.config_path)
        fallback = selected != requested
        return selected, message, fallback


def game_state(state: AppState, public_id: str) -> dict[str, Any]:
    """Serialize a game for the browser, enriching the service payload."""
    session = state.session_for(public_id)
    meta = state.meta_for(public_id)
    state.games._update_clock(session)
    data = session.to_dict()

    # The service computes legal move targets using internal move_to(), which
    # for castling is the rook square. Derive browser targets from canonical
    # UCI so standard castling highlights e1g1/e1c8 correctly.
    legal: list[dict[str, Any]] = []
    for move in session.board.legal_moves():
        uci = session.board.uci_for_move(move)
        legal.append(
            {
                "uci": uci,
                "from": uci[:2],
                "to": uci[2:4],
                "promotion": uci[4:5] or None,
                "san": session.board.move_to_san(move),
            }
        )
    data["legal_moves"] = legal
    data["public_id"] = public_id
    data["fen_start"] = meta.start_fen or START_FEN
    data["move_engines"] = list(meta.move_engines)
    data["hint_enabled"] = bool(session.hint_enabled)
    data["rated"] = bool(session.rated)
    data["premove"] = session.premove
    data["engine_requested"] = meta.engine_requested
    data["engine_message"] = meta.engine_message
    data["engine_fallback"] = meta.engine_fallback
    data["engine_label"] = "Stockfish" if session.engine_used == STOCKFISH_ENGINE else "Mô hình gốc"
    data["bot_engine_label"] = "Stockfish" if session.bot_engine == STOCKFISH_ENGINE else "Mô hình gốc"
    data["created_at"] = meta.created_at
    data["white_time_ms"] = session.remaining_ms(WHITE)
    data["black_time_ms"] = session.remaining_ms(BLACK)
    data["turn"] = "white" if session.board.turn == WHITE else "black"
    data["last_move"] = _last_move(session.board, session.history_uci[-1] if session.history_uci else None)
    data["captured"] = captured_pieces(session.board, meta.start_fen)
    data["in_check"] = session.board.in_check()
    data["chess960"] = session.board.chess960
    data["checkmate"] = session.board.is_checkmate()
    data["stalemate"] = session.board.is_stalemate()
    data["draw_available"] = session.board.is_fifty_move_draw() or session.board.is_threefold_repetition()
    return data


def _last_move(board: Board, uci: str | None) -> dict[str, str] | None:
    if not uci or len(uci) < 4:
        return None
    try:
        move = board.parse_uci(uci)
    except ValueError:
        return {"uci": uci, "from": uci[:2], "to": uci[2:4], "san": uci}
    # Board has already made the move; SAN can be derived by unmaking safely.
    board.unmake_move()
    try:
        san = board.move_to_san(move)
    except ValueError:
        san = uci
    board.make_move(move)
    return {"uci": uci, "from": uci[:2], "to": uci[2:4], "san": san}


def captured_pieces(board: Board, start_fen: str = START_FEN) -> dict[str, list[str]]:
    """Compute captured pieces by comparing current material with the start."""
    try:
        start = Board(start_fen)
    except ValueError:
        start = Board(START_FEN)
    initial = [0] * 12
    current = [0] * 12
    for piece in start.squares:
        if piece >= 0:
            initial[piece] += 1
    for piece in board.squares:
        if piece >= 0:
            current[piece] += 1
    white_captured: list[str] = []
    black_captured: list[str] = []
    # White's captured pieces are missing black pieces, and vice versa.
    for index, letter in enumerate(PIECE_BY_INDEX):
        missing = max(0, initial[index] - current[index])
        if missing == 0:
            continue
        is_black_piece = index >= 6
        target = white_captured if is_black_piece else black_captured
        target.extend([letter] * missing)
    order = "QRBNP"
    white_captured.sort(key=lambda item: order.index(item.upper()) if item.upper() in order else 9)
    black_captured.sort(key=lambda item: order.index(item.upper()) if item.upper() in order else 9)
    return {"white": white_captured, "black": black_captured}


def move_features_for_fen(fen: str, uci: str) -> dict[str, bool]:
    """Return tactical features of a legal move (capture/check/threat/defense)."""
    try:
        board = Board(fen)
        move = board.parse_uci(uci)
    except ValueError:
        return {"capture": False, "check": False, "defense": False, "threat": False, "promotion": False}
    from chess_project.engine.analysis import _move_features

    return {key: bool(value) for key, value in _move_features(board, move).items()}


__all__ = [
    "AppState",
    "GameMeta",
    "Room",
    "RoomManager",
    "WEB_ROOT",
    "PROJECT_ROOT",
    "STATIC_DIR",
    "DEFAULT_DB_PATH",
    "DEFAULT_CONFIG_PATH",
    "game_state",
    "captured_pieces",
    "move_features_for_fen",
]
