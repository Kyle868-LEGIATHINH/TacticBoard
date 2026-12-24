"""AFK, abandonment and no-show rolling incident tracker and escalation policy."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from .config import AFK_CONFIG

_INCIDENT_POINTS: dict[str, float] = {
    "no_show": 0.75,
    "timeout": 1.0,
    "afk": 1.0,
    "abandonment": 1.25,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AfkService:
    """Track AFK / abandonment / no-show counts with decay, cooldowns and rating penalties."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def active_score(self, user_id: int, *, tx: Any | None = None, now: float | None = None) -> float:
        moment = now if now is not None else time.time()
        window_seconds = float(AFK_CONFIG["rolling_window_hours"]) * 3600.0
        decay_seconds = max(3600.0, float(AFK_CONFIG["decay_hours_per_point"]) * 3600.0)
        cutoff = moment - window_seconds
        conn = tx if tx is not None else self.db
        rows = conn.fetch_all(
            "SELECT points, created_at FROM afk_records "
            "WHERE user_id = ? AND cleared_at IS NULL AND created_at >= ?",
            (int(user_id), cutoff),
        )
        score = 0.0
        for row in rows:
            age = max(0.0, moment - float(row["created_at"]))
            decayed = max(0.0, float(row["points"]) - (age / decay_seconds))
            score += decayed
        return round(score, 3)

    def cooldown_status(self, user_id: int, *, tx: Any | None = None, now: float | None = None) -> dict[str, Any]:
        moment = now if now is not None else time.time()
        conn = tx if tx is not None else self.db
        row = conn.fetch_one(
            "SELECT cooldown_until, action_taken, kind FROM afk_records "
            "WHERE user_id = ? AND cleared_at IS NULL AND cooldown_until IS NOT NULL AND cooldown_until > ? "
            "ORDER BY cooldown_until DESC LIMIT 1",
            (int(user_id), moment),
        )
        score = self.active_score(user_id, tx=tx, now=moment)
        if row is None:
            return {
                "in_cooldown": False,
                "remaining_seconds": 0,
                "cooldown_until": None,
                "active_score": score,
                "last_action": None,
            }
        until = float(row["cooldown_until"])
        return {
            "in_cooldown": True,
            "remaining_seconds": max(1, int(round(until - moment))),
            "cooldown_until": datetime.fromtimestamp(until, tz=timezone.utc).isoformat(),
            "active_score": score,
            "last_action": str(row["action_taken"]),
        }

    def apply_escalation(
        self,
        tx: Any,
        *,
        user_id: int,
        game_id: int | None,
        kind: str,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Record one AFK/abandonment/no-show incident inside an open transaction."""
        moment = now if now is not None else time.time()
        points = float(_INCIDENT_POINTS.get(kind, 1.0))
        prior_score = self.active_score(user_id, tx=tx, now=moment)
        total_score = round(prior_score + points, 3)

        selected = {"action": "warning", "cooldown_seconds": 0, "penalty_points": 0, "flag_admin": False}
        for step in AFK_CONFIG["escalation_steps"]:
            if total_score >= float(step["min_score"]):
                selected = dict(step)

        cooldown_secs = int(selected["cooldown_seconds"])
        cooldown_until = (moment + cooldown_secs) if cooldown_secs > 0 else None
        max_pen = int(AFK_CONFIG["max_extra_rating_penalty"])
        penalty_points = 0 if kind == "no_show" else min(max_pen, int(selected["penalty_points"]))

        record_id = tx.execute(
            "INSERT INTO afk_records "
            "(user_id, game_id, kind, points, action_taken, cooldown_until, penalty_points, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(user_id),
                game_id,
                kind,
                points,
                str(selected["action"]),
                cooldown_until,
                penalty_points,
                moment,
            ),
        )
        if bool(selected.get("flag_admin")) and game_id is not None:
            tx.execute(
                "UPDATE games SET fair_play_flag = 1, "
                "fair_play_reason = CASE WHEN fair_play_reason = '' THEN 'repeat_afk_escalation' "
                "ELSE fair_play_reason || ',repeat_afk_escalation' END WHERE id = ?",
                (int(game_id),),
            )
        return {
            "record_id": record_id,
            "kind": kind,
            "active_score": total_score,
            "action": str(selected["action"]),
            "cooldown_seconds": cooldown_secs,
            "cooldown_until": (
                datetime.fromtimestamp(cooldown_until, tz=timezone.utc).isoformat()
                if cooldown_until is not None
                else None
            ),
            "penalty_points": penalty_points,
            "flagged_admin": bool(selected.get("flag_admin")),
        }

    def list_records(self, user_id: int | None = None, *, include_cleared: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if user_id is not None:
            clauses.append("a.user_id = ?")
            params.append(int(user_id))
        if not include_cleared:
            clauses.append("a.cleared_at IS NULL")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetch_all(
            f"SELECT a.*, u.username, u.display_name FROM afk_records a "
            f"JOIN users u ON u.id = a.user_id {where} ORDER BY a.created_at DESC LIMIT ?",
            tuple([*params, safe_limit]),
        )
        return [
            {
                "id": int(row["id"]),
                "user_id": int(row["user_id"]),
                "username": str(row["username"]),
                "display_name": str(row["display_name"]),
                "game_id": row["game_id"],
                "kind": str(row["kind"]),
                "points": float(row["points"]),
                "action_taken": str(row["action_taken"]),
                "cooldown_until": (
                    datetime.fromtimestamp(float(row["cooldown_until"]), tz=timezone.utc).isoformat()
                    if row["cooldown_until"] is not None
                    else None
                ),
                "penalty_points": int(row["penalty_points"] or 0),
                "cleared_at": row["cleared_at"],
                "created_at": datetime.fromtimestamp(float(row["created_at"]), tz=timezone.utc).isoformat(),
            }
            for row in rows
        ]

    def clear_records(self, user_id: int, *, cleared_by: int | None = None, tx: Any | None = None) -> int:
        now_iso = _now_iso()
        if tx is not None:
            return tx.rowcount(
                "UPDATE afk_records SET cleared_at = ?, cleared_by = ? "
                "WHERE user_id = ? AND cleared_at IS NULL",
                (now_iso, cleared_by, int(user_id)),
            )
        with self.db.transaction() as open_tx:
            return open_tx.rowcount(
                "UPDATE afk_records SET cleared_at = ?, cleared_by = ? "
                "WHERE user_id = ? AND cleared_at IS NULL",
                (now_iso, cleared_by, int(user_id)),
            )


__all__ = ["AfkService"]
