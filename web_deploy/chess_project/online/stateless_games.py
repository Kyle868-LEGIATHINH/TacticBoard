"""Stateless database-backed human-vs-human games, derived clocks and idempotent finalization."""

from __future__ import annotations

import json
import math
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from chess_project.engine.board import Board
from chess_project.engine.constants import BLACK, START_FEN, WHITE

from .afk import AfkService

_PIECE_BY_INDEX = ("P", "N", "B", "R", "Q", "K", "p", "n", "b", "r", "q", "k")


def _captured_pieces(board: Board, start_fen: str = START_FEN) -> dict[str, list[str]]:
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
    for index, letter in enumerate(_PIECE_BY_INDEX):
        missing = max(0, initial[index] - current[index])
        if missing:
            target = white_captured if index >= 6 else black_captured
            target.extend([letter] * missing)
    order = "QRBNP"
    white_captured.sort(key=lambda item: order.index(item.upper()) if item.upper() in order else 9)
    black_captured.sort(key=lambda item: order.index(item.upper()) if item.upper() in order else 9)
    return {"white": white_captured, "black": black_captured}
from .config import (
    AFK_CONFIG,
    RANKED_TIME_CONTROLS,
    TIME_CONTROLS,
    grace_seconds_for,
    rank_for_rating,
    rating_pool_for,
)
from .ratings import RatingService
from .realtime import PROTOCOL_VERSION, RealtimeTransport

ACTIVE_ONLINE_WHERE = "mode = 'online' AND is_bot = 0 AND status = 'active'"


class StatelessGameError(ValueError):
    """Base error for stateless online game operations."""


class GameConfigError(StatelessGameError):
    """Invalid game creation parameters."""


class GameNotFound(StatelessGameError):
    """Requested online game does not exist."""


class GameForbidden(StatelessGameError):
    """Caller is not permitted to perform this game action."""


class GameFinished(StatelessGameError):
    """Action attempted on a game that has already ended."""


class NotYourTurn(StatelessGameError):
    """Move attempted out of turn."""


class MoveConflict(StatelessGameError):
    """Optimistic concurrency conflict on expected_move_number."""


class IllegalMove(StatelessGameError):
    """Move is illegal in the current board position."""


def _iso(ts: float | None = None) -> str:
    moment = ts if ts is not None else time.time()
    return datetime.fromtimestamp(moment, tz=timezone.utc).isoformat()


def _parse_moves_json(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw]
    try:
        parsed = json.loads(str(raw or "[]"))
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except ValueError:
        return []


def _replay_board(start_fen: str, moves_uci: list[str]) -> tuple[Board, list[str], dict[str, str] | None]:
    board = Board(start_fen or START_FEN)
    san_list: list[str] = []
    last_move: dict[str, str] | None = None
    for uci in moves_uci:
        move = board.parse_uci(uci)
        san = board.move_to_san(move)
        board.make_move(move)
        san_list.append(san)
        last_move = {"uci": uci, "from": uci[:2], "to": uci[2:4], "san": san}
    return board, san_list, last_move


def _build_pgn(game: dict[str, Any], san_list: list[str]) -> str:
    date_str = str(game.get("created_at") or "")[:10].replace("-", ".") or "2026.01.01"
    result = str(game.get("result") or "*")
    headers = [
        f'[Event "Neon Chess {"Ranked" if game.get("rated") else "Casual"}"]',
        '[Site "Neon Chess Online"]',
        f'[Date "{date_str}"]',
        f'[White "{game.get("white_name") or "White"}"]',
        f'[Black "{game.get("black_name") or "Black"}"]',
        f'[Result "{result}"]',
        f'[TimeControl "{game.get("initial_seconds", 600)}+{game.get("increment_seconds", 0)}"]',
    ]
    start_fen = str(game.get("start_fen") or START_FEN)
    if start_fen != START_FEN:
        headers.append('[SetUp "1"]')
        headers.append(f'[FEN "{start_fen}"]')
    tokens: list[str] = []
    for idx, san in enumerate(san_list):
        if idx % 2 == 0:
            tokens.append(f"{idx // 2 + 1}. {san}")
        else:
            tokens.append(san)
    tokens.append(result)
    return "\n".join(headers) + "\n\n" + " ".join(tokens).strip()


