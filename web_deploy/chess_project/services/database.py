"""SQLite connection management and schema creation."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from chess_project.online.migrations.schema_v1 import SCHEMA_V1
from chess_project.online.storage.sqlite import _SQLiteTransaction

SCHEMA = SCHEMA_V1

_LEGACY_SCHEMA_HEAD = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL,
    elo INTEGER NOT NULL DEFAULT 100,
    bullets INTEGER NOT NULL DEFAULT 100,
    blitz INTEGER NOT NULL DEFAULT 100,
    rapid INTEGER NOT NULL DEFAULT 100,
    daily INTEGER NOT NULL DEFAULT 100,
    elo_original INTEGER NOT NULL DEFAULT 100,
    elo_stockfish INTEGER NOT NULL DEFAULT 100,
    stats_original TEXT NOT NULL DEFAULT '{}',
    stats_stockfish TEXT NOT NULL DEFAULT '{}',
    kids_mode INTEGER NOT NULL DEFAULT 0,
    theme TEXT NOT NULL DEFAULT 'neon',
    analysis_engine TEXT NOT NULL DEFAULT 'stockfish',
    sound INTEGER NOT NULL DEFAULT 1,
    show_coordinates INTEGER NOT NULL DEFAULT 1,
    auto_promote INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    white_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    black_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    white_name TEXT NOT NULL,
    black_name TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'bot',
    variant TEXT NOT NULL DEFAULT 'standard',
    time_control TEXT NOT NULL DEFAULT 'rapid',
    initial_seconds INTEGER NOT NULL DEFAULT 300,
    increment_seconds INTEGER NOT NULL DEFAULT 3,
    start_fen TEXT NOT NULL DEFAULT 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
    moves_uci TEXT NOT NULL DEFAULT '[]',
    final_fen TEXT NOT NULL DEFAULT '',
    pgn TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '*',
    result_reason TEXT NOT NULL DEFAULT '',
    engine_used TEXT NOT NULL DEFAULT 'original',
    engine_switches INTEGER NOT NULL DEFAULT 0,
    white_elo INTEGER NOT NULL DEFAULT 1200,
    black_elo INTEGER NOT NULL DEFAULT 1200,
    bot_level INTEGER,
    white_time_ms INTEGER NOT NULL DEFAULT 300000,
    black_time_ms INTEGER NOT NULL DEFAULT 300000,
    rated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS puzzles (
    id TEXT PRIMARY KEY,
    fen TEXT NOT NULL,
    solution_uci TEXT NOT NULL,
    side_to_move TEXT NOT NULL,
    difficulty INTEGER NOT NULL,
    theme TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    rating INTEGER NOT NULL DEFAULT 800,
    verified INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS puzzle_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    puzzle_id TEXT NOT NULL REFERENCES puzzles(id) ON DELETE CASCADE,
    solved INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    time_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS lesson_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    lesson_id TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, lesson_id)
);

CREATE TABLE IF NOT EXISTS game_history (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    color TEXT NOT NULL,
    result TEXT NOT NULL,
    opponent TEXT NOT NULL,
    opponent_elo INTEGER NOT NULL DEFAULT 1200,
    accuracy REAL NOT NULL DEFAULT 0,
    played_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE IF NOT EXISTS pgn_database (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT NOT NULL,
    site TEXT NOT NULL,
    date TEXT NOT NULL,
    white TEXT NOT NULL,
    black TEXT NOT NULL,
    result TEXT NOT NULL,
    eco TEXT NOT NULL DEFAULT '',
    opening TEXT NOT NULL DEFAULT '',
    moves_san TEXT NOT NULL,
    moves_uci TEXT NOT NULL,
    start_fen TEXT NOT NULL,
    pgn TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    game_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS friendships (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    friend_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, friend_id)
);

CREATE TABLE IF NOT EXISTS clubs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT NOT NULL,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS club_members (
    club_id INTEGER NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'member',
    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (club_id, user_id)
);

CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    join_code TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS class_members (
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (class_id, user_id)
);

CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'bot',
    status TEXT NOT NULL DEFAULT 'upcoming',
    starts_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tournament_entries (
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    bot_name TEXT,
    score REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (tournament_id, user_id, bot_name)
);

CREATE TABLE IF NOT EXISTS vote_chess_games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    fen TEXT NOT NULL,
    moves_uci TEXT NOT NULL DEFAULT '[]',
    side_to_move TEXT NOT NULL DEFAULT 'w',
    status TEXT NOT NULL DEFAULT 'open',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS vote_chess_votes (
    game_id INTEGER NOT NULL REFERENCES vote_chess_games(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    move_uci TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (game_id, user_id)
);

CREATE TABLE IF NOT EXISTS achievements (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    unlocked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS rate_limits (
    key TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, window_start)
);

CREATE INDEX IF NOT EXISTS idx_games_created ON games(created_at);
CREATE INDEX IF NOT EXISTS idx_pgn_players ON pgn_database(white, black);
CREATE INDEX IF NOT EXISTS idx_history_user ON game_history(user_id, played_at);

CREATE TABLE IF NOT EXISTS game_review_moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    ply INTEGER NOT NULL,
    classification TEXT NOT NULL,
    loss_cp INTEGER NOT NULL DEFAULT 0,
    engine TEXT NOT NULL DEFAULT 'original'
);
"""


class Database:
    """Small SQLite wrapper with thread-safe per-call connections and Storage compatibility."""

    dialect = "sqlite"
    supports_skip_locked = False

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._memory_connection: sqlite3.Connection | None = None
        if self.path == ":memory:":
            self._memory_connection = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_connection.row_factory = sqlite3.Row
            self._memory_connection.execute("PRAGMA foreign_keys = ON")
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        from chess_project.online.migrations.runner import apply_migrations

        apply_migrations(self)  # type: ignore[arg-type]

    def _new_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._memory_connection is not None:
                try:
                    yield self._memory_connection
                    self._memory_connection.commit()
                except Exception:
                    self._memory_connection.rollback()
                    raise
                return
            connection = self._new_connection()
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    @contextmanager
    def transaction(self) -> Iterator[_SQLiteTransaction]:
        """Open an atomic write transaction compatible with online Storage."""
        with self._lock:
            if self._memory_connection is not None:
                conn = self._memory_connection
                in_tx = conn.in_transaction
                try:
                    if not in_tx:
                        conn.execute("BEGIN IMMEDIATE")
                    yield _SQLiteTransaction(conn)
                    if not in_tx:
                        conn.commit()
                except Exception:
                    if not in_tx:
                        conn.rollback()
                    raise
                return
            conn = sqlite3.connect(self.path, timeout=15.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield _SQLiteTransaction(conn)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def executescript(self, script: str) -> None:
        if not script or not script.strip():
            return
        with self.connection() as connection:
            connection.executescript(script)

    def table_exists(self, table: str) -> bool:
        row = self.fetch_one(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
        return row is not None

    def execute(self, sql: str, params: tuple[object, ...] = ()) -> int:
        with self.connection() as connection:
            cursor = connection.execute(sql, params)
            return cursor.lastrowid or 0

    def fetch_one(self, sql: str, params: tuple[object, ...] = ()) -> sqlite3.Row | None:
        with self.connection() as connection:
            return connection.execute(sql, params).fetchone()

    def fetch_all(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        with self.connection() as connection:
            return list(connection.execute(sql, params).fetchall())

    def close(self) -> None:
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None


__all__ = ["Database", "SCHEMA"]
