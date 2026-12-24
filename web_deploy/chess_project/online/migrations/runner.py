"""Apply versioned migrations, upgrade legacy local SQLite DBs, and seed defaults."""

from __future__ import annotations

from datetime import datetime, timezone

from ..config import FEATURE_FLAG_DEFAULTS
from ..storage import Storage
from . import MIGRATIONS, migration_for

_LEGACY_COLUMNS: dict[str, dict[str, str]] = {
    "users": {
        "role": "TEXT NOT NULL DEFAULT 'user'",
        "is_guest": "INTEGER NOT NULL DEFAULT 0",
        "email_verified": "INTEGER NOT NULL DEFAULT 0",
        "suspended_until": "TEXT",
        "banned_until": "TEXT",
        "muted_until": "TEXT",
        "totp_secret": "TEXT",
        "updated_at": "TEXT",
    },
    "games": {
        "fen": "TEXT NOT NULL DEFAULT 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'",
        "move_number": "INTEGER NOT NULL DEFAULT 0",
        "last_move_at": "DOUBLE PRECISION",
        "status": "TEXT NOT NULL DEFAULT 'active'",
        "season_id": "INTEGER",
        "started_at": "DOUBLE PRECISION",
        "first_move_deadline": "DOUBLE PRECISION",
        "white_last_seen": "DOUBLE PRECISION",
        "black_last_seen": "DOUBLE PRECISION",
        "white_disconnected_at": "DOUBLE PRECISION",
        "black_disconnected_at": "DOUBLE PRECISION",
        "draw_offer_by": "TEXT",
        "rating_applied": "INTEGER NOT NULL DEFAULT 0",
        "finalized": "INTEGER NOT NULL DEFAULT 0",
        "abort_reason": "TEXT NOT NULL DEFAULT ''",
        "fair_play_flag": "INTEGER NOT NULL DEFAULT 0",
        "fair_play_reason": "TEXT NOT NULL DEFAULT ''",
        "is_bot": "INTEGER NOT NULL DEFAULT 0",
        "room_code": "TEXT",
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _table_columns(storage: Storage, table: str) -> set[str]:
    if storage.dialect == "postgres":
        rows = storage.fetch_all(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = ?",
            (table,),
        )
        return {str(row["column_name"]) for row in rows}
    return {str(row["name"]) for row in storage.fetch_all(f"PRAGMA table_info({table})")}


def _upgrade_legacy_sqlite(storage: Storage) -> None:
    """Idempotently upgrade an existing local SQLite database to the stateless schema."""
    if storage.dialect != "sqlite":
        return
    if storage.table_exists("sessions") and "token_hash" not in _table_columns(storage, "sessions"):
        from ..sessions import hash_token
        import secrets

        old_rows = storage.fetch_all("SELECT token, user_id, created_at, expires_at FROM sessions")
        storage.execute("DROP TABLE sessions")
        storage.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                csrf_token TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                remember INTEGER NOT NULL DEFAULT 0,
                user_agent TEXT NOT NULL DEFAULT '',
                revoked_at TEXT
            );
            """
        )
        for row in old_rows:
            raw_token = str(row["token"] or "")
            if not raw_token:
                continue
            storage.execute(
                "INSERT OR IGNORE INTO sessions "
                "(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at, remember) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    hash_token(raw_token),
                    int(row["user_id"]),
                    secrets.token_urlsafe(24),
                    str(row["created_at"]),
                    str(row["expires_at"]),
                    str(row["created_at"]),
                ),
            )

    for table, required in _LEGACY_COLUMNS.items():
        if not storage.table_exists(table):
            continue
        existing = _table_columns(storage, table)
        for name, ddl in required.items():
            if name not in existing:
                storage.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    _normalize_legacy_games(storage)


def _normalize_legacy_games(storage: Storage) -> None:
    """Ensure legacy or bot games are never mistaken for live online multiplayer games."""
    if storage.dialect != "sqlite" or not storage.table_exists("games"):
        return
    cols = _table_columns(storage, "games")
    if "is_bot" in cols:
        storage.execute(
            "UPDATE games SET is_bot = 1 "
            "WHERE is_bot = 0 AND (mode IN ('bot', 'practice') OR bot_level IS NOT NULL)"
        )
    if "status" in cols:
        storage.execute(
            "UPDATE games SET status = 'finished', finalized = 1 "
            "WHERE status = 'active' AND ("
            "  result != '*' OR "
            "  (final_fen IS NOT NULL AND final_fen != '') OR "
            "  started_at IS NULL OR "
            "  mode != 'online'"
            ")"
        )
    if "fen" in cols:
        storage.execute(
            "UPDATE games SET fen = final_fen "
            "WHERE final_fen IS NOT NULL AND final_fen != ''"
        )


def apply_migrations(storage: Storage) -> int:
    """Apply every pending migration and return the active schema version."""
    storage.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    applied = {int(row["version"]) for row in storage.fetch_all("SELECT version FROM schema_migrations")}
    if 1 not in applied:
        _upgrade_legacy_sqlite(storage)
    for migration in MIGRATIONS:
        if migration.version in applied:
            continue
        sql = migration_for(storage.dialect, migration)
        if sql.strip():
            storage.executescript(sql)
        if migration.version == 2:
            _normalize_legacy_games(storage)
        storage.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (migration.version, migration.name, _now_iso()),
        )
    _ensure_chat_table(storage)
    _seed_defaults(storage)
    return current_version(storage)


def _ensure_chat_table(storage: Storage) -> None:
    if storage.dialect == "postgres":
        storage.executescript(
            """
            CREATE TABLE IF NOT EXISTS game_chat_messages (
                id BIGSERIAL PRIMARY KEY,
                game_id BIGINT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
                user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                sender_name TEXT NOT NULL,
                sender_role TEXT NOT NULL DEFAULT 'player',
                body TEXT NOT NULL,
                created_at DOUBLE PRECISION NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_game_chat_game ON game_chat_messages(game_id, id);
            """
        )
    else:
        storage.executescript(
            """
            CREATE TABLE IF NOT EXISTS game_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                sender_name TEXT NOT NULL,
                sender_role TEXT NOT NULL DEFAULT 'player',
                body TEXT NOT NULL,
                created_at DOUBLE PRECISION NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_game_chat_game ON game_chat_messages(game_id, id);
            """
        )


def _seed_defaults(storage: Storage) -> None:
    for name, enabled in FEATURE_FLAG_DEFAULTS.items():
        storage.execute(
            "INSERT OR IGNORE INTO feature_flags (name, enabled) VALUES (?, ?)",
            (name, 1 if enabled else 0),
        )
    now = _now_iso()
    existing = storage.fetch_one("SELECT id FROM seasons WHERE active = 1")
    if existing is None:
        storage.execute(
            "INSERT INTO seasons (name, starts_at, ends_at, active, soft_reset_factor) "
            "VALUES (?, ?, ?, 1, 0.5)",
            ("Season 1", now, "2099-12-31T23:59:59+00:00"),
        )


def current_version(storage: Storage) -> int:
    if not storage.table_exists("schema_migrations"):
        return 0
    row = storage.fetch_one("SELECT MAX(version) AS version FROM schema_migrations")
    return int(row["version"] or 0) if row else 0


__all__ = ["apply_migrations", "current_version"]
