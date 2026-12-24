"""Common database storage interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import contextmanager
from typing import Any, Iterator, Mapping, Sequence


class StorageError(RuntimeError):
    """Database storage error."""


class Transaction(ABC):
    """Atomic database transaction."""

    dialect: str = "sqlite"
    supports_skip_locked: bool = False

    @abstractmethod
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Execute a write statement and return lastrowid or affected count."""

    @abstractmethod
    def rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Execute a write statement and return the number of modified rows."""

    @abstractmethod
    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        """Fetch a single row or None."""

    @abstractmethod
    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        """Fetch all matching rows."""


class Storage(ABC):
    """Database backend shared across local SQLite and production PostgreSQL."""

    dialect: str = "sqlite"
    supports_skip_locked: bool = False

    @abstractmethod
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Execute a single statement and return inserted id (if any) or 0."""

    @abstractmethod
    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Mapping[str, Any] | None:
        """Fetch a single row."""

    @abstractmethod
    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]:
        """Fetch all rows."""

    @abstractmethod
    def executescript(self, script: str) -> None:
        """Execute a multi-statement SQL script."""

    @abstractmethod
    def table_exists(self, table: str) -> bool:
        """Return whether the named table exists."""

    @contextmanager
    @abstractmethod
    def transaction(self) -> Iterator[Transaction]:
        """Open an atomic write transaction."""
        yield  # pragma: no cover

    def close(self) -> None:
        """Release any held database connections."""


__all__ = ["Storage", "StorageError", "Transaction"]
