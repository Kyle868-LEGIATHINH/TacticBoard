"""Thread-safe SQLite Storage implementation."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from .base import Storage, StorageError, Transaction


class _SQLiteTransaction(Transaction):
    dialect = "sqlite"
    supports_skip_locked = False

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        try:
            cur = self._conn.execute(sql, tuple(params))
            return int(cur.lastrowid or 0)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        try:
            cur = self._conn.execute(sql, tuple(params))
            return int(cur.rowcount or 0)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        try:
            return self._conn.execute(sql, tuple(params)).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        try:
            return list(self._conn.execute(sql, tuple(params)).fetchall())
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc


class SQLiteStorage(Storage):
    """SQLite backend for local development and tests."""

    dialect = "sqlite"
    supports_skip_locked = False

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        if self.path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
            self._memory_conn.row_factory = sqlite3.Row
            self._memory_conn.execute("PRAGMA foreign_keys = ON")
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._memory_conn is not None:
                yield self._memory_conn
                return
            conn = self._open()
            try:
                conn.execute("BEGIN")
                yield conn
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            conn = self._memory_conn if self._memory_conn is not None else self._open()
            in_tx = conn.in_transaction
            try:
                if not in_tx:
                    conn.execute("BEGIN IMMEDIATE")
                yield _SQLiteTransaction(conn)
                if not in_tx:
                    conn.execute("COMMIT")
            except Exception:
                if not in_tx and conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            finally:
                if self._memory_conn is None:
                    conn.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as tx:
            return tx.execute(sql, params)

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        with self._lock:
            if self._memory_conn is not None:
                return self._memory_conn.execute(sql, tuple(params)).fetchone()
            conn = self._open()
            try:
                return conn.execute(sql, tuple(params)).fetchone()
            finally:
                conn.close()

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        with self._lock:
            if self._memory_conn is not None:
                return list(self._memory_conn.execute(sql, tuple(params)).fetchall())
            conn = self._open()
            try:
                return list(conn.execute(sql, tuple(params)).fetchall())
            finally:
                conn.close()

    def executescript(self, script: str) -> None:
        if not script or not script.strip():
            return
        with self._lock:
            if self._memory_conn is not None:
                self._memory_conn.executescript(script)
                self._memory_conn.execute("PRAGMA foreign_keys = ON")
                return
            conn = self._open()
            try:
                conn.executescript(script)
            finally:
                conn.close()

    def table_exists(self, table: str) -> bool:
        row = self.fetch_one(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
        return row is not None

    def close(self) -> None:
        with self._lock:
            if self._memory_conn is not None:
                self._memory_conn.close()
                self._memory_conn = None


__all__ = ["SQLiteStorage", "_SQLiteTransaction"]
