"""PostgreSQL Storage implementation for stateless production (Vercel)."""

from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator, Mapping, Sequence

from .base import Storage, StorageError, Transaction

_AUTO_ID_TABLES: frozenset[str] = frozenset(
    {
        "users",
        "games",
        "moves",
        "rating_history",
        "afk_records",
        "seasons",
        "reports",
        "bans",
        "audit_log",
        "announcements",
        "game_chat_messages",
        "puzzle_attempts",
        "pgn_database",
        "collections",
        "clubs",
        "classes",
        "tournaments",
        "vote_chess_games",
        "game_review_moves",
    }
)

_REPLACE_KEYS: dict[str, str] = {
    "friendships": "(user_id, friend_id)",
    "game_history": "(user_id, game_id)",
    "lesson_progress": "(user_id, lesson_id)",
    "user_settings": "(user_id)",
    "matchmaking_queue": "(user_id)",
    "feature_flags": "(name)",
}

# Idle connections kept for reuse. Opening one costs several network round trips.
_MAX_IDLE = 5
_CHECK_AFTER_SECONDS = 30.0

_INSERT_RE = re.compile(r"^\s*INSERT\s+INTO\s+([a-zA-Z0-9_]+)", re.IGNORECASE)
_INSERT_IGNORE_RE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+([a-zA-Z0-9_]+)", re.IGNORECASE)
_INSERT_REPLACE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([a-zA-Z0-9_]+)\s*\(([^)]+)\)\s*VALUES\s*\((.+)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _replace_qmarks(sql: str) -> str:
    """Convert ? bind placeholders outside single-quoted literals to %s."""
    out: list[str] = []
    in_quote = False
    idx = 0
    length = len(sql)
    while idx < length:
        ch = sql[idx]
        if ch == "'":
            out.append(ch)
            if in_quote and idx + 1 < length and sql[idx + 1] == "'":
                out.append("'")
                idx += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        elif ch == "%" and not in_quote:
            out.append("%%")
        else:
            out.append(ch)
        idx += 1
    return "".join(out)


def translate_query(sql: str, *, want_returning_id: bool = False) -> tuple[str, bool]:
    """Translate portable SQLite-flavored SQL into PostgreSQL SQL."""
    stripped = sql.strip().rstrip(";")
    replace_match = _INSERT_REPLACE_RE.match(stripped)
    if replace_match:
        table = replace_match.group(1)
        cols = [col.strip() for col in replace_match.group(2).split(",")]
        vals = replace_match.group(3)
        conflict_target = _REPLACE_KEYS.get(table.lower(), f"({cols[0]})")
        updates = ", ".join(f"{col} = EXCLUDED.{col}" for col in cols)
        stripped = (
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({vals}) "
            f"ON CONFLICT {conflict_target} DO UPDATE SET {updates}"
        )
    elif _INSERT_IGNORE_RE.match(stripped):
        stripped = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", stripped, flags=re.IGNORECASE)
        if "ON CONFLICT" not in stripped.upper():
            stripped = f"{stripped} ON CONFLICT DO NOTHING"

    has_returning = False
    if want_returning_id and "RETURNING " not in stripped.upper():
        ins_match = _INSERT_RE.match(stripped)
        if ins_match and ins_match.group(1).lower() in _AUTO_ID_TABLES:
            stripped = f"{stripped} RETURNING id"
            has_returning = True
    return _replace_qmarks(stripped), has_returning


def _connect_postgres(dsn: str) -> tuple[Any, str]:
    try:
        import psycopg  # type: ignore[import-not-found]
        from psycopg.rows import dict_row  # type: ignore[import-not-found]

        return psycopg.connect(dsn, row_factory=dict_row), "psycopg3"
    except ImportError:
        pass
    try:
        import psycopg2  # type: ignore[import-not-found]
        import psycopg2.extras  # type: ignore[import-not-found]

        return psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor), "psycopg2"
    except ImportError as exc:
        raise StorageError(
            "PostgreSQL driver is not installed. Install 'psycopg[binary]' to use DATABASE_URL."
        ) from exc


