"""Game lifecycle, move validation, clocks, draw offers and takebacks."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from chess_project.engine.board import Board
from chess_project.engine.constants import BLACK, START_FEN, WHITE, square_name
from chess_project.engine.move import move_flags, move_from, move_to, move_to_uci, MOVE_CASTLE, MOVE_CAPTURE
from chess_project.engine.pgn import export_pgn, game_from_uci_moves
from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    create_engine,
    engine_label,
    normalize_engine_name,
    select_engine,
)
from chess_project.services.accounts import AccountService
from chess_project.services.bots import (
    BOTS_BY_LEVEL,
    BotProfile,
    BotPlayer,
    bot_search_limits,
    bot_strength,
)
from chess_project.services.database import Database
from chess_project.engine.stockfish.adapter import StockfishStrength, probe_stockfish_binary
from chess_project.i18n import t

TIME_CONTROLS: dict[str, dict[str, int]] = {
    "bullet": {"initial": 60, "increment": 0},
    "blitz": {"initial": 180, "increment": 2},
    "rapid": {"initial": 600, "increment": 5},
    "daily": {"initial": 86400, "increment": 0},
}


@dataclass
class GameSession:
    id: int | None
    board: Board
    mode: str
    variant: str
    time_control: str
    initial_seconds: int
    increment_seconds: int
    white_name: str
    black_name: str
    white_id: int | None = None
    black_id: int | None = None
    white_elo: int = 1200
    black_elo: int = 1200
    bot_level: int | None = None
    engine_used: str = ORIGINAL_MODEL
    bot_engine: str = ORIGINAL_MODEL
    engine_binary: str | None = None
    engine_version: str = ""
    fallback_message: str | None = None
    strength: dict[str, Any] = field(default_factory=dict)
    engine_switches: int = 0
    human_color: str = "white"
    white_time_ms: int = 300_000
    black_time_ms: int = 300_000
    last_move_at: float | None = None
    result: str = "*"
    result_reason: str = ""
    history_uci: list[str] = field(default_factory=list)
    history_san: list[str] = field(default_factory=list)
    hints_used: int = 0
    hint_enabled: bool = True
    pending_draw_offer: int | None = None
    premove: str | None = None
    rated: bool = False
    finished: bool = False

    @property
    def fen(self) -> str:
        return self.board.fen()

    @property
    def turn(self) -> str:
        return "white" if self.board.turn == WHITE else "black"

    def remaining_ms(self, color: int, now: float | None = None) -> int:
        remaining = self.white_time_ms if color == WHITE else self.black_time_ms
        if self.finished or self.last_move_at is None or self.board.turn != color:
            return max(0, remaining)
        elapsed = (time.time() if now is None else now) - self.last_move_at
        return max(0, int(remaining - elapsed * 1000))

    def to_dict(self, now: float | None = None) -> dict[str, Any]:
        # Include promotion suffix explicitly for UI promotion picker.
        legal = []
        for move in self.board.legal_moves():
            promotion = None
            promo_type = (move >> 12) & 7
            if promo_type:
                promotion = "nbrq"[promo_type - 1]
            legal.append(
                {
                    "uci": self.board.uci_for_move(move),
                    "from": square_name(move_from(move)),
                    "to": square_name(move_to(move)),
                    "promotion": promotion,
                }
            )
        return {
            "id": self.id,
            "fen": self.fen,
            "turn": self.turn,
            "mode": self.mode,
            "variant": self.variant,
            "time_control": self.time_control,
            "white": {"name": self.white_name, "elo": self.white_elo, "id": self.white_id},
            "black": {"name": self.black_name, "elo": self.black_elo, "id": self.black_id},
            "white_time_ms": self.remaining_ms(WHITE, now),
            "black_time_ms": self.remaining_ms(BLACK, now),
            "increment_seconds": self.increment_seconds,
            "history_uci": list(self.history_uci),
            "history_san": list(self.history_san),
            "legal_moves": legal,
            "result": self.result,
            "result_reason": self.result_reason,
            "finished": self.finished,
            "in_check": self.board.in_check(),
            "hints_used": self.hints_used,
            "pending_draw_offer": self.pending_draw_offer,
            "bot_level": self.bot_level,
            "engine_used": self.engine_used,
            "engine_label": engine_label(self.engine_used),
            "bot_engine": self.bot_engine,
            "engine_binary": self.engine_binary,
            "engine_version": self.engine_version,
            "fallback_message": self.fallback_message,
            "strength": dict(self.strength),
            "engine_switches": self.engine_switches,
            "human_color": self.human_color,
            "chess960": self.board.chess960,
            "fen_start": START_FEN if not self.board.chess960 else self.board.fen(),
        }


class GameError(ValueError):
    """Domain error for invalid game operations."""


class GameService:
    def __init__(self, db: Database, accounts: AccountService | None = None) -> None:
        self.db = db
        self.accounts = accounts or AccountService(db)
        self.sessions: dict[int, GameSession] = {}
        self._next_id = 1
        self.config_path: str | None = None

    def create_game(
        self,
        mode: str = "bot",
        variant: str = "standard",
        time_control: str = "rapid",
        bot_level: int = 3,
        user_id: int | None = None,
        user_name: str | None = None,
        opponent_name: str | None = None,
        color: str = "white",
        start_fen: str = START_FEN,
        rated: bool = False,
        initial_seconds: int | None = None,
        increment_seconds: int | None = None,
        engine: str = STOCKFISH_ENGINE,
        engine_binary: str | None = None,
        strength: StockfishStrength | dict[str, Any] | None = None,
        config_path: str | None = None,
    ) -> GameSession:
        if config_path is not None:
            self.config_path = str(config_path)
        if mode not in {"bot", "friend", "online", "local", "practice", "analysis"}:
            raise GameError("Chế độ chơi không hợp lệ.")
        if variant not in {"standard", "chess960", "solo", "king-of-the-hill"}:
            raise GameError("Biến thể không hợp lệ.")
        controls = TIME_CONTROLS.get(time_control, TIME_CONTROLS["rapid"])
        initial = controls["initial"] if initial_seconds is None else max(10, int(initial_seconds))
        increment = controls["increment"] if increment_seconds is None else max(0, int(increment_seconds))
        chess960 = variant == "chess960"
        try:
            board = Board(start_fen, chess960=chess960)
        except ValueError as exc:
            raise GameError(f"FEN không hợp lệ: {exc}") from exc

        user = self.accounts.get_user(user_id) if user_id else None
        user_label = user_name or (user["display_name"] if user else "Người chơi")
        profile: BotProfile | None = None
        if mode in {"bot", "practice"}:
            profile = BOTS_BY_LEVEL.get(bot_level, BOTS_BY_LEVEL[3])
            opponent = profile.name
            opponent_elo = profile.elo
        elif mode == "analysis":
            profile = None
            opponent = "Bàn phân tích"
            opponent_elo = 0
        else:
            opponent = opponent_name or "Đối thủ"
            opponent_elo = 1200
        if mode == "practice":
            opponent = f"Luyện tập · {opponent}"

        if mode == "analysis":
            white_name, black_name = user_label, "Bàn phân tích"
            white_id, black_id = user_id, None
            white_elo, black_elo = (user["elo"] if user else 1200), 0
            color = "white"
        elif color == "black":
            white_name, black_name = opponent, user_label
            white_id, black_id = (None, user_id) if mode in {"bot", "practice"} else (user_id, None)
            white_elo, black_elo = opponent_elo, (user["elo"] if user else 1200)
        else:
            white_name, black_name = user_label, opponent
            white_id, black_id = (user_id, None) if mode in {"bot", "practice"} else (None, user_id)
            white_elo, black_elo = (user["elo"] if user else 1200), opponent_elo

        if mode == "online" and color == "random":
            color = "white"
        if mode == "friend":
            white_id = user_id
            black_id = None
            white_name = user_label
            black_name = opponent
            white_elo = user["elo"] if user else 1200
            black_elo = opponent_elo
            if color == "black":
                white_name, black_name = opponent, user_label
                white_elo, black_elo = opponent_elo, (user["elo"] if user else 1200)
        selected_engine, _fallback_message, resolved_binary = select_engine(
            engine,
            config_path=config_path,
            binary=engine_binary,
        )
        selected_engine = normalize_engine_name(selected_engine)
        engine_version = ""
        if selected_engine == STOCKFISH_ENGINE and resolved_binary:
            try:
                info = probe_stockfish_binary(resolved_binary)
                engine_version = info.name if info is not None else ""
            except Exception:
                engine_version = ""
        if strength is None and profile is not None:
            strength_value = bot_strength(profile).to_dict()
        elif isinstance(strength, StockfishStrength):
            strength_value = strength.to_dict()
        elif isinstance(strength, dict):
            strength_value = StockfishStrength.from_dict(strength).to_dict()
        else:
            strength_value = StockfishStrength().to_dict()
        session_id = self._next_id
        self._next_id += 1
        session = GameSession(
            id=session_id,
            board=board,
            mode=mode,
            variant=variant,
            time_control=time_control,
            initial_seconds=initial,
            increment_seconds=increment,
            white_name=white_name,
            black_name=black_name,
            white_id=white_id,
            black_id=black_id,
            white_elo=white_elo,
            black_elo=black_elo,
            bot_level=profile.level if profile else None,
            engine_used=selected_engine,
            bot_engine=selected_engine if mode in {"bot", "practice"} else ORIGINAL_MODEL,
            engine_binary=resolved_binary if selected_engine == STOCKFISH_ENGINE else None,
            engine_version=engine_version,
            fallback_message=_fallback_message,
            strength=strength_value,
            white_time_ms=initial * 1000,
            black_time_ms=initial * 1000,
            last_move_at=time.time(),
            hint_enabled=mode in {"bot", "practice", "analysis"},
            rated=rated and mode in {"bot", "online"} and variant == "standard",
            human_color=color if color in {"white", "black"} else "white",
        )
        self.sessions[session_id] = session
        return session

    def set_engine(
        self,
        session_id: int,
        engine: str,
        config_path: str | None = None,
        *,
        binary: str | None = None,
    ) -> dict[str, Any]:
        """Switch engine mid-game for practice/analysis; blocked in rated games."""
        session = self.get_session(session_id)
        if session.rated:
            raise GameError(t("game.engine_locked_rated"))
        if session.mode not in {"practice", "analysis"}:
            raise GameError(t("game.engine_locked_mode"))
        requested = (
            STOCKFISH_ENGINE
            if str(engine).strip().lower() == "auto"
            else normalize_engine_name(engine)
        )
        selected, message, resolved_binary = select_engine(
            requested, config_path=config_path, binary=binary
        )
        if selected != requested:
            raise GameError(message or t("engine.missing_stockfish"))
        session.engine_binary = resolved_binary if selected == STOCKFISH_ENGINE else None
        if selected == STOCKFISH_ENGINE and resolved_binary:
            try:
                info = probe_stockfish_binary(resolved_binary)
                session.engine_version = info.name if info is not None else ""
            except Exception:
                session.engine_version = ""
        else:
            session.engine_version = ""
        session.fallback_message = None
        if selected != session.engine_used:
            session.engine_used = selected
            session.bot_engine = selected
            session.engine_switches += 1
        return session.to_dict()

    def get_session(self, session_id: int) -> GameSession:
        session = self.sessions.get(session_id)
        if session is None:
            raise GameError("Không tìm thấy ván đấu.")
        return session

    def _update_clock(self, session: GameSession) -> None:
        if session.finished or session.last_move_at is None:
            return
        now = time.time()
        elapsed_ms = int((now - session.last_move_at) * 1000)
        if session.board.turn == WHITE:
            session.white_time_ms = max(0, session.white_time_ms - elapsed_ms)
            if session.white_time_ms <= 0:
                self._finish(session, "0-1", "timeout")
        else:
            session.black_time_ms = max(0, session.black_time_ms - elapsed_ms)
            if session.black_time_ms <= 0:
                self._finish(session, "1-0", "timeout")
        session.last_move_at = now

    def _finish(self, session: GameSession, result: str, reason: str) -> None:
        if session.finished:
            return
        session.finished = True
        session.result = result
        session.result_reason = reason
        session.last_move_at = None
        self._persist_game(session)

    def _check_game_end(self, session: GameSession) -> None:
        if session.finished:
            return
        if session.variant == "king-of-the-hill":
            center = {27, 28, 35, 36}
            for color, side in ((WHITE, "white"), (BLACK, "black")):
                if session.board.king_square[color] in center:
                    self._finish(session, "1-0" if side == "white" else "0-1", "king_of_the_hill")
                    return
        outcome = session.board.outcome(claim_draw=False)
        if outcome is not None:
            side, reason = outcome
            result = "1/2-1/2" if side == "draw" else ("1-0" if side == "white" else "0-1")
            self._finish(session, result, reason)
            return
        if session.variant == "solo":
            # Solo-style chess: each side may not move the same piece twice
            # in a row (tracked for every piece by its last origin square).
            last_origins: dict[int, str] = {}
            for ply, move_uci in enumerate(session.history_uci):
                color = ply % 2
                origin = move_uci[:2]
                if last_origins.get(color) == origin:
                    loser = "white" if color == WHITE else "black"
                    self._finish(session, "0-1" if loser == "white" else "1-0", "solo_blocked")
                    return
                last_origins[color] = origin
            return

    def make_move(self, session_id: int, uci: str, *, by_bot: bool = False) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        self._update_clock(session)
        if session.finished:
            raise GameError("Hết giờ.")
        mover = session.board.turn
        if session.mode in {"bot", "practice"} and not by_bot:
            expected = WHITE if session.human_color == "white" else BLACK
            if mover != expected:
                raise GameError("Đang là lượt của máy.")
        if session.mode in {"bot", "practice"} and by_bot:
            expected = BLACK if session.human_color == "white" else WHITE
            if mover != expected:
                raise GameError("Chưa đến lượt của máy.")
        elif session.mode in {"online", "friend"}:
            expected_color = session.white_id if session.white_id is not None else session.black_id
            if expected_color is not None and mover == WHITE and session.white_id is None:
                raise GameError("Đang là lượt của đối thủ.")
            if expected_color is not None and mover == BLACK and session.black_id is None:
                raise GameError("Đang là lượt của đối thủ.")
        if session.variant == "solo":
            # Compare the move about to be made with the same side's last move.
            if len(session.history_uci) >= 2 and uci[:2] == session.history_uci[-2][:2]:
                raise GameError("Chế độ Solo: quân này vừa đi, hãy chọn quân khác.")
        try:
            move = session.board.parse_uci(uci)
        except ValueError as exc:
            raise GameError("Nước đi không hợp lệ.") from exc
        san = session.board.move_to_san(move)
        canonical_uci = session.board.uci_for_move(move)
        session.board.make_move(move)
        session.history_uci.append(canonical_uci)
        session.history_san.append(san)
        if not by_bot:
            if mover == WHITE:
                session.white_time_ms += session.increment_seconds * 1000
            else:
                session.black_time_ms += session.increment_seconds * 1000
        session.last_move_at = time.time()
        session.pending_draw_offer = None
        self._check_game_end(session)
        if not session.finished and session.board.is_fifty_move_draw():
            pass  # Claimable draw; UI can offer it.
        return session.to_dict()

    def bot_move(self, session_id: int) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        if session.mode not in {"bot", "practice"}:
            raise GameError("Chỉ ván đấu với máy mới có nước đi của máy.")
        profile = BOTS_BY_LEVEL.get(session.bot_level or 3, BOTS_BY_LEVEL[3])
        engine_name = session.bot_engine if session.bot_engine else session.engine_used
        strength = bot_strength(profile, session.strength or None)
        engine = create_engine(
            engine_name,
            binary=session.engine_binary if engine_name == STOCKFISH_ENGINE else None,
            strength=strength if engine_name == STOCKFISH_ENGINE else None,
        )
        try:
            engine.start()
            if engine_name == STOCKFISH_ENGINE and hasattr(engine, "configure_strength"):
                engine.configure_strength(strength)
            else:
                engine.set_strength(profile.level, elo=strength.elo if strength.mode == "elo" else profile.elo)
            depth, movetime_ms = bot_search_limits(profile, strength)
            move_uci = engine.best_move(session.board, depth=depth, movetime_ms=movetime_ms)
        finally:
            engine.close()
        if move_uci is None:
            return session.to_dict()
        if engine.name != engine_name:
            session.engine_used = engine.name
            session.bot_engine = engine.name
        return self.make_move(session_id, move_uci, by_bot=True)

    def takeback(self, session_id: int, plies: int = 2) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.mode not in {"bot", "practice", "local"}:
            raise GameError("Chỉ được hoàn nước trong ván với máy hoặc chế độ luyện tập.")
        if session.finished:
            raise GameError("Không thể hoàn nước khi ván đã kết thúc.")
        removed = 0
        while removed < plies and session.board.history:
            session.board.unmake_move()
            if session.history_uci:
                session.history_uci.pop()
            if session.history_san:
                session.history_san.pop()
            removed += 1
        if removed == 0:
            raise GameError("Không có nước đi để hoàn lại.")
        session.last_move_at = time.time()
        session.pending_draw_offer = None
        return session.to_dict()

    def offer_draw(self, session_id: int) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        if session.mode in {"bot", "practice"}:
            # The bot accepts a draw only when the static evaluation is nearly equal.
            from chess_project.engine.evaluation import evaluate
            if abs(evaluate(session.board)) <= 30:
                self._finish(session, "1/2-1/2", "agreement")
            else:
                session.pending_draw_offer = session.board.turn
        else:
            session.pending_draw_offer = session.board.turn
        return session.to_dict()

    def respond_draw(self, session_id: int, accept: bool) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.pending_draw_offer is None:
            raise GameError("Không có đề nghị hòa nào.")
        if accept:
            self._finish(session, "1/2-1/2", "agreement")
        session.pending_draw_offer = None
        return session.to_dict()

    def claim_draw(self, session_id: int) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        if session.board.is_fifty_move_draw() or session.board.is_threefold_repetition():
            self._finish(session, "1/2-1/2", "claim")
        else:
            raise GameError("Chưa đủ điều kiện để xin hòa.")
        return session.to_dict()

    def resign(self, session_id: int, color: str | None = None) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        side = color or session.turn
        self._finish(session, "0-1" if side == "white" else "1-0", "resignation")
        return session.to_dict()

    def get_hint(self, session_id: int, multipv: int = 3, depth: int = 3) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        if not session.hint_enabled:
            raise GameError("Gợi ý nước đi bị khóa trong ván đấu với người.")
        from chess_project.engine.analysis import hint_from_engine
        hint = hint_from_engine(
            session.board,
            preference=session.engine_used,
            binary=session.engine_binary,
            strength=StockfishStrength.from_dict(session.strength),
            depth=depth,
            movetime_ms=350,
            multi_pv=multipv,
            config_path=getattr(self, "config_path", None),
        )
        session.hints_used += 1
        return hint

    def set_premove(self, session_id: int, uci: str | None) -> dict[str, Any]:
        session = self.get_session(session_id)
        session.premove = uci
        return {"premove": uci}

    def _persist_game(self, session: GameSession) -> None:
        game = game_from_uci_moves(
            session.history_uci,
            white=session.white_name,
            black=session.black_name,
            result=session.result,
            tags={
                "TimeControl": f"{session.initial_seconds}+{session.increment_seconds}",
                "Variant": session.variant,
                "Engine": session.engine_used,
            },
        )
        pgn = export_pgn(game)
        game_id = self.db.execute(
            """
            INSERT INTO games (white_id, black_id, white_name, black_name, mode, variant,
                time_control, initial_seconds, increment_seconds, start_fen, moves_uci, final_fen,
                pgn, result, result_reason, engine_used, engine_switches, white_elo, black_elo, bot_level,
                white_time_ms, black_time_ms, rated, finished_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                session.white_id,
                session.black_id,
                session.white_name,
                session.black_name,
                session.mode,
                session.variant,
                session.time_control,
                session.initial_seconds,
                session.increment_seconds,
                game.start_fen,
                json.dumps(session.history_uci),
                session.fen,
                pgn,
                session.result,
                session.result_reason,
                session.engine_used,
                session.engine_switches,
                session.white_elo,
                session.black_elo,
                session.bot_level,
                session.white_time_ms,
                session.black_time_ms,
                1 if session.rated else 0,
            ),
        )
        session.id = game_id
        for user_id, color, opponent, player_elo, opponent_elo in (
            (session.white_id, "white", session.black_name, session.white_elo, session.black_elo),
            (session.black_id, "black", session.white_name, session.black_elo, session.white_elo),
        ):
            if user_id is None:
                continue
            if session.result == "1/2-1/2":
                outcome = "draw"
                score = 0.5
            else:
                won = (session.result == "1-0" and color == "white") or (session.result == "0-1" and color == "black")
                outcome = "win" if won else "loss"
                score = 1.0 if won else 0.0
            expected = 1.0 / (1.0 + 10.0 ** ((float(opponent_elo or 100) - float(player_elo or 100)) / 400.0))
            delta = int(round(32.0 * (score - expected)))
            if score == 1.0 and delta < 1:
                delta = 1
            elif score == 0.0 and delta > -1:
                delta = -1
            self.db.execute(
                """
                INSERT OR REPLACE INTO game_history
                (user_id, game_id, color, result, opponent, opponent_elo, accuracy)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, game_id, color, outcome, opponent, opponent_elo, 0.0),
            )
            from chess_project.services.community import AchievementService
            AchievementService(self.db).check_after_game(user_id)
            if session.rated:
                self.accounts.update_elo(user_id, session.time_control, delta, opponent_engine=session.bot_engine)

    def save_as_pgn(self, session_id: int) -> str:
        session = self.get_session(session_id)
        game = game_from_uci_moves(
            session.history_uci,
            white=session.white_name,
            black=session.black_name,
            result=session.result,
        )
        return export_pgn(game)


__all__ = ["GameSession", "GameService", "GameError", "TIME_CONTROLS"]
