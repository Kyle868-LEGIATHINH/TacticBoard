"""Automatic database-backed matchmaking queue with row locking and rating window widening."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .afk import AfkService
from .config import (
    MATCHMAKING_CONFIG,
    RANKED_TIME_CONTROLS,
    TIME_CONTROLS,
    rank_for_rating,
    rating_pool_for,
)
from .ratings import RatingService
from .realtime import RealtimeTransport
from .stateless_games import ACTIVE_ONLINE_WHERE, StatelessGameService


class MatchmakingError(ValueError):
    """Domain error for invalid matchmaking operations."""


class MatchmakingCooldownError(MatchmakingError):
    """Raised when a player is under a temporary AFK/abandonment cooldown."""


def _is_future_iso(raw: Any) -> bool:
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt > datetime.now(timezone.utc)


def _compatible_time_control(tc_a: str, tc_b: str, *, ranked: bool) -> str | None:
    if tc_a == tc_b:
        if tc_a == "any":
            resolved = str(MATCHMAKING_CONFIG["default_any_time_control"])
        else:
            resolved = tc_a
    elif tc_a == "any":
        resolved = tc_b
    elif tc_b == "any":
        resolved = tc_a
    else:
        return None
    if ranked and resolved not in RANKED_TIME_CONTROLS:
        return None
    return resolved if resolved in TIME_CONTROLS else None


def _allowed_window(elapsed_seconds: float) -> float:
    unrestricted = float(MATCHMAKING_CONFIG["unrestricted_after_seconds"])
    if elapsed_seconds >= unrestricted:
        return 10000.0
    base = float(MATCHMAKING_CONFIG["initial_window"])
    growth = float(MATCHMAKING_CONFIG["widen_per_second"]) * max(0.0, elapsed_seconds)
    return min(float(MATCHMAKING_CONFIG["max_window"]), base + growth)


def _choose_colors(user_a: int, hist_a: list[str], user_b: int, hist_b: list[str]) -> tuple[int, int]:
    """Balance white/black assignment using recent color history."""
    score_a = sum(1 if c == "white" else -1 for c in hist_a[-5:])
    score_b = sum(1 if c == "white" else -1 for c in hist_b[-5:])
    # Lower score = played fewer white games recently -> assign White.
    if score_a < score_b:
        return user_a, user_b
    if score_b < score_a:
        return user_b, user_a
    last_a = hist_a[-1] if hist_a else ""
    last_b = hist_b[-1] if hist_b else ""
    if last_a == "black" and last_b != "black":
        return user_a, user_b
    if last_b == "black" and last_a != "black":
        return user_b, user_a
    return (user_a, user_b) if (user_a + user_b) % 2 == 0 else (user_b, user_a)


class MatchmakingService:
    """Transactional automatic matchmaking for ranked and casual human-vs-human play."""

    def __init__(
        self,
        db: Any,
        *,
        games: StatelessGameService | None = None,
        ratings: RatingService | None = None,
        afk: AfkService | None = None,
        transport: RealtimeTransport | None = None,
    ) -> None:
        self.db = db
        self.ratings = ratings or RatingService(db)
        self.afk = afk or AfkService(db)
        self.transport = transport
        self.games = games or StatelessGameService(db, ratings=self.ratings, afk=self.afk, transport=transport)

    def _user_channel(self, user_id: int) -> str:
        return f"matchmaking:{int(user_id)}"

    def _recent_color_history(self, tx: Any, user_id: int, limit: int = 5) -> list[str]:
        rows = tx.fetch_all(
            "SELECT white_id, black_id FROM games WHERE mode = 'online' AND is_bot = 0 "
            "AND (white_id = ? OR black_id = ?) AND status = 'finished' ORDER BY id DESC LIMIT ?",
            (int(user_id), int(user_id), limit),
        )
        history: list[str] = []
        for row in reversed(rows):
            history.append("white" if row["white_id"] is not None and int(row["white_id"]) == int(user_id) else "black")
        return history

    def _played_recently(self, tx: Any, user_a: int, user_b: int, now: float) -> bool:
        minutes = int(MATCHMAKING_CONFIG["repeat_opponent_lookback_minutes"])
        since_iso = (datetime.fromtimestamp(now, tz=timezone.utc) - timedelta(minutes=minutes)).isoformat()
        row = tx.fetch_one(
            "SELECT id FROM games WHERE mode = 'online' AND is_bot = 0 AND created_at >= ? "
            "AND ((white_id = ? AND black_id = ?) OR (white_id = ? AND black_id = ?)) LIMIT 1",
            (since_iso, int(user_a), int(user_b), int(user_b), int(user_a)),
        )
        return row is not None

    def _validate_eligible_tx(self, tx: Any, user_id: int, *, ranked: bool, now: float) -> dict[str, Any]:
        user = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
        if user is None:
            raise MatchmakingError("User account not found.")
        if _is_future_iso(user["banned_until"]):
            raise MatchmakingError("Your account is banned from online matchmaking.")
        if _is_future_iso(user["suspended_until"]):
            raise MatchmakingError("Your account is temporarily suspended from matchmaking.")
        if ranked and bool(int(user["is_guest"] or 0)):
            raise MatchmakingError("Ranked matchmaking requires a registered account. Guests can play casual mode.")
        cooldown = self.afk.cooldown_status(int(user_id), tx=tx, now=now)
        if cooldown["in_cooldown"]:
            raise MatchmakingCooldownError(
                f"Matchmaking cooldown active ({cooldown['remaining_seconds']}s remaining due to recent AFK/abandonment)."
            )
        active = tx.fetch_one(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} AND rated = ? "
            "AND (white_id = ? OR black_id = ?) LIMIT 1",
            (1 if ranked else 0, int(user_id), int(user_id)),
        )
        if active is not None:
            raise MatchmakingError(f"You are already in an active game (#{active['id']}).")
        return dict(user)

    def _cleanup_stale_tx(self, tx: Any, now: float) -> int:
        cutoff = now - float(MATCHMAKING_CONFIG["heartbeat_timeout_seconds"])
        return tx.rowcount(
            "DELETE FROM matchmaking_queue WHERE status = 'searching' AND heartbeat_at < ?",
            (cutoff,),
        )

    def cleanup_stale(self, *, now: float | None = None) -> int:
        moment = now if now is not None else time.time()
        with self.db.transaction() as tx:
            return self._cleanup_stale_tx(tx, moment)

    def join(
        self,
        user_id: int,
        *,
        time_control: str = "rapid",
        ranked: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        tc = (time_control or "rapid").strip().lower()
        if tc != "any" and tc not in TIME_CONTROLS:
            raise MatchmakingError(f"Unsupported time control: {tc}")
        if ranked and tc != "any" and tc not in RANKED_TIME_CONTROLS:
            raise MatchmakingError(f"Time control '{tc}' cannot be played in ranked mode.")

        self.games.cleanup_user_games(user_id, now=moment)

        matched_game_id: int | None = None
        paired_users: tuple[int, int] | None = None
        with self.db.transaction() as tx:
            self._cleanup_stale_tx(tx, moment)
            user = self._validate_eligible_tx(tx, int(user_id), ranked=ranked, now=moment)
            pool = rating_pool_for(str(MATCHMAKING_CONFIG["default_any_time_control"]) if tc == "any" else tc)
            rating_val = self.ratings.get_rating(int(user_id), pool, tx=tx)["rating"]
            colors = self._recent_color_history(tx, int(user_id))

            tx.execute(
                "INSERT OR REPLACE INTO matchmaking_queue "
                "(user_id, username, display_name, time_control, ranked, rating, color_history, "
                "joined_at, heartbeat_at, matched_game_id, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'searching')",
                (
                    int(user_id),
                    str(user["username"]),
                    str(user["display_name"] or user["username"]),
                    tc,
                    1 if ranked else 0,
                    int(rating_val),
                    json.dumps(colors),
                    moment,
                    moment,
                ),
            )
            matched_game_id, paired_users = self._try_pair_tx(tx, int(user_id), moment)

        status = self._project_status(int(user_id), now=moment)
        if matched_game_id is not None and paired_users is not None:
            self._notify_match(matched_game_id, paired_users, moment)
        return status

    def poll(self, user_id: int, *, now: float | None = None) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        self.games.cleanup_user_games(user_id, now=moment)

        matched_game_id: int | None = None
        paired_users: tuple[int, int] | None = None
        with self.db.transaction() as tx:
            self._cleanup_stale_tx(tx, moment)
            entry = tx.fetch_one("SELECT * FROM matchmaking_queue WHERE user_id = ?", (int(user_id),))
            if entry is not None and str(entry["status"]) == "searching":
                tx.execute(
                    "UPDATE matchmaking_queue SET heartbeat_at = ? WHERE user_id = ? AND status = 'searching'",
                    (moment, int(user_id)),
                )
                matched_game_id, paired_users = self._try_pair_tx(tx, int(user_id), moment)

        status = self._project_status(int(user_id), now=moment)
        if matched_game_id is not None and paired_users is not None:
            self._notify_match(matched_game_id, paired_users, moment)
        return status

    def cancel(self, user_id: int) -> dict[str, Any]:
        with self.db.transaction() as tx:
            tx.execute(
                "DELETE FROM matchmaking_queue WHERE user_id = ? AND status = 'searching'",
                (int(user_id),),
            )
        return {"status": "idle", "cancelled": True}

    def _try_pair_tx(self, tx: Any, seeker_id: int, now: float) -> tuple[int | None, tuple[int, int] | None]:
        lock_clause = " FOR UPDATE SKIP LOCKED" if getattr(tx, "supports_skip_locked", False) else ""
        seeker = tx.fetch_one(
            f"SELECT * FROM matchmaking_queue WHERE user_id = ? AND status = 'searching'{lock_clause}",
            (int(seeker_id),),
        )
        if seeker is None:
            return None, None

        ranked = bool(int(seeker["ranked"] or 0))
        seeker_tc = str(seeker["time_control"])
        seeker_rating = int(seeker["rating"])
        seeker_wait = max(0.0, now - float(seeker["joined_at"]))
        seeker_window = _allowed_window(seeker_wait)
        cutoff = now - float(MATCHMAKING_CONFIG["heartbeat_timeout_seconds"])

        candidates = tx.fetch_all(
            "SELECT * FROM matchmaking_queue "
            "WHERE status = 'searching' AND ranked = ? AND user_id != ? AND heartbeat_at >= ? "
            f"ORDER BY joined_at ASC{lock_clause}",
            (1 if ranked else 0, int(seeker_id), cutoff),
        )
        if not candidates:
            return None, None

        avoid_repeat_secs = float(MATCHMAKING_CONFIG["repeat_opponent_avoid_seconds"])
        best_candidate: dict[str, Any] | None = None
        best_tc: str | None = None
        best_diff: int = 10**9

        # Also track closest compatible candidate regardless of Elo window so that
        # when the server is low on players, 2+ searching players still get paired.
        fallback_candidate: dict[str, Any] | None = None
        fallback_tc: str | None = None
        fallback_diff: int = 10**9

        for row in candidates:
            cand = dict(row)
            cand_id = int(cand["user_id"])
            resolved_tc = _compatible_time_control(seeker_tc, str(cand["time_control"]), ranked=ranked)
            if resolved_tc is None:
                continue
            cand_wait = max(0.0, now - float(cand["joined_at"]))
            cand_window = _allowed_window(cand_wait)
            diff = abs(seeker_rating - int(cand["rating"]))

            try:
                self._validate_eligible_tx(tx, cand_id, ranked=ranked, now=now)
            except MatchmakingError:
                tx.execute("DELETE FROM matchmaking_queue WHERE user_id = ?", (cand_id,))
                continue

            if diff < fallback_diff:
                fallback_diff = diff
                fallback_candidate = cand
                fallback_tc = resolved_tc

            if diff > max(seeker_window, cand_window):
                continue

            max_wait = max(seeker_wait, cand_wait)
            if max_wait < avoid_repeat_secs and self._played_recently(tx, seeker_id, cand_id, now):
                continue

            if diff < best_diff:
                best_diff = diff
                best_candidate = cand
                best_tc = resolved_tc

        # Low-population fallback: pick the closest Elo opponent even if the gap exceeds the window.
        if best_candidate is None and fallback_candidate is not None and fallback_tc is not None:
            best_candidate = fallback_candidate
            best_tc = fallback_tc
            best_diff = fallback_diff

        if best_candidate is None or best_tc is None:
            return None, None

        cand_id = int(best_candidate["user_id"])
        hist_a = self._parse_colors(seeker["color_history"])
        hist_b = self._parse_colors(best_candidate["color_history"])
        white_id, black_id = _choose_colors(seeker_id, hist_a, cand_id, hist_b)

        game_id = self.games.create_game_tx(
            tx,
            white_id=white_id,
            black_id=black_id,
            time_control=best_tc,
            rated=ranked,
            now=now,
        )
        claimed_a = tx.rowcount(
            "UPDATE matchmaking_queue SET status = 'matched', matched_game_id = ?, heartbeat_at = ? "
            "WHERE user_id = ? AND status = 'searching'",
            (game_id, now, seeker_id),
        )
        claimed_b = tx.rowcount(
            "UPDATE matchmaking_queue SET status = 'matched', matched_game_id = ?, heartbeat_at = ? "
            "WHERE user_id = ? AND status = 'searching'",
            (game_id, now, cand_id),
        )
        if claimed_a != 1 or claimed_b != 1:
            raise MatchmakingError("Concurrent matchmaking claim conflict; retry poll.")
        return game_id, (white_id, black_id)

    @staticmethod
    def _parse_colors(raw: Any) -> list[str]:
        try:
            parsed = json.loads(str(raw or "[]"))
            return [str(x) for x in parsed] if isinstance(parsed, list) else []
        except ValueError:
            return []

    def _project_status(self, user_id: int, *, now: float) -> dict[str, Any]:
        entry = self.db.fetch_one("SELECT * FROM matchmaking_queue WHERE user_id = ?", (int(user_id),))
        cooldown = self.afk.cooldown_status(int(user_id), now=now)
        cutoff = now - float(MATCHMAKING_CONFIG["heartbeat_timeout_seconds"])
        count_row = self.db.fetch_one(
            "SELECT COUNT(*) AS cnt FROM matchmaking_queue WHERE status = 'searching' AND heartbeat_at >= ?",
            (cutoff,),
        )
        searching_total = int(count_row["cnt"] or 0) if count_row else 0

        if entry is None:
            active = self.games.active_game_for_user(int(user_id), now=now)
            if active is not None:
                return {
                    "status": "matched",
                    "game_id": active["id"],
                    "game": active,
                    "searching_count": searching_total,
                    "cooldown": cooldown,
                }
            return {
                "status": "idle",
                "searching_count": searching_total,
                "cooldown": cooldown,
            }

        if str(entry["status"]) == "matched" and entry["matched_game_id"] is not None:
            gid = int(entry["matched_game_id"])
            game_state = self.games.get_game(gid, viewer_id=int(user_id), now=now)
            if game_state["status"] != "active":
                self.db.execute("DELETE FROM matchmaking_queue WHERE user_id = ?", (int(user_id),))
                return {"status": "idle", "searching_count": searching_total, "cooldown": cooldown}
            my_color = "white" if game_state.get("white_id") == int(user_id) else "black"
            opp_name = game_state["black_name"] if my_color == "white" else game_state["white_name"]
            opp_elo = game_state["black_elo"] if my_color == "white" else game_state["white_elo"]
            return {
                "status": "matched",
                "game_id": gid,
                "color": my_color,
                "opponent": {
                    "name": opp_name,
                    "rating": opp_elo,
                    "rank": rank_for_rating(opp_elo),
                },
                "game": game_state,
                "searching_count": searching_total,
                "cooldown": cooldown,
            }

        elapsed = max(0.0, now - float(entry["joined_at"]))
        ranked = bool(int(entry["ranked"] or 0))
        window = _allowed_window(elapsed)
        bot_offer = (not ranked) and elapsed >= float(MATCHMAKING_CONFIG["casual_bot_offer_seconds"])
        est_wait = max(5, int(round(20.0 / max(1, searching_total))))
        return {
            "status": "searching",
            "time_control": str(entry["time_control"]),
            "ranked": ranked,
            "rating": int(entry["rating"]),
            "rating_window": int(min(9999, round(window))),
            "elapsed_seconds": int(round(elapsed)),
            "estimated_wait_seconds": est_wait,
            "searching_count": searching_total,
            "offer_bot": bot_offer,
            "poll_interval_ms": int(MATCHMAKING_CONFIG["poll_interval_ms"]),
            "cooldown": cooldown,
        }

    def _notify_match(self, game_id: int, paired_users: tuple[int, int], now: float) -> None:
        state_w = self.games.get_game(game_id, viewer_id=paired_users[0], now=now)
        if self.transport is not None:
            self.transport.publish(f"game:{game_id}", "game_state", state_w)
            for uid in paired_users:
                proj = self._project_status(uid, now=now)
                self.transport.publish(self._user_channel(uid), "match_found", proj)

    def queue_snapshot(self, *, now: float | None = None) -> list[dict[str, Any]]:
        moment = now if now is not None else time.time()
        cutoff = moment - float(MATCHMAKING_CONFIG["heartbeat_timeout_seconds"])
        rows = self.db.fetch_all(
            "SELECT * FROM matchmaking_queue WHERE status = 'searching' AND heartbeat_at >= ? ORDER BY joined_at ASC",
            (cutoff,),
        )
        return [
            {
                "user_id": int(r["user_id"]),
                "username": str(r["username"]),
                "display_name": str(r["display_name"]),
                "time_control": str(r["time_control"]),
                "ranked": bool(int(r["ranked"] or 0)),
                "rating": int(r["rating"]),
                "waiting_seconds": max(0, int(round(moment - float(r["joined_at"])))),
            }
            for r in rows
        ]


__all__ = ["MatchmakingCooldownError", "MatchmakingError", "MatchmakingService"]