class _PostgresTransaction(Transaction):
    dialect = "postgres"
    supports_skip_locked = True

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        pg_sql, has_returning = translate_query(sql, want_returning_id=True)
        try:
            with self._conn.cursor() as cur:
                cur.execute(pg_sql, tuple(params))
                if has_returning:
                    row = cur.fetchone()
                    if row:
                        return int(row["id"])
                return 0
        except Exception as exc:
            raise StorageError(str(exc)) from exc

    def rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        pg_sql, _ = translate_query(sql, want_returning_id=False)
        try:
            with self._conn.cursor() as cur:
                cur.execute(pg_sql, tuple(params))
                return int(cur.rowcount or 0)
        except Exception as exc:
            raise StorageError(str(exc)) from exc

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        pg_sql, _ = translate_query(sql, want_returning_id=False)
        try:
            with self._conn.cursor() as cur:
                cur.execute(pg_sql, tuple(params))
                row = cur.fetchone()
                return dict(row) if row is not None else None
        except Exception as exc:
            raise StorageError(str(exc)) from exc

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        pg_sql, _ = translate_query(sql, want_returning_id=False)
        try:
            with self._conn.cursor() as cur:
                cur.execute(pg_sql, tuple(params))
                return [dict(row) for row in cur.fetchall()]
        except Exception as exc:
            raise StorageError(str(exc)) from exc


class PostgresStorage(Storage):
    """Stateless PostgreSQL storage suitable for serverless deployments."""

    dialect = "postgres"
    supports_skip_locked = True

    def __init__(self, dsn: str) -> None:
        if not dsn or not dsn.strip():
            raise StorageError("DATABASE_URL is empty.")
        self.dsn = dsn.strip()
        self._idle: list[tuple[Any, float]] = []
        self._lock = threading.Lock()

    def _acquire(self) -> Any:
        while True:
            with self._lock:
                if not self._idle:
                    break
                conn, since = self._idle.pop()
            if conn.closed:
                continue
            if time.monotonic() - since < _CHECK_AFTER_SECONDS:
                return conn
            # The server may have dropped a connection that sat idle.
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                conn.rollback()
                return conn
            except Exception:
                conn.close()
        conn, driver = _connect_postgres(self.dsn)
        if driver == "psycopg3":
            conn.prepare_threshold = None  # Safe behind a transaction-mode pooler.
        return conn

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        """One transaction on a reused connection: commit on success, else roll back."""
        conn = self._acquire()
        ok = False
        try:
            yield conn
            conn.commit()
            ok = True
        finally:
            if not ok:
                try:
                    conn.rollback()
                except Exception:
                    conn.close()
            if not conn.closed:
                with self._lock:
                    keep = len(self._idle) < _MAX_IDLE
                    if keep:
                        self._idle.append((conn, time.monotonic()))
                if not keep:
                    conn.close()

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._connection() as conn:
            yield _PostgresTransaction(conn)

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as tx:
            return tx.execute(sql, params)

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        pg_sql, _ = translate_query(sql, want_returning_id=False)
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute(pg_sql, tuple(params))
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        pg_sql, _ = translate_query(sql, want_returning_id=False)
        with self._connection() as conn, conn.cursor() as cur:
            cur.execute(pg_sql, tuple(params))
            return [dict(row) for row in cur.fetchall()]

    def executescript(self, script: str) -> None:
        if not script or not script.strip():
            return
        statements = [stmt.strip() for stmt in script.split(";") if stmt.strip()]
        if not statements:
            return
        with self._connection() as conn, conn.cursor() as cur:
            for stmt in statements:
                cur.execute(stmt)

    def table_exists(self, table: str) -> bool:
        row = self.fetch_one(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ?",
            (table,),
        )
        return row is not None


__all__ = ["PostgresStorage", "translate_query"]
