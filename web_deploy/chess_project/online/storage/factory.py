"""Storage factory selecting PostgreSQL via DATABASE_URL or SQLite locally."""

from __future__ import annotations

import os
from pathlib import Path

from .base import Storage
from .postgres import PostgresStorage
from .sqlite import SQLiteStorage

DEFAULT_SQLITE_PATH = Path(__file__).resolve().parents[2] / "web" / "data" / "neon_chess.db"


def create_storage(database_url: str | None = None, sqlite_path: str | Path | None = None) -> Storage:
    url = (database_url or "").strip()
    if url.startswith(("postgres://", "postgresql://")):
        return PostgresStorage(url)
    if url.startswith("sqlite:///"):
        return SQLiteStorage(url[len("sqlite:///") :])
    resolved = sqlite_path if sqlite_path is not None else DEFAULT_SQLITE_PATH
    return SQLiteStorage(resolved)


def storage_from_env(default_sqlite_path: str | Path | None = None) -> Storage:
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        return create_storage(database_url=database_url)
    sqlite_path = (
        os.environ.get("NEON_CHESS_DB")
        or os.environ.get("SQLITE_PATH")
        or default_sqlite_path
        or DEFAULT_SQLITE_PATH
    )
    return create_storage(sqlite_path=sqlite_path)


__all__ = ["DEFAULT_SQLITE_PATH", "create_storage", "storage_from_env"]