class StatelessGameService:
    """Authoritative database-persisted human-vs-human game state and clock verification."""

    def __init__(
        self,
        db: Any,
        *,
        ratings: RatingService | None = None,
        afk: AfkService | None = None,
        transport: RealtimeTransport | None = None,
    ) -> None:
        self.db = db
        self.ratings = ratings or RatingService(db)
        self.afk = afk or AfkService(db)
        self.transport = transport

    def _channel(self, game_id: int) -> str:
        return f"game:{int(game_id)}"

    def _publish(self, game_id: int, state: dict[str, Any], event: str = "game_state") -> None:
        if self.transport is not None:
            self.transport.publish(self._channel(game_id), event, state)

    def _fetch_game(self, game_id: int) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT * FROM games WHERE id = ? AND mode = 'online' AND is_bot = 0", (int(game_id),))
        return dict(row) if row is not None else None

    @staticmethod
    def _fetch_game_tx(tx: Any, game_id: int) -> dict[str, Any] | None:
        row = tx.fetch_one("SELECT * FROM games WHERE id = ? AND mode = 'online' AND is_bot = 0", (int(game_id),))
        return dict(row) if row is not None else None

    @staticmethod
    def _player_color(game: dict[str, Any], user_id: int | None) -> str | None:
        if user_id is None:
            return None
        uid = int(user_id)
        if game.get("white_id") is not None and int(game["white_id"]) == uid:
            return "white"
        if game.get("black_id") is not None and int(game["black_id"]) == uid:
            return "black"
        return None

    def _derived_clocks(self, game: dict[str, Any], now: float) -> tuple[int, int, str]:
        move_num = int(game.get("move_number") or 0)
        turn = "white" if move_num % 2 == 0 else "black"
        white_ms = int(game.get("white_time_ms") or 0)
        black_ms = int(game.get("black_time_ms") or 0)
        if str(game.get("status")) != "active":
            return max(0, white_ms), max(0, black_ms), turn
        # Clock starts ticking once the first move has been played (move_number >= 1);
        # before move 1, the dedicated first-move no-show deadline protects both players.
        anchor = game.get("last_move_at")
        if move_num >= 1 and anchor is not None:
            elapsed_ms = max(0, int(round((now - float(anchor)) * 1000.0)))
            if turn == "white":
                white_ms = max(0, white_ms - elapsed_ms)
            else:
                black_ms = max(0, black_ms - elapsed_ms)
        return white_ms, black_ms, turn

    def _away_status(self, game: dict[str, Any], now: float) -> dict[str, Any]:
        grace = grace_seconds_for(str(game.get("time_control") or "rapid"))
        stale_threshold = float(AFK_CONFIG["heartbeat_stale_seconds"])
        info: dict[str, Any] = {"grace_seconds": grace, "white": None, "black": None}
        if str(game.get("status")) != "active":
            return info
        for color in ("white", "black"):
            disc = game.get(f"{color}_disconnected_at")
            last_seen = game.get(f"{color}_last_seen")
            away_since: float | None = float(disc) if disc is not None else None
            if away_since is None and last_seen is not None and (now - float(last_seen)) > stale_threshold:
                away_since = float(last_seen) + stale_threshold
            if away_since is not None:
                elapsed = max(0.0, now - away_since)
                remaining = max(0, int(math.ceil(grace - elapsed)))
                info[color] = {
                    "away": True,
                    "away_since": away_since,
                    "remaining_seconds": remaining,
                    "claimable": elapsed >= grace,
                }
        return info

    def create_room(
        self,
        host_id: int,
        *,
        color: str = "white",
        time_control: str = "rapid",
        rated: bool = False,
        start_fen: str = START_FEN,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        if time_control not in TIME_CONTROLS:
            raise GameConfigError(f"Unsupported time control: {time_control}")
        if rated and time_control not in RANKED_TIME_CONTROLS:
            raise GameConfigError(f"Time control '{time_control}' is not eligible for ranked play.")
        chosen = (color or "white").strip().lower()
        if chosen == "random":
            chosen = secrets.choice(["white", "black"])
        if chosen not in {"white", "black"}:
            chosen = "white"

        spec = TIME_CONTROLS[time_control]
        init_sec = int(spec["initial_seconds"])
        inc_sec = int(spec["increment_seconds"])
        init_ms = init_sec * 1000
        pool = rating_pool_for(time_control)
        Board(start_fen or START_FEN)

        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        with self.db.transaction() as tx:
            host = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(host_id),))
            if host is None:
                raise GameConfigError("Host account not found.")
            if rated and bool(host["is_guest"]):
                raise GameConfigError("Ranked rooms require a registered account.")
            host_name = str(host["display_name"] or host["username"])
            host_elo = int(self.ratings.get_rating(int(host_id), pool, tx=tx)["rating"])
            season_id = self.ratings.active_season_id(tx)

            code = ""
            for _ in range(12):
                candidate = "".join(secrets.choice(alphabet) for _ in range(6))
                existing = tx.fetch_one(
                    "SELECT id FROM games WHERE room_code = ? AND status IN ('waiting', 'active') LIMIT 1",
                    (candidate,),
                )
                if existing is None:
                    code = candidate
                    break
            if not code:
                raise StatelessGameError("Could not allocate a unique room code.")

            white_id = int(host_id) if chosen == "white" else None
            black_id = int(host_id) if chosen == "black" else None
            white_name = host_name if chosen == "white" else "Waiting for opponent..."
            black_name = host_name if chosen == "black" else "Waiting for opponent..."
            white_elo = host_elo if chosen == "white" else 1200
            black_elo = host_elo if chosen == "black" else 1200

            game_id = tx.execute(
                "INSERT INTO games ("
                "white_id, black_id, white_name, black_name, mode, variant, time_control, "
                "initial_seconds, increment_seconds, start_fen, fen, moves_uci, move_number, "
                "status, result, result_reason, white_elo, black_elo, is_bot, white_time_ms, black_time_ms, "
                "rated, season_id, room_code, white_last_seen, black_last_seen, created_at"
                ") VALUES (?, ?, ?, ?, 'online', 'standard', ?, ?, ?, ?, ?, '[]', 0, 'waiting', '*', '', "
                "?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    white_id,
                    black_id,
                    white_name,
                    black_name,
                    time_control,
                    init_sec,
                    inc_sec,
                    start_fen or START_FEN,
                    start_fen or START_FEN,
                    white_elo,
                    black_elo,
                    init_ms,
                    init_ms,
                    1 if rated else 0,
                    season_id,
                    code,
                    moment if chosen == "white" else None,
                    moment if chosen == "black" else None,
                    _iso(moment),
                ),
            )
        state = self.get_game(int(game_id), viewer_id=int(host_id), now=moment)
        assert state is not None
        return state

    def join_room(self, code: str, guest_id: int, *, now: float | None = None) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        clean_code = (code or "").strip().upper()
        if not clean_code:
            raise GameNotFound("Room not found.")

        with self.db.transaction() as tx:
            row = tx.fetch_one(
                "SELECT * FROM games WHERE room_code = ? ORDER BY id DESC LIMIT 1",
                (clean_code,),
            )
            if row is None:
                raise GameNotFound("Room not found.")
            game = dict(row)
            game_id = int(game["id"])
            existing_color = self._player_color(game, guest_id)
            if existing_color is not None:
                pass
            else:
                if str(game.get("status")) != "waiting":
                    raise StatelessGameError("Room is already full or finished.")
                guest = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(guest_id),))
                if guest is None:
                    raise GameConfigError("Guest account not found.")
                rated = bool(game.get("rated"))
                if rated and bool(guest["is_guest"]):
                    raise GameConfigError("Ranked rooms require a registered account.")
                guest_name = str(guest["display_name"] or guest["username"])
                pool = rating_pool_for(str(game.get("time_control") or "rapid"))
                guest_elo = int(self.ratings.get_rating(int(guest_id), pool, tx=tx)["rating"])
                first_deadline = moment + float(AFK_CONFIG["first_move_timeout_seconds"])

                if game.get("white_id") is None:
                    tx.execute(
                        "UPDATE games SET white_id = ?, white_name = ?, white_elo = ?, status = 'active', "
                        "started_at = ?, last_move_at = ?, first_move_deadline = ?, "
                        "white_last_seen = ?, black_last_seen = COALESCE(black_last_seen, ?) "
                        "WHERE id = ?",
                        (int(guest_id), guest_name, guest_elo, moment, moment, first_deadline, moment, moment, game_id),
                    )
                elif game.get("black_id") is None:
                    tx.execute(
                        "UPDATE games SET black_id = ?, black_name = ?, black_elo = ?, status = 'active', "
                        "started_at = ?, last_move_at = ?, first_move_deadline = ?, "
                        "black_last_seen = ?, white_last_seen = COALESCE(white_last_seen, ?) "
                        "WHERE id = ?",
                        (int(guest_id), guest_name, guest_elo, moment, moment, first_deadline, moment, moment, game_id),
                    )
                else:
                    raise StatelessGameError("Room is already full.")

        state = self.get_game(game_id, viewer_id=int(guest_id), now=moment)
        assert state is not None
        self._publish(game_id, state)
        return state

    def get_room(self, code: str, *, viewer_id: int | None = None, now: float | None = None) -> dict[str, Any]:
        clean_code = (code or "").strip().upper()
        row = self.db.fetch_one(
            "SELECT id FROM games WHERE room_code = ? ORDER BY id DESC LIMIT 1",
            (clean_code,),
        )
        if row is None:
            raise GameNotFound("Room not found.")
        state = self.get_game(int(row["id"]), viewer_id=viewer_id, now=now)
        if state is None:
            raise GameNotFound("Room not found.")
        return state

    def create_game_tx(
        self,
        tx: Any,
        *,
        white_id: int,
        black_id: int,
        time_control: str = "rapid",
        rated: bool = False,
        start_fen: str = START_FEN,
        now: float | None = None,
    ) -> int:
        moment = now if now is not None else time.time()
        if int(white_id) == int(black_id):
            raise GameConfigError("Cannot create an online game against yourself.")
        if time_control not in TIME_CONTROLS:
            raise GameConfigError(f"Unsupported time control: {time_control}")
        if rated and time_control not in RANKED_TIME_CONTROLS:
            raise GameConfigError(f"Time control '{time_control}' is not eligible for ranked play.")

        w_user = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(white_id),))
        b_user = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(black_id),))
        if w_user is None or b_user is None:
            raise GameConfigError("Both players must have valid accounts.")
        if rated and (bool(w_user["is_guest"]) or bool(b_user["is_guest"])):
            raise GameConfigError("Ranked games require full registered accounts (guests cannot play ranked).")

        active_conflict = tx.fetch_one(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} AND rated = ? "
            "AND (white_id IN (?, ?) OR black_id IN (?, ?)) LIMIT 1",
            (1 if rated else 0, int(white_id), int(black_id), int(white_id), int(black_id)),
        )
        if active_conflict is not None:
            raise GameConfigError("One of the players is already in an active game of this type.")

        spec = TIME_CONTROLS[time_control]
        init_sec = int(spec["initial_seconds"])
        inc_sec = int(spec["increment_seconds"])
        init_ms = init_sec * 1000
        pool = rating_pool_for(time_control)
        w_rating = self.ratings.get_rating(int(white_id), pool, tx=tx)["rating"]
        b_rating = self.ratings.get_rating(int(black_id), pool, tx=tx)["rating"]
        season_id = self.ratings.active_season_id(tx)
        first_deadline = moment + float(AFK_CONFIG["first_move_timeout_seconds"])

        Board(start_fen or START_FEN)
        game_id = tx.execute(
            "INSERT INTO games ("
            "white_id, black_id, white_name, black_name, mode, variant, time_control, "
            "initial_seconds, increment_seconds, start_fen, fen, moves_uci, move_number, "
            "status, result, result_reason, white_elo, black_elo, is_bot, white_time_ms, black_time_ms, "
            "rated, season_id, started_at, last_move_at, first_move_deadline, white_last_seen, black_last_seen, "
            "created_at"
            ") VALUES (?, ?, ?, ?, 'online', 'standard', ?, ?, ?, ?, ?, '[]', 0, 'active', '*', '', "
            "?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(white_id),
                int(black_id),
                str(w_user["display_name"] or w_user["username"]),
                str(b_user["display_name"] or b_user["username"]),
                time_control,
                init_sec,
                inc_sec,
                start_fen or START_FEN,
                start_fen or START_FEN,
                int(w_rating),
                int(b_rating),
                init_ms,
                init_ms,
                1 if rated else 0,
                season_id,
                moment,
                moment,
                first_deadline,
                moment,
                moment,
                _iso(moment),
            ),
        )
        return int(game_id)

    def create_game(
        self,
        *,
        white_id: int,
        black_id: int,
        time_control: str = "rapid",
        rated: bool = False,
        start_fen: str = START_FEN,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        self.cleanup_user_games(white_id, now=moment)
        self.cleanup_user_games(black_id, now=moment)
        with self.db.transaction() as tx:
            game_id = self.create_game_tx(
                tx,
                white_id=white_id,
                black_id=black_id,
                time_control=time_control,
                rated=rated,
                start_fen=start_fen,
                now=moment,
            )
        state = self.get_game(game_id, viewer_id=white_id, now=moment)
        self._publish(game_id, state)
        return state

    def finalize_if_expired(
        self,
        game_id: int,
        *,
        viewer_id: int | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Idempotently finish a game whose first-move timer, clock or abandonment grace expired."""
        moment = now if now is not None else time.time()
        changed = False
        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                return None
            _updated, _changes, _esc, changed = self._finalize_expired_tx(tx, game, moment)
        state = self._serialize(self._fetch_game(game_id), viewer_id=viewer_id, now=moment)
        if changed and state is not None:
            self._publish(int(game_id), state)
        return state

    def cleanup_user_games(self, user_id: int, *, now: float | None = None) -> int:
        moment = now if now is not None else time.time()
        rows = self.db.fetch_all(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} AND (white_id = ? OR black_id = ?)",
            (int(user_id), int(user_id)),
        )
        finalized = 0
        for row in rows:
            before = self._fetch_game(int(row["id"]))
            if before and before.get("status") == "active":
                after = self.finalize_if_expired(int(row["id"]), now=moment)
                if after and after.get("status") != "active":
                    finalized += 1
        return finalized

    def cleanup_expired_games(self, *, limit: int = 100, now: float | None = None) -> int:
        moment = now if now is not None else time.time()
        rows = self.db.fetch_all(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} ORDER BY id ASC LIMIT ?",
            (max(1, min(500, int(limit))),),
        )
        count = 0
        for row in rows:
            res = self.finalize_if_expired(int(row["id"]), now=moment)
            if res and res.get("status") != "active":
                count += 1
        return count

    def _finish_tx(
        self,
        tx: Any,
        game: dict[str, Any],
        *,
        result: str,
        reason: str,
        now: float,
        aborted: bool = False,
        afk_user_id: int | None = None,
        afk_kind: str | None = None,
        white_ms: int | None = None,
        black_ms: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
        game_id = int(game["id"])
        if str(game.get("status")) != "active" or int(game.get("finalized") or 0) == 1:
            return game, None, None

        status = "aborted" if aborted else "finished"
        escalation: dict[str, Any] | None = None
        if afk_user_id is not None and afk_kind:
            escalation = self.afk.apply_escalation(
                tx,
                user_id=int(afk_user_id),
                game_id=game_id,
                kind=afk_kind,
                now=now,
            )
        penalty_points = int(escalation.get("penalty_points", 0)) if escalation else 0
        penalty_user: int | None = None
        if penalty_points > 0 and result in {"1-0", "0-1"} and afk_user_id is not None:
            loser = game.get("black_id") if result == "1-0" else game.get("white_id")
            if loser is not None and int(loser) == int(afk_user_id):
                penalty_user = int(loser)

        rating_changes: dict[str, Any] | None = None
        rated = bool(game.get("rated")) and not aborted and result in {"1-0", "0-1", "1/2-1/2"}
        if rated:
            rating_changes = self.ratings.apply_game_result(
                tx,
                game_id=game_id,
                white_id=game.get("white_id"),
                black_id=game.get("black_id"),
                time_control=str(game.get("time_control") or "rapid"),
                result=result,
                reason=reason,
                afk_penalty_user_id=penalty_user,
                afk_penalty_points=penalty_points,
            )

        moves_uci = _parse_moves_json(game.get("moves_uci"))
        _board, san_list, _last = _replay_board(str(game.get("start_fen") or START_FEN), moves_uci)
        preview = dict(game)
        preview["result"] = result
        pgn_text = _build_pgn(preview, san_list)
        w_clock = int(white_ms if white_ms is not None else game.get("white_time_ms") or 0)
        b_clock = int(black_ms if black_ms is not None else game.get("black_time_ms") or 0)

        fair_flag, fair_reason = self._check_fair_play_tx(tx, game, rating_changes)
        existing_reason = str(game.get("fair_play_reason") or "")
        merged_reason = ",".join(filter(None, [existing_reason, fair_reason]))
        merged_flag = 1 if (int(game.get("fair_play_flag") or 0) or fair_flag) else 0

        tx.execute(
            "UPDATE games SET status = ?, result = ?, result_reason = ?, abort_reason = ?, "
            "finished_at = ?, finalized = 1, final_fen = ?, pgn = ?, rating_applied = ?, "
            "white_time_ms = ?, black_time_ms = ?, draw_offer_by = NULL, "
            "white_disconnected_at = NULL, black_disconnected_at = NULL, "
            "fair_play_flag = ?, fair_play_reason = ? WHERE id = ? AND finalized = 0",
            (
                status,
                result,
                reason,
                reason if aborted else "",
                _iso(now),
                str(game.get("fen") or ""),
                pgn_text,
                1 if rating_changes is not None else 0,
                max(0, w_clock),
                max(0, b_clock),
                merged_flag,
                merged_reason,
                game_id,
            ),
        )

        if not aborted and result in {"1-0", "0-1", "1/2-1/2"}:
            self._record_history_tx(tx, game, result, now)

        updated = dict(game)
        updated.update(
            {
                "status": status,
                "result": result,
                "result_reason": reason,
                "abort_reason": reason if aborted else "",
                "finished_at": _iso(now),
                "finalized": 1,
                "final_fen": str(game.get("fen") or ""),
                "pgn": pgn_text,
                "rating_applied": 1 if rating_changes is not None else 0,
                "white_time_ms": max(0, w_clock),
                "black_time_ms": max(0, b_clock),
                "draw_offer_by": None,
                "white_disconnected_at": None,
                "black_disconnected_at": None,
                "fair_play_flag": merged_flag,
                "fair_play_reason": merged_reason,
            }
        )
        return updated, rating_changes, escalation

    @staticmethod
    def _record_history_tx(tx: Any, game: dict[str, Any], result: str, now: float) -> None:
        played_at = _iso(now)
        gid = int(game["id"])
        w_id = game.get("white_id")
        b_id = game.get("black_id")
        if w_id is not None:
            w_res = "win" if result == "1-0" else ("loss" if result == "0-1" else "draw")
            tx.execute(
                "INSERT OR REPLACE INTO game_history "
                "(user_id, game_id, color, result, opponent, opponent_elo, accuracy, played_at) "
                "VALUES (?, ?, 'white', ?, ?, ?, 0, ?)",
                (int(w_id), gid, w_res, str(game.get("black_name") or "Black"), int(game.get("black_elo") or 1200), played_at),
            )
        if b_id is not None:
            b_res = "win" if result == "0-1" else ("loss" if result == "1-0" else "draw")
            tx.execute(
                "INSERT OR REPLACE INTO game_history "
                "(user_id, game_id, color, result, opponent, opponent_elo, accuracy, played_at) "
                "VALUES (?, ?, 'black', ?, ?, ?, 0, ?)",
                (int(b_id), gid, b_res, str(game.get("white_name") or "White"), int(game.get("white_elo") or 1200), played_at),
            )

    @staticmethod
    def _check_fair_play_tx(
        tx: Any,
        game: dict[str, Any],
        rating_changes: dict[str, Any] | None,
    ) -> tuple[bool, str]:
        """Flag suspicious timing uniformity or repeated pair farming for manual admin review only."""
        reasons: list[str] = []
        if rating_changes and int(rating_changes.get("recent_pair_games", 0)) >= 5:
            reasons.append("repeated_pair_farming")
        rows = tx.fetch_all(
            "SELECT color, elapsed_ms FROM moves WHERE game_id = ? AND move_number > 6 ORDER BY move_number ASC",
            (int(game["id"]),),
        )
        for color in ("white", "black"):
            samples = [int(r["elapsed_ms"]) for r in rows if str(r["color"]) == color and int(r["elapsed_ms"]) > 250]
            if len(samples) >= 12:
                mean = sum(samples) / len(samples)
                if mean >= 800:
                    variance = sum((x - mean) ** 2 for x in samples) / len(samples)
                    stdev = math.sqrt(variance)
                    if (stdev / mean) < 0.06:
                        reasons.append(f"uniform_move_timing_{color}")
        return bool(reasons), ",".join(reasons)

    def _finalize_expired_tx(
        self,
        tx: Any,
        game: dict[str, Any],
        now: float,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, bool]:
        if str(game.get("status")) != "active" or int(game.get("finalized") or 0) == 1:
            return game, None, None, False

        move_number = int(game.get("move_number") or 0)
        first_deadline = game.get("first_move_deadline")
        if first_deadline is not None and move_number < 2 and now >= float(first_deadline):
            offender_color = "white" if move_number == 0 else "black"
            offender_id = game.get("white_id") if offender_color == "white" else game.get("black_id")
            updated, changes, esc = self._finish_tx(
                tx,
                game,
                result="*",
                reason="no_show",
                now=now,
                aborted=True,
                afk_user_id=int(offender_id) if offender_id is not None else None,
                afk_kind="no_show",
            )
            return updated, changes, esc, True

        # Check clock expiry derived from last_move_at.
        anchor = float(game["last_move_at"]) if game.get("last_move_at") is not None else None
        turn = "white" if move_number % 2 == 0 else "black"
        w_stored = int(game.get("white_time_ms") or 0)
        b_stored = int(game.get("black_time_ms") or 0)
        if move_number >= 1 and anchor is not None:
            active_stored = w_stored if turn == "white" else b_stored
            flag_at = anchor + (active_stored / 1000.0)
        else:
            flag_at = None

        # Check abandonment grace expiry for disconnected / vanished players.
        grace = float(grace_seconds_for(str(game.get("time_control") or "rapid")))
        stale = float(AFK_CONFIG["heartbeat_stale_seconds"])
        abandon_at: dict[str, float] = {}
        for color in ("white", "black"):
            disc = game.get(f"{color}_disconnected_at")
            if disc is not None:
                abandon_at[color] = float(disc) + grace
            else:
                seen = game.get(f"{color}_last_seen")
                if seen is not None and (now - float(seen)) > (stale + grace):
                    abandon_at[color] = float(seen) + stale + grace

        w_abandoned = "white" in abandon_at and now >= abandon_at["white"]
        b_abandoned = "black" in abandon_at and now >= abandon_at["black"]

        # When both players disappear, assign loss to whoever ran out of clock first (or draw if both 0).
        if w_abandoned and b_abandoned:
            if flag_at is not None and now >= flag_at:
                if w_stored <= 0 and b_stored <= 0:
                    res = "1/2-1/2"
                    afk_uid = None
                elif turn == "white":
                    res = "0-1"
                    afk_uid = game.get("white_id")
                else:
                    res = "1-0"
                    afk_uid = game.get("black_id")
                updated, changes, esc = self._finish_tx(
                    tx,
                    game,
                    result=res,
                    reason="timeout",
                    now=now,
                    afk_user_id=int(afk_uid) if afk_uid is not None else None,
                    afk_kind="afk",
                    white_ms=0 if turn == "white" else w_stored,
                    black_ms=0 if turn == "black" else b_stored,
                )
                return updated, changes, esc, True
            first_color = "white" if abandon_at["white"] <= abandon_at["black"] else "black"
            res = "0-1" if first_color == "white" else "1-0"
            offender = game.get("white_id") if first_color == "white" else game.get("black_id")
            updated, changes, esc = self._finish_tx(
                tx,
                game,
                result=res,
                reason="abandonment",
                now=now,
                afk_user_id=int(offender) if offender is not None else None,
                afk_kind="abandonment",
            )
            return updated, changes, esc, True

        # Single-player clock flag vs abandonment ordering.
        events: list[tuple[float, str, str]] = []
        if flag_at is not None and now >= flag_at:
            events.append((flag_at, "timeout", turn))
        if w_abandoned:
            events.append((abandon_at["white"], "abandonment", "white"))
        if b_abandoned:
            events.append((abandon_at["black"], "abandonment", "black"))
        if not events:
            return game, None, None, False

        events.sort(key=lambda item: item[0])
        _when, kind, loser_color = events[0]
        res = "0-1" if loser_color == "white" else "1-0"
        loser_id = game.get("white_id") if loser_color == "white" else game.get("black_id")
        w_ms, b_ms, _ = self._derived_clocks(game, now)
        if kind == "timeout":
            if loser_color == "white":
                w_ms = 0
            else:
                b_ms = 0
        updated, changes, esc = self._finish_tx(
            tx,
            game,
            result=res,
            reason=kind,
            now=now,
            afk_user_id=int(loser_id) if loser_id is not None else None,
            afk_kind="afk" if kind == "timeout" else "abandonment",
            white_ms=w_ms,
            black_ms=b_ms,
        )
        return updated, changes, esc, True

    def get_game(self, game_id: int, *, viewer_id: int | None = None, now: float | None = None) -> dict[str, Any]:
        state = self.finalize_if_expired(game_id, viewer_id=viewer_id, now=now)
        if state is None:
            raise GameNotFound("Online game not found.")
        return state

    def active_game_for_user(self, user_id: int, *, now: float | None = None) -> dict[str, Any] | None:
        moment = now if now is not None else time.time()
        self.cleanup_user_games(user_id, now=moment)
        row = self.db.fetch_one(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} AND (white_id = ? OR black_id = ?) "
            "ORDER BY id DESC LIMIT 1",
            (int(user_id), int(user_id)),
        )
        if row is None:
            return None
        return self.get_game(int(row["id"]), viewer_id=user_id, now=moment)

    def submit_move(
        self,
        game_id: int,
        user_id: int,
        uci: str,
        *,
        expected_move_number: int | None = None,
        client_elapsed_ms: int | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        clean_uci = (uci or "").strip().lower()
        if len(clean_uci) < 4:
            raise IllegalMove("Invalid UCI move format.")

        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                raise GameNotFound("Online game not found.")
            game, _c, _e, expired = self._finalize_expired_tx(tx, game, moment)
            if expired or str(game.get("status")) != "active":
                raise GameFinished(f"Game has already ended ({game.get('result_reason') or game.get('status')}).")

            player_color = self._player_color(game, user_id)
            if player_color is None:
                raise GameForbidden("You are not a player in this game.")

            move_number = int(game.get("move_number") or 0)
            if expected_move_number is not None and int(expected_move_number) != move_number:
                raise MoveConflict(
                    f"Move version conflict: expected {expected_move_number}, server is at {move_number}."
                )

            turn = "white" if move_number % 2 == 0 else "black"
            if player_color != turn:
                raise NotYourTurn("It is not your turn.")

            moves_uci = _parse_moves_json(game.get("moves_uci"))
            board, _san_prev, _ = _replay_board(str(game.get("start_fen") or START_FEN), moves_uci)
            try:
                parsed_move = board.parse_uci(clean_uci)
            except ValueError as exc:
                raise IllegalMove("Illegal move.") from exc
            if parsed_move not in board.legal_moves():
                raise IllegalMove("Illegal move.")

            canonical_uci = board.uci_for_move(parsed_move)
            san = board.move_to_san(parsed_move)
            board.make_move(parsed_move)
            new_fen = board.fen()

            w_ms, b_ms, _ = self._derived_clocks(game, moment)
            anchor = float(game["last_move_at"]) if game.get("last_move_at") is not None else moment
            elapsed_ms = max(0, int(round((moment - anchor) * 1000.0))) if move_number >= 1 else 0
            # Safe Chess.com/Lichess-style lag compensation: refund network delay up to 1000ms
            # per move while enforcing a minimum 100ms clock charge so clocks can never freeze.
            lag_comp_ms = 0
            if move_number >= 1 and client_elapsed_ms is not None:
                try:
                    safe_client_ms = max(100, int(client_elapsed_ms))
                except (TypeError, ValueError):
                    safe_client_ms = elapsed_ms
                if safe_client_ms < elapsed_ms:
                    max_refund = min(1000, max(0, elapsed_ms - 100))
                    lag_comp_ms = min(max_refund, elapsed_ms - safe_client_ms)
            inc_ms = int(game.get("increment_seconds") or 0) * 1000
            if move_number >= 1:
                if player_color == "white":
                    w_ms += inc_ms + lag_comp_ms
                else:
                    b_ms += inc_ms + lag_comp_ms

            new_move_number = move_number + 1
            moves_uci.append(canonical_uci)
            next_first_deadline: float | None = None
            if new_move_number == 1:
                next_first_deadline = moment + float(AFK_CONFIG["first_move_timeout_seconds"])

            seen_col = "white_last_seen" if player_color == "white" else "black_last_seen"
            disc_col = "white_disconnected_at" if player_color == "white" else "black_disconnected_at"
            draw_offer = game.get("draw_offer_by")
            if draw_offer == ("black" if player_color == "white" else "white"):
                # Moving declines an unanswered opponent draw offer.
                draw_offer = None

            updated_rows = tx.rowcount(
                f"UPDATE games SET fen = ?, moves_uci = ?, move_number = ?, white_time_ms = ?, black_time_ms = ?, "
                f"last_move_at = ?, first_move_deadline = ?, {seen_col} = ?, {disc_col} = NULL, draw_offer_by = ? "
                "WHERE id = ? AND move_number = ? AND status = 'active'",
                (
                    new_fen,
                    json.dumps(moves_uci),
                    new_move_number,
                    w_ms,
                    b_ms,
                    moment,
                    next_first_deadline,
                    moment,
                    draw_offer,
                    int(game_id),
                    move_number,
                ),
            )
            if updated_rows != 1:
                raise MoveConflict("Concurrent move update rejected; refresh game state.")

            tx.execute(
                "INSERT INTO moves "
                "(game_id, move_number, color, uci, san, fen_after, white_time_ms, black_time_ms, elapsed_ms, played_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(game_id), new_move_number, player_color, canonical_uci, san, new_fen, w_ms, b_ms, elapsed_ms, moment),
            )

            game.update(
                {
                    "fen": new_fen,
                    "moves_uci": json.dumps(moves_uci),
                    "move_number": new_move_number,
                    "white_time_ms": w_ms,
                    "black_time_ms": b_ms,
                    "last_move_at": moment,
                    "first_move_deadline": next_first_deadline,
                    seen_col: moment,
                    disc_col: None,
                    "draw_offer_by": draw_offer,
                }
            )

            outcome = board.outcome(claim_draw=False)
            if outcome is not None:
                result_str, reason_str = outcome
                self._finish_tx(
                    tx,
                    game,
                    result=result_str,
                    reason=reason_str,
                    now=moment,
                    white_ms=w_ms,
                    black_ms=b_ms,
                )

        state = self.get_game(game_id, viewer_id=user_id, now=moment)
        self._publish(game_id, state)
        return state

    def heartbeat(
        self,
        game_id: int,
        user_id: int,
        *,
        connected: bool = True,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                raise GameNotFound("Online game not found.")
            color = self._player_color(game, user_id)
            if color is not None and str(game.get("status")) == "active":
                seen_col = f"{color}_last_seen"
                disc_col = f"{color}_disconnected_at"
                if connected:
                    tx.execute(
                        f"UPDATE games SET {seen_col} = ?, {disc_col} = NULL WHERE id = ?",
                        (moment, int(game_id)),
                    )
                else:
                    tx.execute(
                        f"UPDATE games SET {disc_col} = COALESCE({disc_col}, ?) WHERE id = ?",
                        (moment, int(game_id)),
                    )
        state = self.get_game(game_id, viewer_id=user_id, now=moment)
        if not connected:
            self._publish(game_id, state)
        return state

    def resign(self, game_id: int, user_id: int, *, now: float | None = None) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                raise GameNotFound("Online game not found.")
            color = self._player_color(game, user_id)
            if color is None:
                raise GameForbidden("You are not a player in this game.")
            if str(game.get("status")) not in {"active", "waiting"}:
                raise GameFinished("Game is already finished.")
            w_ms, b_ms, _ = self._derived_clocks(game, moment)
            result = "0-1" if color == "white" else "1-0"
            self._finish_tx(
                tx,
                game,
                result=result,
                reason="resignation",
                now=moment,
                white_ms=w_ms,
                black_ms=b_ms,
            )
        state = self.get_game(game_id, viewer_id=user_id, now=moment)
        self._publish(game_id, state)
        return state

    def offer_or_respond_draw(
        self,
        game_id: int,
        user_id: int,
        action: str = "offer",
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        act = (action or "offer").strip().lower()
        if act not in {"offer", "accept", "decline", "claim"}:
            raise StatelessGameError("Invalid draw action.")
        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                raise GameNotFound("Online game not found.")
            game, _c, _e, expired = self._finalize_expired_tx(tx, game, moment)
            if expired or str(game.get("status")) != "active":
                raise GameFinished("Game is already finished.")
            color = self._player_color(game, user_id)
            if color is None:
                raise GameForbidden("You are not a player in this game.")
            w_ms, b_ms, _ = self._derived_clocks(game, moment)
            seen_col = f"{color}_last_seen"
            disc_col = f"{color}_disconnected_at"
            tx.execute(f"UPDATE games SET {seen_col} = ?, {disc_col} = NULL WHERE id = ?", (moment, int(game_id)))

            if act == "offer":
                if int(game.get("move_number") or 0) < 2:
                    raise StatelessGameError("Draw offers unlock after both players make their first move.")
                if game.get("draw_offer_by") == ("black" if color == "white" else "white"):
                    self._finish_tx(
                        tx,
                        game,
                        result="1/2-1/2",
                        reason="draw_agreement",
                        now=moment,
                        white_ms=w_ms,
                        black_ms=b_ms,
                    )
                else:
                    tx.execute("UPDATE games SET draw_offer_by = ? WHERE id = ?", (color, int(game_id)))
            elif act == "accept":
                opponent = "black" if color == "white" else "white"
                if game.get("draw_offer_by") != opponent:
                    raise StatelessGameError("There is no pending draw offer from your opponent.")
                self._finish_tx(
                    tx,
                    game,
                    result="1/2-1/2",
                    reason="draw_agreement",
                    now=moment,
                    white_ms=w_ms,
                    black_ms=b_ms,
                )
            elif act == "decline":
                tx.execute("UPDATE games SET draw_offer_by = NULL WHERE id = ?", (int(game_id),))
            elif act == "claim":
                moves_uci = _parse_moves_json(game.get("moves_uci"))
                board, _, _ = _replay_board(str(game.get("start_fen") or START_FEN), moves_uci)
                if board.is_threefold_repetition():
                    reason = "threefold_repetition"
                elif board.is_fifty_move_draw():
                    reason = "fifty_move_rule"
                else:
                    raise StatelessGameError("Threefold repetition or 50-move draw is not available to claim.")
                self._finish_tx(
                    tx,
                    game,
                    result="1/2-1/2",
                    reason=reason,
                    now=moment,
                    white_ms=w_ms,
                    black_ms=b_ms,
                )
        state = self.get_game(game_id, viewer_id=user_id, now=moment)
        self._publish(game_id, state)
        return state

    def claim_timeout(self, game_id: int, user_id: int, *, now: float | None = None) -> dict[str, Any]:
        """Verify clocks and abandonment grace on demand for any participant."""
        game = self._fetch_game(game_id)
        if game is None:
            raise GameNotFound("Online game not found.")
        if self._player_color(game, user_id) is None:
            raise GameForbidden("You are not a player in this game.")
        state = self.finalize_if_expired(game_id, viewer_id=user_id, now=now)
        if state is None:
            raise GameNotFound("Online game not found.")
        return state

    def abort_game(
        self,
        game_id: int,
        user_id: int,
        *,
        now: float | None = None,
        reason: str = "abort",
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        with self.db.transaction() as tx:
            game = self._fetch_game_tx(tx, game_id)
            if game is None:
                raise GameNotFound("Online game not found.")
            if str(game.get("status")) not in {"active", "waiting"}:
                raise GameFinished("Game is already finished.")
            if self._player_color(game, user_id) is None:
                raise GameForbidden("You are not a player in this game.")
            if int(game.get("move_number") or 0) >= 2 and reason == "abort":
                raise StatelessGameError("A game can only be aborted before both players have moved.")
            self._finish_tx(tx, game, result="*", reason=reason, now=moment, aborted=True)
        state = self.get_game(game_id, viewer_id=user_id, now=moment)
        self._publish(game_id, state)
        return state

    def _rating_deltas_for_game(self, game_id: int) -> dict[str, Any] | None:
        rows = self.db.fetch_all(
            "SELECT * FROM rating_history WHERE game_id = ? AND kind = 'game'",
            (int(game_id),),
        )
        if not rows:
            return None
        by_uid = {int(r["user_id"]): r for r in rows}
        return {
            str(uid): {
                "user_id": uid,
                "old_rating": int(round(float(r["old_rating"]))),
                "new_rating": int(round(float(r["new_rating"]))),
                "delta": int(r["delta"]),
                "rank": rank_for_rating(float(r["new_rating"])),
            }
            for uid, r in by_uid.items()
        }

    def _serialize(
        self,
        game: dict[str, Any] | None,
        *,
        viewer_id: int | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        if game is None:
            return None
        moment = now if now is not None else time.time()
        start_fen = str(game.get("start_fen") or START_FEN)
        moves_uci = _parse_moves_json(game.get("moves_uci"))
        board, san_list, last_move = _replay_board(start_fen, moves_uci)
        w_ms, b_ms, turn = self._derived_clocks(game, moment)
        status = str(game.get("status") or "active")
        waiting = status == "waiting"
        finished = status not in {"active", "waiting"}
        viewer_color = self._player_color(game, viewer_id)
        rated = bool(game.get("rated"))

        legal: list[dict[str, Any]] = []
        if status == "active":
            for mv in board.legal_moves():
                uci = board.uci_for_move(mv)
                legal.append(
                    {
                        "uci": uci,
                        "from": uci[:2],
                        "to": uci[2:4],
                        "promotion": uci[4:5] or None,
                        "san": board.move_to_san(mv),
                    }
                )

        game_id = int(game["id"])
        rating_changes = self._rating_deltas_for_game(game_id) if finished and rated else None
        expectation = None
        if not finished and rated and game.get("white_id") and game.get("black_id"):
            expectation = self.ratings.pre_game_expectation(
                int(game["white_id"]),
                int(game["black_id"]),
                str(game.get("time_control") or "rapid"),
            )

        first_deadline = game.get("first_move_deadline")
        first_move_remaining = (
            max(0, int(math.ceil(float(first_deadline) - moment)))
            if (not finished and first_deadline is not None and int(game.get("move_number") or 0) < 2)
            else None
        )

        w_elo = int(game.get("white_elo") or 1200)
        b_elo = int(game.get("black_elo") or 1200)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "id": game_id,
            "public_id": f"online-{game_id}",
            "stateless": True,
            "mode": "online",
            "status": status,
            "waiting": waiting,
            "finished": finished,
            "room_code": game.get("room_code"),
            "rated": rated,
            "time_control": str(game.get("time_control") or "rapid"),
            "rating_pool": rating_pool_for(str(game.get("time_control") or "rapid")),
            "initial_seconds": int(game.get("initial_seconds") or 600),
            "increment_seconds": int(game.get("increment_seconds") or 0),
            "white_id": game.get("white_id"),
            "black_id": game.get("black_id"),
            "white_name": str(game.get("white_name") or "White"),
            "black_name": str(game.get("black_name") or "Black"),
            "white_elo": w_elo,
            "black_elo": b_elo,
            "white_rank": rank_for_rating(w_elo),
            "black_rank": rank_for_rating(b_elo),
            "viewer_color": viewer_color,
            "human_color": viewer_color or "white",
            "fen_start": start_fen,
            "fen": board.fen(),
            "turn": turn,
            "move_number": int(game.get("move_number") or 0),
            "history_uci": moves_uci,
            "history_san": san_list,
            "legal_moves": legal,
            "last_move": last_move,
            "captured": _captured_pieces(board, start_fen),
            "in_check": board.in_check(),
            "checkmate": board.is_checkmate(),
            "stalemate": board.is_stalemate(),
            "draw_available": board.is_fifty_move_draw() or board.is_threefold_repetition(),
            "draw_offer_by": game.get("draw_offer_by"),
            "pending_draw_offer": game.get("draw_offer_by"),
            "white_time_ms": w_ms,
            "black_time_ms": b_ms,
            "server_now": moment,
            "first_move_remaining_seconds": first_move_remaining,
            "away": self._away_status(game, moment),
            "result": str(game.get("result") or "*"),
            "result_reason": str(game.get("result_reason") or ""),
            "pgn": str(game.get("pgn") or _build_pgn(game, san_list)),
            "hint_enabled": False,
            "takeback_enabled": False,
            "eval_locked": not finished,
            "review_unlocked": finished and len(moves_uci) > 0,
            "rating_changes": rating_changes,
            "expected_rating": expectation,
            "created_at": game.get("created_at"),
            "finished_at": game.get("finished_at"),
        }


__all__ = [
    "ACTIVE_ONLINE_WHERE",
    "GameConfigError",
    "GameFinished",
    "GameForbidden",
    "GameNotFound",
    "IllegalMove",
    "MoveConflict",
    "NotYourTurn",
    "StatelessGameError",
    "StatelessGameService",
]
