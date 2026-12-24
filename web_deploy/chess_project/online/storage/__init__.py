"""Storage abstraction supporting SQLite locally and PostgreSQL in production."""

from __future__ import annotations

from .base import Storage, StorageError, Transaction
from .factory import create_storage, storage_from_env

__all__ = ["Storage", "StorageError", "Transaction", "create_storage", "storage_from_env"]
