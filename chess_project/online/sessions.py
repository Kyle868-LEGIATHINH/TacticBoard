"""Database-backed hashed sessions, CSRF tokens, password resets and login throttling."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

REMEMBER_DAYS = 30
BROWSER_SESSION_HOURS = 24
ROTATE_AFTER_SECONDS = 86400


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def hash_token(token: str) -> str:
    """Hash a raw session or reset token; never persist raw tokens."""
    secret = os.environ.get("SESSION_SECRET", "").strip()
    raw = token.encode("utf-8")
    if secret:
        return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hashlib.sha256(raw).hexdigest()


def describe_device(user_agent: str) -> str:
    """Convert a User-Agent header into a concise device label without storing PII."""
    ua = (user_agent or "").strip()
    if not ua:
        return "Browser / Local Client"
    lower = ua.lower()
    if "neonchessdesktop" in lower or "pyqt" in lower or "python-httpx" in lower:
        return "Neon Chess Desktop"
    os_label = "Device"
    if "iphone" in lower or "ipad" in lower:
        os_label = "iOS"
    elif "android" in lower:
        os_label = "Android"
    elif "mac os" in lower or "macintosh" in lower:
        os_label = "macOS"
    elif "windows" in lower:
        os_label = "Windows"
    elif "linux" in lower:
        os_label = "Linux"

    browser = "Browser"
    if "edg/" in lower:
        browser = "Edge"
    elif "firefox/" in lower:
        browser = "Firefox"
    elif "chrome/" in lower and "safari/" in lower:
        browser = "Chrome"
    elif "safari/" in lower:
        browser = "Safari"
    return f"{os_label} · {browser}"


@dataclass(frozen=True)
class SessionTokens:
    token: str
    csrf_token: str
    expires_at: str
    remember: bool
    rotated: bool = False


class SessionService:
    """Server-side sessions storing only token hashes in the database."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def create_session(
        self,
        user_id: int,
        *,
        remember: bool = False,
        user_agent: str = "",
    ) -> SessionTokens:
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(24)
        now = _now_utc()
        delta = timedelta(days=REMEMBER_DAYS) if remember else timedelta(hours=BROWSER_SESSION_HOURS)
        expires_at = (now + delta).isoformat()
        now_iso = now.isoformat()
        self.db.execute(
            "INSERT INTO sessions "
            "(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at, remember, user_agent) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hash_token(token),
                int(user_id),
                csrf_token,
                now_iso,
                expires_at,
                now_iso,
                1 if remember else 0,
                (user_agent or "")[:240],
            ),
        )
        return SessionTokens(
            token=token,
            csrf_token=csrf_token,
            expires_at=expires_at,
            remember=bool(remember),
            rotated=False,
        )

    def resolve(
        self,
        token: str,
        *,
        rotate_if_needed: bool = False,
        user_agent: str = "",
    ) -> tuple[int, SessionTokens] | None:
        if not token:
            return None
        digest = hash_token(token)
        row = self.db.fetch_one(
            "SELECT * FROM sessions WHERE token_hash = ? AND revoked_at IS NULL",
            (digest,),
        )
        if row is None:
            return None
        now = _now_utc()
        expires_dt = _parse_iso(row["expires_at"])
        if expires_dt is None or expires_dt <= now:
            self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (digest,))
            return None

        user_id = int(row["user_id"])
        remember = bool(int(row["remember"] or 0))
        csrf_token = str(row["csrf_token"])
        last_seen_dt = _parse_iso(row["last_seen_at"]) or now
        age_since_seen = (now - last_seen_dt).total_seconds()
        new_expires = (
            (now + timedelta(days=REMEMBER_DAYS)).isoformat()
            if remember
            else str(row["expires_at"])
        )

        if remember and rotate_if_needed and age_since_seen >= ROTATE_AFTER_SECONDS:
            new_raw = secrets.token_urlsafe(32)
            new_digest = hash_token(new_raw)
            now_iso = now.isoformat()
            ua = (user_agent or str(row["user_agent"] or ""))[:240]
            with self.db.transaction() as tx:
                tx.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE token_hash = ?",
                    (now_iso, digest),
                )
                tx.execute(
                    "INSERT INTO sessions "
                    "(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at, remember, user_agent) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                    (new_digest, user_id, csrf_token, str(row["created_at"]), new_expires, now_iso, ua),
                )
            return user_id, SessionTokens(
                token=new_raw,
                csrf_token=csrf_token,
                expires_at=new_expires,
                remember=True,
                rotated=True,
            )

        if age_since_seen >= 60 or (remember and new_expires != str(row["expires_at"])):
            self.db.execute(
                "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE token_hash = ?",
                (now.isoformat(), new_expires, digest),
            )
        return user_id, SessionTokens(
            token=token,
            csrf_token=csrf_token,
            expires_at=new_expires,
            remember=remember,
            rotated=False,
        )

    def verify_csrf(self, token: str, provided_csrf: str) -> bool:
        if not token or not provided_csrf:
            return False
        resolved = self.resolve(token, rotate_if_needed=False)
        if resolved is None:
            return False
        _uid, tokens = resolved
        return hmac.compare_digest(tokens.csrf_token, provided_csrf.strip())

    def revoke(self, token: str) -> None:
        if not token:
            return
        self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))

    def revoke_all(self, user_id: int, *, except_token: str | None = None) -> int:
        keep_hash = hash_token(except_token) if except_token else ""
        with self.db.transaction() as tx:
            if keep_hash:
                return tx.rowcount(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                    (int(user_id), keep_hash),
                )
            return tx.rowcount("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))

    def list_sessions(self, user_id: int, *, current_token: str | None = None) -> list[dict[str, Any]]:
        current_hash = hash_token(current_token) if current_token else ""
        now_iso = _now_utc().isoformat()
        rows = self.db.fetch_all(
            "SELECT token_hash, created_at, expires_at, last_seen_at, remember, user_agent "
            "FROM sessions WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ? "
            "ORDER BY last_seen_at DESC",
            (int(user_id), now_iso),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            digest = str(row["token_hash"])
            items.append(
                {
                    "id": digest[:16],
                    "device": describe_device(str(row["user_agent"] or "")),
                    "created_at": str(row["created_at"]),
                    "last_seen_at": str(row["last_seen_at"]),
                    "expires_at": str(row["expires_at"]),
                    "remember": bool(int(row["remember"] or 0)),
                    "current": bool(current_hash and hmac.compare_digest(digest, current_hash)),
                }
            )
        return items

    def revoke_session(self, user_id: int, session_id_prefix: str) -> bool:
        prefix = (session_id_prefix or "").strip().lower()
        if len(prefix) < 8 or not all(ch in "0123456789abcdef" for ch in prefix):
            return False
        rows = self.db.fetch_all(
            "SELECT token_hash FROM sessions WHERE user_id = ? AND token_hash LIKE ?",
            (int(user_id), f"{prefix}%"),
        )
        if not rows:
            return False
        with self.db.transaction() as tx:
            for row in rows:
                tx.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash = ?",
                    (int(user_id), str(row["token_hash"])),
                )
        return True

    def create_password_reset(self, user_id: int, *, ttl_minutes: int = 60) -> str:
        raw = secrets.token_urlsafe(32)
        now = _now_utc()
        expires = (now + timedelta(minutes=max(5, ttl_minutes))).isoformat()
        self.db.execute(
            "INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (hash_token(raw), int(user_id), now.isoformat(), expires),
        )
        return raw

    def consume_password_reset(self, raw_token: str) -> int | None:
        if not raw_token:
            return None
        digest = hash_token(raw_token.strip())
        now = _now_utc()
        now_iso = now.isoformat()
        with self.db.transaction() as tx:
            row = tx.fetch_one(
                "SELECT user_id, expires_at, used_at FROM password_resets WHERE token_hash = ?",
                (digest,),
            )
            if row is None or row["used_at"] is not None:
                return None
            expires_dt = _parse_iso(row["expires_at"])
            if expires_dt is None or expires_dt <= now:
                return None
            updated = tx.rowcount(
                "UPDATE password_resets SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                (now_iso, digest),
            )
            if updated != 1:
                return None
            user_id = int(row["user_id"])
            tx.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            return user_id


class LoginThrottle:
    """Persistent brute-force login throttle (default 10 failed attempts per 15 minutes)."""

    def __init__(self, db: Any, *, max_failures: int = 10, window_seconds: int = 900) -> None:
        self.db = db
        self.max_failures = max_failures
        self.window_seconds = window_seconds

    def check(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        moment = now if now is not None else time.time()
        cutoff = moment - self.window_seconds
        rows = self.db.fetch_all(
            "SELECT attempted_at FROM login_attempts "
            "WHERE key = ? AND succeeded = 0 AND attempted_at >= ? ORDER BY attempted_at ASC",
            (key, cutoff),
        )
        if len(rows) < self.max_failures:
            return True, 0
        oldest = float(rows[0]["attempted_at"])
        retry_after = max(1, int(round((oldest + self.window_seconds) - moment)))
        return False, retry_after

    def record(self, key: str, *, succeeded: bool, now: float | None = None) -> None:
        moment = now if now is not None else time.time()
        cutoff = moment - (self.window_seconds * 2)
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
            if succeeded:
                tx.execute("DELETE FROM login_attempts WHERE key = ? AND succeeded = 0", (key,))
            else:
                tx.execute(
                    "INSERT INTO login_attempts (key, attempted_at, succeeded) VALUES (?, ?, 0)",
                    (key, moment),
                )


__all__ = [
    "BROWSER_SESSION_HOURS",
    "LoginThrottle",
    "REMEMBER_DAYS",
    "SessionService",
    "SessionTokens",
    "describe_device",
    "hash_token",
]
