"""User accounts, secure password hashing, database-backed sessions and preferences."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from datetime import datetime, timezone
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from chess_project.engine.base import normalize_engine_name
from chess_project.online.sessions import LoginThrottle, SessionService, SessionTokens
from .database import Database

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(ValueError):
    """Domain error for invalid account operations."""


class AccountLockedError(AccountError):
    """Raised when login is temporarily throttled or account is banned/suspended."""


class TotpRequiredError(AccountError):
    """Raised when an account with 2FA enabled requires a TOTP code."""


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_future_iso(value: Any) -> bool:
    if not value:
        return False
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt > datetime.now(timezone.utc)


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def verify_totp(secret: str, code: str, *, now: float | None = None, window: int = 1) -> bool:
    cleaned = re.sub(r"\s+", "", code or "")
    if not cleaned.isdigit() or len(cleaned) != 6 or not secret:
        return False
    padded = secret.strip().upper() + "=" * ((8 - len(secret.strip()) % 8) % 8)
    try:
        key = base64.b32decode(padded, casefold=True)
    except Exception:
        return False
    counter = int((now if now is not None else time.time()) // 30)
    for offset in range(-window, window + 1):
        msg = struct.pack(">Q", max(0, counter + offset))
        digest = hmac.new(key, msg, hashlib.sha1).digest()
        pos = digest[-1] & 0x0F
        binary = struct.unpack(">I", digest[pos : pos + 4])[0] & 0x7FFFFFFF
        expected = f"{binary % 1_000_000:06d}"
        if hmac.compare_digest(expected, cleaned):
            return True
    return False


class AccountService:
    def __init__(self, db: Database | Any) -> None:
        self.db = db
        self.hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
        self.sessions = SessionService(db)
        self.throttle = LoginThrottle(db)

    @staticmethod
    def _validate_username(username: str) -> str:
        username = username.strip()
        if not USERNAME_RE.fullmatch(username):
            raise AccountError("Tên đăng nhập phải dài 3-24 ký tự, chỉ gồm chữ, số và dấu gạch dưới.")
        return username

    @staticmethod
    def _validate_password(password: str) -> None:
        if len(password) < 8:
            raise AccountError("Mật khẩu phải có ít nhất 8 ký tự.")
        if len(password) > 128:
            raise AccountError("Mật khẩu quá dài.")
        if password.lower() in {"password", "12345678", "qwertyui"}:
            raise AccountError("Mật khẩu quá yếu, hãy chọn mật khẩu khác.")

    def _check_unique_identity(
        self,
        *,
        username: str | None = None,
        email: str | None = None,
        display_name: str | None = None,
        exclude_user_id: int | None = None,
    ) -> None:
        if username:
            if exclude_user_id is not None:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE (LOWER(username) = LOWER(?) OR LOWER(display_name) = LOWER(?)) AND id != ?",
                    (username, username, int(exclude_user_id)),
                )
            else:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE LOWER(username) = LOWER(?) OR LOWER(display_name) = LOWER(?)",
                    (username, username),
                )
            if row is not None:
                raise AccountError("Tên đăng nhập đã được sử dụng.")
        if email:
            if exclude_user_id is not None:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE LOWER(email) = LOWER(?) AND id != ?",
                    (email, int(exclude_user_id)),
                )
            else:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE LOWER(email) = LOWER(?)",
                    (email,),
                )
            if row is not None:
                raise AccountError("Email đã được sử dụng.")
        if display_name:
            if exclude_user_id is not None:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE (LOWER(display_name) = LOWER(?) OR LOWER(username) = LOWER(?)) AND id != ?",
                    (display_name, display_name, int(exclude_user_id)),
                )
            else:
                row = self.db.fetch_one(
                    "SELECT id FROM users WHERE LOWER(display_name) = LOWER(?) OR LOWER(username) = LOWER(?)",
                    (display_name, display_name),
                )
            if row is not None:
                raise AccountError("Tên hiển thị đã được sử dụng.")

    def register(self, username: str, email: str, password: str, display_name: str | None = None) -> dict[str, Any]:
        username = self._validate_username(username)
        email = email.strip().lower()
        if not EMAIL_RE.fullmatch(email):
            raise AccountError("Địa chỉ email không hợp lệ.")
        self._validate_password(password)
        display_name = (display_name or username).strip()[:40] or username
        self._check_unique_identity(username=username, email=email, display_name=display_name)
        password_hash = self.hasher.hash(password)
        user_id = self.db.execute(
            "INSERT INTO users (username, email, password_hash, display_name) VALUES (?, ?, ?, ?)",
            (username, email, password_hash, display_name),
        )
        return self.get_user(user_id)  # type: ignore[return-value]

    def authenticate(self, identifier: str, password: str) -> dict[str, Any] | None:
        row = self.db.fetch_one(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (identifier.strip(), identifier.strip().lower()),
        )
        if row is None:
            # Perform a dummy hash to keep timing more uniform.
            self.hasher.hash("dummy-password-for-timing")
            return None
        try:
            self.hasher.verify(row["password_hash"], password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return None
        if self.hasher.check_needs_rehash(row["password_hash"]):
            new_hash = self.hasher.hash(password)
            self.db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, row["id"]))
        return self._public_user(row)

    def create_session(self, user_id: int, *, remember: bool = False, user_agent: str = "") -> str:
        return self.sessions.create_session(user_id, remember=remember, user_agent=user_agent).token

    def create_session_full(
        self,
        user_id: int,
        *,
        remember: bool = False,
        user_agent: str = "",
    ) -> SessionTokens:
        return self.sessions.create_session(user_id, remember=remember, user_agent=user_agent)

    def resolve_session(
        self,
        token: str,
        *,
        rotate: bool = False,
        user_agent: str = "",
    ) -> tuple[dict[str, Any], SessionTokens] | None:
        resolved = self.sessions.resolve(token, rotate_if_needed=rotate, user_agent=user_agent)
        if resolved is None:
            return None
        user_id, session_tokens = resolved
        row = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))
        if row is None:
            self.sessions.revoke(session_tokens.token)
            return None
        if _is_future_iso(_row_get(row, "banned_until")) or _is_future_iso(_row_get(row, "suspended_until")):
            return None
        return self._public_user(row), session_tokens

    def user_from_token(self, token: str) -> dict[str, Any] | None:
        resolved = self.resolve_session(token, rotate=False)
        return None if resolved is None else resolved[0]

    def logout(self, token: str) -> None:
        self.sessions.revoke(token)

    def login(
        self,
        identifier: str,
        password: str,
        *,
        client_key: str = "",
        remember: bool = False,
        user_agent: str = "",
        totp_code: str = "",
    ) -> tuple[dict[str, Any], SessionTokens]:
        throttle_key = f"{client_key}:{identifier.strip().lower()}" if client_key else identifier.strip().lower()
        allowed, retry_after = self.throttle.check(throttle_key)
        if not allowed:
            raise AccountLockedError(f"Too many failed login attempts. Try again in {retry_after} seconds.")
        row = self.db.fetch_one(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (identifier.strip(), identifier.strip().lower()),
        )
        valid = False
        if row is None:
            self.hasher.hash("dummy-password-for-timing")
        else:
            try:
                self.hasher.verify(row["password_hash"], password)
                valid = True
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                valid = False
        if not valid or row is None:
            self.throttle.record(throttle_key, succeeded=False)
            raise AccountError("Tên đăng nhập hoặc mật khẩu không đúng.")

        if _is_future_iso(_row_get(row, "banned_until")):
            raise AccountLockedError("This account is banned.")
        if _is_future_iso(_row_get(row, "suspended_until")):
            raise AccountLockedError(f"Account suspended until {_row_get(row, 'suspended_until')}.")

        secret = str(_row_get(row, "totp_secret") or "")
        if secret:
            if not totp_code:
                raise TotpRequiredError("Two-factor authentication code required.")
            if not verify_totp(secret, totp_code):
                self.throttle.record(throttle_key, succeeded=False)
                raise AccountError("Invalid two-factor authentication code.")

        if self.hasher.check_needs_rehash(row["password_hash"]):
            self.db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (self.hasher.hash(password), row["id"]),
            )
        self.throttle.record(throttle_key, succeeded=True)
        user = self._public_user(row)
        tokens = self.create_session_full(int(user["id"]), remember=remember, user_agent=user_agent)
        return user, tokens

    def create_guest(self, *, user_agent: str = "") -> tuple[dict[str, Any], SessionTokens]:
        for _ in range(10):
            suffix = secrets.token_hex(3)
            username = f"guest_{suffix}"
            email = f"{username}@guest.local"
            existing = self.db.fetch_one("SELECT id FROM users WHERE username = ?", (username,))
            if existing is not None:
                continue
            pwd_hash = self.hasher.hash(secrets.token_urlsafe(24))
            display = f"Guest {suffix.upper()}"
            user_id = self.db.execute(
                "INSERT INTO users (username, email, password_hash, display_name, is_guest) "
                "VALUES (?, ?, ?, ?, 1)",
                (username, email, pwd_hash, display),
            )
            user = self.get_user(user_id)
            if user is None:
                raise AccountError("Could not create guest session.")
            tokens = self.create_session_full(user_id, remember=True, user_agent=user_agent)
            return user, tokens
        raise AccountError("Could not allocate guest username.")

    def upgrade_guest(
        self,
        user_id: int,
        username: str,
        email: str,
        password: str,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
        if row is None or not bool(_row_get(row, "is_guest", 0)):
            raise AccountError("Account is not a guest account.")
        clean_username = self._validate_username(username)
        clean_email = email.strip().lower()
        if not EMAIL_RE.fullmatch(clean_email):
            raise AccountError("Địa chỉ email không hợp lệ.")
        self._validate_password(password)
        clean_display = (display_name or clean_username).strip()[:40] or clean_username
        self._check_unique_identity(
            username=clean_username,
            email=clean_email,
            display_name=clean_display,
            exclude_user_id=int(user_id),
        )
        self.db.execute(
            "UPDATE users SET username = ?, email = ?, password_hash = ?, display_name = ?, "
            "is_guest = 0, updated_at = ? WHERE id = ?",
            (clean_username, clean_email, self.hasher.hash(password), clean_display, _iso_now(), int(user_id)),
        )
        user = self.get_user(int(user_id))
        if user is None:
            raise AccountError("Không tìm thấy người dùng.")
        return user

    def request_password_reset(self, identifier: str) -> tuple[dict[str, Any], str] | None:
        cleaned = identifier.strip()
        if not cleaned:
            return None
        row = self.db.fetch_one(
            "SELECT * FROM users WHERE username = ? OR email = ?",
            (cleaned, cleaned.lower()),
        )
        if row is None or bool(_row_get(row, "is_guest", 0)):
            return None
        token = self.sessions.create_password_reset(int(row["id"]))
        return self._public_user(row), token

    def reset_password(self, raw_token: str, new_password: str) -> dict[str, Any]:
        self._validate_password(new_password)
        user_id = self.sessions.consume_password_reset(raw_token)
        if user_id is None:
            raise AccountError("Invalid or expired password reset token.")
        self.db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (self.hasher.hash(new_password), _iso_now(), user_id),
        )
        user = self.get_user(user_id)
        if user is None:
            raise AccountError("Không tìm thấy người dùng.")
        return user

    def verify_password(self, user_id: int, password: str) -> bool:
        row = self.db.fetch_one("SELECT password_hash FROM users WHERE id = ?", (int(user_id),))
        if row is None or not password:
            return False
        try:
            self.hasher.verify(row["password_hash"], password)
            return True
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))
        return None if row is None else self._public_user(row)

    def get_by_username(self, username: str) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT * FROM users WHERE username = ?", (username,))
        return None if row is None else self._public_user(row)

    def search_users(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        pattern = f"%{query.strip()}%"
        rows = self.db.fetch_all(
            "SELECT * FROM users WHERE username LIKE ? OR display_name LIKE ? ORDER BY username LIMIT ?",
            (pattern, pattern, limit),
        )
        return [self._public_user(row) for row in rows]

    def update_profile(self, user_id: int, **fields: Any) -> dict[str, Any]:
        allowed = {
            "display_name": lambda value: str(value).strip()[:40],
            "theme": lambda value: str(value) if str(value) in {"neon", "amber", "ice", "magenta"} else "neon",
            "analysis_engine": lambda value: (
                "auto"
                if str(value).strip().lower() == "auto"
                else normalize_engine_name(str(value))
            ),
            "kids_mode": lambda value: 1 if value else 0,
            "sound": lambda value: 1 if value else 0,
            "show_coordinates": lambda value: 1 if value else 0,
            "auto_promote": lambda value: 1 if value else 0,
        }
        updates: list[str] = []
        params: list[object] = []
        for key, value in fields.items():
            if key not in allowed or value is None:
                continue
            coerced = allowed[key](value)
            if key == "display_name":
                if not coerced:
                    raise AccountError("Tên hiển thị không được để trống.")
                self._check_unique_identity(display_name=str(coerced), exclude_user_id=int(user_id))
            updates.append(f"{key} = ?")
            params.append(coerced)
        if updates:
            params.append(user_id)
            self.db.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", tuple(params))
        user = self.get_user(user_id)
        if user is None:
            raise AccountError("Không tìm thấy người dùng.")
        return user

    def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
        *,
        keep_token: str | None = None,
    ) -> None:
        row = self.db.fetch_one("SELECT password_hash FROM users WHERE id = ?", (user_id,))
        if row is None:
            raise AccountError("Không tìm thấy người dùng.")
        try:
            self.hasher.verify(row["password_hash"], current_password)
        except (VerifyMismatchError, VerificationError, InvalidHashError) as exc:
            raise AccountError("Mật khẩu hiện tại không đúng.") from exc
        self._validate_password(new_password)
        self.db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (self.hasher.hash(new_password), _iso_now(), user_id),
        )
        self.sessions.revoke_all(user_id, except_token=keep_token)

    def update_elo(
        self,
        user_id: int,
        time_control: str,
        delta: int,
        opponent_engine: str | None = None,
    ) -> int:
        column = {
            "bullet": "bullets",
            "blitz": "blitz",
            "rapid": "rapid",
            "daily": "daily",
        }.get(time_control, "rapid")
        row = self.db.fetch_one(f"SELECT {column} AS rating FROM users WHERE id = ?", (user_id,))
        if row is None:
            raise AccountError("Không tìm thấy người dùng.")
        new_rating = max(100, min(3500, int(row["rating"]) + delta))
        self.db.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (new_rating, user_id))
        engine_key = "original" if opponent_engine in {None, "original", "builtin"} else "stockfish"
        elo_column = f"elo_{engine_key}"
        current = self.db.fetch_one(f"SELECT {elo_column} AS rating FROM users WHERE id = ?", (user_id,))
        engine_rating = max(100, min(3500, int(current["rating"]) + delta)) if current else 1200
        self.db.execute(f"UPDATE users SET {elo_column} = ? WHERE id = ?", (engine_rating, user_id))
        if delta > 0:
            outcome = "win"
        elif delta < 0:
            outcome = "loss"
        else:
            outcome = "draw"
        stats_row = self.db.fetch_one(f"SELECT stats_{engine_key} AS stats FROM users WHERE id = ?", (user_id,))
        import json as _json
        try:
            stats = _json.loads(stats_row["stats"]) if stats_row and stats_row["stats"] else {}
        except (TypeError, ValueError):
            stats = {}
        stats[outcome] = int(stats.get(outcome, 0)) + 1
        self.db.execute(
            f"UPDATE users SET stats_{engine_key} = ? WHERE id = ?",
            (_json.dumps(stats), user_id),
        )
        return new_rating

    @staticmethod
    def _public_user(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"],
            "display_name": row["display_name"],
            "role": str(_row_get(row, "role", "user") or "user"),
            "is_guest": bool(_row_get(row, "is_guest", 0)),
            "totp_enabled": bool(_row_get(row, "totp_secret")),
            "suspended_until": _row_get(row, "suspended_until"),
            "banned_until": _row_get(row, "banned_until"),
            "muted_until": _row_get(row, "muted_until"),
            "elo": row["elo"],
            "ratings": {
                "bullet": row["bullets"],
                "blitz": row["blitz"],
                "rapid": row["rapid"],
                "daily": row["daily"],
            },
            "engine_ratings": {
                "original": row["elo_original"],
                "stockfish": row["elo_stockfish"],
            },
            "engine_stats": {
                "original": _safe_json(row["stats_original"]),
                "stockfish": _safe_json(row["stats_stockfish"]),
            },
            "kids_mode": bool(row["kids_mode"]),
            "theme": row["theme"],
            "analysis_engine": row["analysis_engine"],
            "sound": bool(row["sound"]),
            "show_coordinates": bool(row["show_coordinates"]),
            "auto_promote": bool(row["auto_promote"]),
            "created_at": row["created_at"],
        }


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


__all__ = [
    "AccountError",
    "AccountLockedError",
    "AccountService",
    "TotpRequiredError",
    "generate_totp_secret",
    "verify_totp",
]


def _safe_json(value: Any) -> dict[str, int]:
    import json
    try:
        parsed = json.loads(value) if value else {}
        return {str(k): int(v) for k, v in parsed.items()}
    except (TypeError, ValueError):
        return {}
