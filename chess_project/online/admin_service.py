"""Admin and moderator service with server-side RBAC, re-auth and append-only audit logging."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from chess_project.services.accounts import AccountService

from .afk import AfkService
from .config import FEATURE_FLAG_DEFAULTS, RATING_CONFIG
from .matchmaking import MatchmakingService
from .migrations.runner import current_version
from .ratings import RATING_STATUS_PRESETS, RatingService, rating_status_for_rd
from .sessions import LoginThrottle
from .stateless_games import ACTIVE_ONLINE_WHERE, StatelessGameService

VALID_ROLES = {"user", "moderator", "subadmin", "admin"}
STAFF_ROLES = {"moderator", "subadmin", "admin"}


class AdminError(ValueError):
    """Invalid admin or moderation request."""


class AdminForbiddenError(PermissionError):
    """Caller lacks the required role for this operation (HTTP 403)."""


class AdminReauthError(PermissionError):
    """Dangerous action rejected due to missing, invalid or throttled password verification."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_reason(reason: str) -> str:
    cleaned = (reason or "").strip()
    if len(cleaned) < 3:
        raise AdminError("A reason (at least 3 characters) is required for this action.")
    return cleaned[:400]


class AdminService:
    """Server-enforced admin and moderator operations with mandatory audit logging."""

    def __init__(
        self,
        db: Any,
        *,
        accounts: AccountService | None = None,
        ratings: RatingService | None = None,
        afk: AfkService | None = None,
        games: StatelessGameService | None = None,
        matchmaking: MatchmakingService | None = None,
    ) -> None:
        self.db = db
        self.accounts = accounts or AccountService(db)
        self.ratings = ratings or RatingService(db)
        self.afk = afk or AfkService(db)
        self.games = games or StatelessGameService(db, ratings=self.ratings, afk=self.afk)
        self.matchmaking = matchmaking or MatchmakingService(
            db, games=self.games, ratings=self.ratings, afk=self.afk
        )
        self.reauth_throttle = LoginThrottle(db, max_failures=5, window_seconds=900)

    def _require_staff(self, actor: dict[str, Any] | None, *, admin_only: bool = False) -> dict[str, Any]:
        if not actor or not actor.get("id"):
            raise AdminForbiddenError("Admin authentication required.")
        row = self.db.fetch_one("SELECT id, username, role, banned_until, suspended_until FROM users WHERE id = ?", (int(actor["id"]),))
        if row is None:
            raise AdminForbiddenError("Actor account not found.")
        role = str(row["role"] or "user")
        if admin_only and role != "admin":
            raise AdminForbiddenError("Administrator privileges required.")
        if role not in STAFF_ROLES:
            raise AdminForbiddenError("Moderator or administrator privileges required.")
        return {"id": int(row["id"]), "username": str(row["username"]), "role": role}

    def _require_reauth(self, staff: dict[str, Any], admin_password: str) -> None:
        key = f"admin_reauth:{staff['id']}"
        allowed, retry_after = self.reauth_throttle.check(key)
        if not allowed:
            raise AdminReauthError(f"Too many failed password checks. Try again in {retry_after} seconds.")
        if not admin_password:
            raise AdminReauthError("Re-entering your admin password is required for this dangerous action.")
        if not self.accounts.verify_password(staff["id"], admin_password):
            self.reauth_throttle.record(key, succeeded=False)
            raise AdminReauthError("Admin password verification failed.")
        self.reauth_throttle.record(key, succeeded=True)

    @staticmethod
    def _audit_tx(
        tx: Any,
        staff: dict[str, Any],
        *,
        action: str,
        target_type: str,
        target_id: str | int,
        reason: str = "",
        details: dict[str, Any] | None = None,
    ) -> int:
        return tx.execute(
            "INSERT INTO audit_log "
            "(actor_id, actor_username, actor_role, action, target_type, target_id, reason, details_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(staff["id"]),
                str(staff["username"]),
                str(staff["role"]),
                action,
                target_type,
                str(target_id),
                reason,
                json.dumps(details or {}, sort_keys=True),
                _now_iso(),
            ),
        )

    def _ensure_can_act_on(self, staff: dict[str, Any], target_row: Any) -> None:
        target_role = str(target_row["role"] or "user")
        if staff["role"] == "moderator" and target_role in {"subadmin", "admin"}:
            raise AdminForbiddenError("Moderators cannot perform actions on sub-admins or administrators.")
        if staff["role"] == "subadmin" and target_role == "admin":
            raise AdminForbiddenError("Sub-admins cannot perform actions on administrators.")

    # --- Users & moderation ---

    def list_users(
        self,
        actor: dict[str, Any] | None,
        *,
        query: str = "",
        role: str = "",
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        is_admin = staff["role"] == "admin"
        safe_page = max(1, int(page))
        safe_size = max(1, min(100, int(page_size)))
        offset = (safe_page - 1) * safe_size

        clauses: list[str] = []
        params: list[Any] = []
        q = (query or "").strip()
        if q:
            like = f"%{q}%"
            if is_admin:
                clauses.append("(username LIKE ? OR display_name LIKE ? OR email LIKE ?)")
                params.extend([like, like, like])
            else:
                clauses.append("(username LIKE ? OR display_name LIKE ?)")
                params.extend([like, like])
        if role and role in VALID_ROLES:
            clauses.append("role = ?")
            params.append(role)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        total_row = self.db.fetch_one(f"SELECT COUNT(*) AS cnt FROM users {where}", tuple(params))
        total = int(total_row["cnt"] or 0) if total_row else 0
        rows = self.db.fetch_all(
            f"SELECT * FROM users {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            tuple([*params, safe_size, offset]),
        )
        users: list[dict[str, Any]] = []
        for row in rows:
            pub = self.accounts._public_user(row)
            if not is_admin:
                pub.pop("email", None)
            all_r = self.ratings.all_ratings(int(row["id"]))
            pub["ratings_detail"] = {
                pool: {
                    "rating": info["rating"],
                    "provisional": bool(info["provisional"]),
                    "games_played": int(info["games_played"]),
                    "rd": round(float(info["rd"]), 1),
                    "rating_status": rating_status_for_rd(float(info["rd"])),
                }
                for pool, info in all_r.items()
            }
            users.append(pub)
        return {"page": safe_page, "page_size": safe_size, "total": total, "users": users}

    def moderate_user(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        kind: str,
        reason: str,
        duration_hours: float | None = None,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_reason = _require_reason(reason)
        act = (kind or "").strip().lower()
        if act not in {"suspend", "ban", "mute", "unsuspend", "unban", "unmute"}:
            raise AdminError(f"Unsupported moderation action: {kind}")

        target = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (int(target_user_id),))
        if target is None:
            raise AdminError("Target user not found.")
        self._ensure_can_act_on(staff, target)
        if int(target["id"]) == staff["id"] and act in {"suspend", "ban"}:
            raise AdminError("You cannot suspend or ban your own account.")

        now = datetime.now(timezone.utc)
        col_map = {
            "suspend": "suspended_until",
            "unsuspend": "suspended_until",
            "ban": "banned_until",
            "unban": "banned_until",
            "mute": "muted_until",
            "unmute": "muted_until",
        }
        col = col_map[act]
        is_revoke = act.startswith("un")
        if is_revoke:
            until_iso: str | None = None
        else:
            hours = float(duration_hours) if duration_hours is not None else (24.0 * 3650 if act == "ban" else 24.0)
            until_iso = (now + timedelta(hours=max(0.1, hours))).isoformat()

        with self.db.transaction() as tx:
            tx.execute(
                f"UPDATE users SET {col} = ?, updated_at = ? WHERE id = ?",
                (until_iso, now.isoformat(), int(target_user_id)),
            )
            if is_revoke:
                base_kind = act[2:]
                tx.execute(
                    "UPDATE bans SET revoked_at = ?, revoked_by = ? WHERE user_id = ? AND kind = ? AND revoked_at IS NULL",
                    (now.isoformat(), staff["id"], int(target_user_id), base_kind),
                )
            else:
                tx.execute(
                    "INSERT INTO bans (user_id, kind, reason, expires_at, created_by, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (int(target_user_id), act, clean_reason, until_iso, staff["id"], now.isoformat()),
                )
                if act in {"suspend", "ban"}:
                    tx.execute("DELETE FROM sessions WHERE user_id = ?", (int(target_user_id),))
                    tx.execute("DELETE FROM matchmaking_queue WHERE user_id = ?", (int(target_user_id),))

            self._audit_tx(
                tx,
                staff,
                action=f"user.{act}",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={"expires_at": until_iso},
            )

        updated = self.accounts.get_user(int(target_user_id))
        if updated and staff["role"] != "admin":
            updated.pop("email", None)
        return updated or {}

    def change_role(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        new_role: str,
        reason: str,
        admin_password: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor, admin_only=True)
        self._require_reauth(staff, admin_password)
        clean_reason = _require_reason(reason)
        role_val = (new_role or "").strip().lower()
        if role_val not in VALID_ROLES:
            raise AdminError(f"Invalid role: {new_role}")

        with self.db.transaction() as tx:
            target = tx.fetch_one("SELECT * FROM users WHERE id = ?", (int(target_user_id),))
            if target is None:
                raise AdminError("Target user not found.")
            if bool(int(target["is_guest"] or 0)) and role_val != "user":
                raise AdminError("Guest accounts cannot be promoted to staff roles.")
            old_role = str(target["role"] or "user")
            if old_role == "admin" and role_val != "admin":
                admins = tx.fetch_one("SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'")
                if not admins or int(admins["cnt"] or 0) <= 1:
                    raise AdminError("Cannot demote the last remaining administrator.")
            tx.execute(
                "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
                (role_val, _now_iso(), int(target_user_id)),
            )
            self._audit_tx(
                tx,
                staff,
                action="user.change_role",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={"old_role": old_role, "new_role": role_val},
            )
        return self.accounts.get_user(int(target_user_id)) or {}

    def adjust_rating(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        time_control: str,
        new_rating: int | None = None,
        reason: str,
        provisional: bool | None = None,
        rating_status: str | None = None,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_reason = _require_reason(reason)
        target = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (int(target_user_id),))
        if target is None:
            raise AdminError("Target user not found.")
        self._ensure_can_act_on(staff, target)

        preset: dict[str, Any] | None = None
        if rating_status:
            key = str(rating_status).strip().lower()
            preset = RATING_STATUS_PRESETS.get(key)
            if preset is None:
                raise AdminError(f"Unknown rating_status: {rating_status}")
            if provisional is None:
                provisional = bool(preset["provisional"])

        with self.db.transaction() as tx:
            before = self.ratings.get_rating(int(target_user_id), time_control, tx=tx)
            target_rating = int(before["rating"]) if new_rating is None else int(new_rating)
            after = self.ratings.adjust_rating(
                tx,
                user_id=int(target_user_id),
                time_control=time_control,
                new_rating=target_rating,
                reason=clean_reason,
                reset=False,
                provisional=provisional,
                rd=float(preset["rd"]) if preset is not None else None,
            )
            self._audit_tx(
                tx,
                staff,
                action="rating.adjust",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={
                    "time_control": after["time_control"],
                    "old_rating": before["rating"],
                    "new_rating": after["rating"],
                    "old_rd": round(float(before["rd"]), 1),
                    "new_rd": round(float(after["rd"]), 1),
                    "rating_status": str(rating_status).strip().lower() if preset else None,
                    "old_provisional": bool(before["provisional"]),
                    "new_provisional": bool(after["provisional"]),
                },
            )
        after["rating_status"] = rating_status_for_rd(float(after["rd"]))
        return after

    def reset_rating(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        time_control: str,
        reason: str,
        admin_password: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor, admin_only=True)
        self._require_reauth(staff, admin_password)
        clean_reason = _require_reason(reason)
        target = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (int(target_user_id),))
        if target is None:
            raise AdminError("Target user not found.")

        init_val = int(RATING_CONFIG["initial_rating"])
        with self.db.transaction() as tx:
            before = self.ratings.get_rating(int(target_user_id), time_control, tx=tx)
            after = self.ratings.adjust_rating(
                tx,
                user_id=int(target_user_id),
                time_control=time_control,
                new_rating=init_val,
                reason=clean_reason,
                reset=True,
            )
            self._audit_tx(
                tx,
                staff,
                action="rating.reset",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={
                    "time_control": after["time_control"],
                    "old_rating": before["rating"],
                    "new_rating": after["rating"],
                },
            )
        return after

    def delete_account(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        reason: str,
        admin_password: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor, admin_only=True)
        self._require_reauth(staff, admin_password)
        clean_reason = _require_reason(reason)
        if int(target_user_id) == staff["id"]:
            raise AdminError("You cannot delete your own admin account.")

        with self.db.transaction() as tx:
            target = tx.fetch_one("SELECT id, username, role FROM users WHERE id = ?", (int(target_user_id),))
            if target is None:
                raise AdminError("Target user not found.")
            if str(target["role"]) == "admin":
                admins = tx.fetch_one("SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'")
                if not admins or int(admins["cnt"] or 0) <= 1:
                    raise AdminError("Cannot delete the last remaining administrator.")
            self._audit_tx(
                tx,
                staff,
                action="user.delete",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={"username": str(target["username"]), "role": str(target["role"])},
            )
            tx.execute("DELETE FROM users WHERE id = ?", (int(target_user_id),))
        return {"deleted": True, "user_id": int(target_user_id)}

    # --- Games, reversals, AFK, fair play and reports ---

    def list_live_games(self, actor: dict[str, Any] | None, *, limit: int = 50) -> list[dict[str, Any]]:
        self._require_staff(actor)
        rows = self.db.fetch_all(
            f"SELECT id FROM games WHERE {ACTIVE_ONLINE_WHERE} ORDER BY id DESC LIMIT ?",
            (max(1, min(200, int(limit))),),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            state = self.games.finalize_if_expired(int(row["id"]))
            if state and state["status"] == "active":
                items.append(state)
        return items

    def list_recent_online_games(
        self,
        actor: dict[str, Any] | None,
        *,
        flagged_only: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        self._require_staff(actor)
        extra = " AND fair_play_flag = 1" if flagged_only else ""
        rows = self.db.fetch_all(
            f"SELECT id, white_id, black_id, white_name, black_name, time_control, rated, status, "
            f"result, result_reason, move_number, fair_play_flag, fair_play_reason, created_at, finished_at "
            f"FROM games WHERE mode = 'online' AND is_bot = 0{extra} ORDER BY id DESC LIMIT ?",
            (max(1, min(200, int(limit))),),
        )
        return [dict(r) for r in rows]

    def cancel_live_game(
        self,
        actor: dict[str, Any] | None,
        game_id: int,
        *,
        reason: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_reason = _require_reason(reason)
        with self.db.transaction() as tx:
            game = tx.fetch_one(
                "SELECT * FROM games WHERE id = ? AND mode = 'online' AND is_bot = 0",
                (int(game_id),),
            )
            if game is None:
                raise AdminError("Online game not found.")
            if str(game["status"]) != "active":
                raise AdminError("Game is not active.")
            tx.execute(
                "UPDATE games SET status = 'aborted', result = '*', result_reason = 'admin_cancelled', "
                "abort_reason = ?, finalized = 1, finished_at = ?, draw_offer_by = NULL WHERE id = ?",
                (clean_reason, _now_iso(), int(game_id)),
            )
            self._audit_tx(
                tx,
                staff,
                action="game.cancel",
                target_type="game",
                target_id=int(game_id),
                reason=clean_reason,
            )
        state = self.games.get_game(int(game_id))
        self.games._publish(int(game_id), state)
        return state

    def reverse_game_result(
        self,
        actor: dict[str, Any] | None,
        game_id: int,
        *,
        reason: str,
        admin_password: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor, admin_only=True)
        self._require_reauth(staff, admin_password)
        clean_reason = _require_reason(reason)

        with self.db.transaction() as tx:
            game = tx.fetch_one("SELECT * FROM games WHERE id = ?", (int(game_id),))
            if game is None:
                raise AdminError("Game not found.")
            if str(game["status"]) == "active":
                raise AdminError("Active games must be cancelled rather than reversed.")
            if str(game["result_reason"]) == "reversed":
                raise AdminError("This game result has already been reversed.")

            restored = self.ratings.reverse_game_result(tx, int(game_id), reason=clean_reason)
            tx.execute(
                "UPDATE games SET status = 'aborted', result = '*', result_reason = 'reversed', "
                "abort_reason = ?, rating_applied = 0 WHERE id = ?",
                (clean_reason, int(game_id)),
            )
            self._audit_tx(
                tx,
                staff,
                action="game.reverse_result",
                target_type="game",
                target_id=int(game_id),
                reason=clean_reason,
                details={"restored_ratings": restored, "previous_result": str(game["result"])},
            )
        return {"game_id": int(game_id), "reversed": True, "restored_ratings": restored}

    def clear_fair_play_flag(
        self,
        actor: dict[str, Any] | None,
        game_id: int,
        *,
        reason: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_reason = _require_reason(reason)
        with self.db.transaction() as tx:
            updated = tx.rowcount(
                "UPDATE games SET fair_play_flag = 0 WHERE id = ?",
                (int(game_id),),
            )
            if updated == 0:
                raise AdminError("Game not found.")
            self._audit_tx(
                tx,
                staff,
                action="game.clear_fair_play_flag",
                target_type="game",
                target_id=int(game_id),
                reason=clean_reason,
            )
        return {"game_id": int(game_id), "cleared": True}

    def list_afk(self, actor: dict[str, Any] | None, *, user_id: int | None = None) -> list[dict[str, Any]]:
        self._require_staff(actor)
        return self.afk.list_records(user_id=user_id)

    def clear_afk(
        self,
        actor: dict[str, Any] | None,
        target_user_id: int,
        *,
        reason: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_reason = _require_reason(reason)
        with self.db.transaction() as tx:
            cleared = self.afk.clear_records(int(target_user_id), cleared_by=staff["id"], tx=tx)
            self._audit_tx(
                tx,
                staff,
                action="afk.clear",
                target_type="user",
                target_id=int(target_user_id),
                reason=clean_reason,
                details={"cleared_count": cleared},
            )
        return {"user_id": int(target_user_id), "cleared_count": cleared}

    def create_report(
        self,
        reporter_id: int | None,
        target_user_id: int,
        *,
        game_id: int | None = None,
        category: str = "fair_play",
        details: str = "",
    ) -> dict[str, Any]:
        cat = (category or "fair_play").strip().lower()
        if cat not in {"fair_play", "abuse", "afk", "stall", "other"}:
            cat = "other"
        target = self.db.fetch_one("SELECT id FROM users WHERE id = ?", (int(target_user_id),))
        if target is None:
            raise AdminError("Reported user does not exist.")
        rep_id = self.db.execute(
            "INSERT INTO reports (reporter_id, target_user_id, game_id, category, details, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'open', ?)",
            (reporter_id, int(target_user_id), game_id, cat, (details or "").strip()[:1000], _now_iso()),
        )
        return {"id": rep_id, "status": "open"}

    def list_reports(self, actor: dict[str, Any] | None, *, status: str = "open", limit: int = 100) -> list[dict[str, Any]]:
        self._require_staff(actor)
        params: list[Any] = []
        where = ""
        if status and status != "all":
            where = "WHERE r.status = ?"
            params.append(status)
        rows = self.db.fetch_all(
            f"SELECT r.*, t.username AS target_username, rep.username AS reporter_username "
            f"FROM reports r "
            f"JOIN users t ON t.id = r.target_user_id "
            f"LEFT JOIN users rep ON rep.id = r.reporter_id "
            f"{where} ORDER BY r.id DESC LIMIT ?",
            tuple([*params, max(1, min(300, int(limit)))]),
        )
        return [dict(r) for r in rows]

    def resolve_report(
        self,
        actor: dict[str, Any] | None,
        report_id: int,
        *,
        status: str,
        resolution_note: str,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        st = (status or "resolved").strip().lower()
        if st not in {"resolved", "dismissed"}:
            raise AdminError("Report status must be 'resolved' or 'dismissed'.")
        note = _require_reason(resolution_note)
        now_iso = _now_iso()
        with self.db.transaction() as tx:
            updated = tx.rowcount(
                "UPDATE reports SET status = ?, resolution_note = ?, resolved_by = ?, resolved_at = ? WHERE id = ?",
                (st, note, staff["id"], now_iso, int(report_id)),
            )
            if updated == 0:
                raise AdminError("Report not found.")
            self._audit_tx(
                tx,
                staff,
                action=f"report.{st}",
                target_type="report",
                target_id=int(report_id),
                reason=note,
            )
        return {"id": int(report_id), "status": st}

    # --- Announcements, feature flags, stats and audit viewer ---

    def list_announcements(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        now_iso = _now_iso()
        if active_only:
            rows = self.db.fetch_all(
                "SELECT * FROM announcements WHERE active = 1 AND (expires_at IS NULL OR expires_at > ?) "
                "ORDER BY id DESC LIMIT 20",
                (now_iso,),
            )
        else:
            rows = self.db.fetch_all("SELECT * FROM announcements ORDER BY id DESC LIMIT 50")
        return [dict(r) for r in rows]

    def create_announcement(
        self,
        actor: dict[str, Any] | None,
        *,
        title: str,
        body: str,
        level: str = "info",
        expires_at: str | None = None,
    ) -> dict[str, Any]:
        staff = self._require_staff(actor)
        clean_title = (title or "").strip()[:120]
        clean_body = (body or "").strip()[:1000]
        if not clean_title or not clean_body:
            raise AdminError("Announcement title and body are required.")
        lvl = (level or "info").strip().lower()
        if lvl not in {"info", "warning", "critical"}:
            lvl = "info"
        now_iso = _now_iso()
        with self.db.transaction() as tx:
            ann_id = tx.execute(
                "INSERT INTO announcements (title, body, level, active, expires_at, created_by, created_at) "
                "VALUES (?, ?, ?, 1, ?, ?, ?)",
                (clean_title, clean_body, lvl, expires_at or None, staff["id"], now_iso),
            )
            self._audit_tx(
                tx,
                staff,
                action="announcement.create",
                target_type="announcement",
                target_id=ann_id,
                reason=clean_title,
                details={"level": lvl},
            )
        return {"id": ann_id, "title": clean_title, "body": clean_body, "level": lvl, "active": True}

    def deactivate_announcement(self, actor: dict[str, Any] | None, announcement_id: int) -> dict[str, Any]:
        staff = self._require_staff(actor)
        with self.db.transaction() as tx:
            tx.execute("UPDATE announcements SET active = 0 WHERE id = ?", (int(announcement_id),))
            self._audit_tx(
                tx,
                staff,
                action="announcement.deactivate",
                target_type="announcement",
                target_id=int(announcement_id),
                reason="Deactivated announcement",
            )
        return {"id": int(announcement_id), "active": False}

    def get_feature_flags(self) -> dict[str, bool]:
        flags = dict(FEATURE_FLAG_DEFAULTS)
        if hasattr(self.db, "table_exists") and not self.db.table_exists("feature_flags"):
            return flags
        for row in self.db.fetch_all("SELECT name, enabled FROM feature_flags"):
            flags[str(row["name"])] = bool(int(row["enabled"] or 0))
        return flags

    def is_flag_enabled(self, name: str) -> bool:
        return bool(self.get_feature_flags().get(name, FEATURE_FLAG_DEFAULTS.get(name, True)))

    def set_feature_flag(
        self,
        actor: dict[str, Any] | None,
        *,
        name: str,
        enabled: bool,
        reason: str = "",
    ) -> dict[str, bool]:
        staff = self._require_staff(actor, admin_only=True)
        flag_name = (name or "").strip()
        if flag_name not in FEATURE_FLAG_DEFAULTS:
            raise AdminError(f"Unknown feature flag: {flag_name}")
        clean_reason = (reason or f"Set {flag_name}={enabled}").strip()[:300]
        now_iso = _now_iso()
        with self.db.transaction() as tx:
            tx.execute(
                "INSERT OR REPLACE INTO feature_flags (name, enabled, updated_by, updated_at) VALUES (?, ?, ?, ?)",
                (flag_name, 1 if enabled else 0, staff["id"], now_iso),
            )
            self._audit_tx(
                tx,
                staff,
                action="feature_flag.update",
                target_type="feature_flag",
                target_id=flag_name,
                reason=clean_reason,
                details={"enabled": bool(enabled)},
            )
        return self.get_feature_flags()

    def queue_snapshot(self, actor: dict[str, Any] | None) -> list[dict[str, Any]]:
        self._require_staff(actor)
        return self.matchmaking.queue_snapshot()

    def system_stats(self, actor: dict[str, Any] | None) -> dict[str, Any]:
        self._require_staff(actor)
        users_row = self.db.fetch_one("SELECT COUNT(*) AS total, SUM(CASE WHEN is_guest = 1 THEN 1 ELSE 0 END) AS guests FROM users")
        games_row = self.db.fetch_one("SELECT COUNT(*) AS total FROM games")
        active_row = self.db.fetch_one(f"SELECT COUNT(*) AS cnt FROM games WHERE {ACTIVE_ONLINE_WHERE}")
        flagged_row = self.db.fetch_one("SELECT COUNT(*) AS cnt FROM games WHERE fair_play_flag = 1")
        reports_row = self.db.fetch_one("SELECT COUNT(*) AS cnt FROM reports WHERE status = 'open'")
        bans_row = self.db.fetch_one("SELECT COUNT(*) AS cnt FROM bans WHERE revoked_at IS NULL")
        queue = self.matchmaking.queue_snapshot()
        seasons = self.ratings.list_seasons()
        active_season = next((s for s in seasons if s["active"]), None)
        return {
            "users_total": int(users_row["total"] or 0) if users_row else 0,
            "guests_total": int(users_row["guests"] or 0) if users_row else 0,
            "games_total": int(games_row["total"] or 0) if games_row else 0,
            "active_online_games": int(active_row["cnt"] or 0) if active_row else 0,
            "queue_size": len(queue),
            "flagged_games": int(flagged_row["cnt"] or 0) if flagged_row else 0,
            "open_reports": int(reports_row["cnt"] or 0) if reports_row else 0,
            "active_bans": int(bans_row["cnt"] or 0) if bans_row else 0,
            "active_season": active_season,
            "schema_version": current_version(self.db),
            "dialect": getattr(self.db, "dialect", "sqlite"),
            "feature_flags": self.get_feature_flags(),
        }

    def list_audit_log(
        self,
        actor: dict[str, Any] | None,
        *,
        action: str = "",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        self._require_staff(actor)
        safe_limit = max(1, min(500, int(limit)))
        if action:
            rows = self.db.fetch_all(
                "SELECT * FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT ?",
                (action.strip(), safe_limit),
            )
        else:
            rows = self.db.fetch_all("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (safe_limit,))
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                details = json.loads(str(row["details_json"] or "{}"))
            except ValueError:
                details = {}
            out.append(
                {
                    "id": int(row["id"]),
                    "actor_id": row["actor_id"],
                    "actor_username": str(row["actor_username"]),
                    "actor_role": str(row["actor_role"]),
                    "action": str(row["action"]),
                    "target_type": str(row["target_type"]),
                    "target_id": str(row["target_id"]),
                    "reason": str(row["reason"]),
                    "details": details,
                    "created_at": str(row["created_at"]),
                }
            )
        return out


__all__ = ["AdminError", "AdminForbiddenError", "AdminReauthError", "AdminService", "STAFF_ROLES", "VALID_ROLES"]
