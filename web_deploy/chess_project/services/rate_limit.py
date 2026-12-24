"""Persistent sliding-window rate limiter backed by SQLite or PostgreSQL."""

from __future__ import annotations

import time
from typing import Any


class RateLimiter:
    def __init__(self, db: Any) -> None:
        self.db = db

    def check(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        window_seconds = max(1, window_seconds)
        now = int(time.time())
        window_start = now - (now % window_seconds)
        if hasattr(self.db, "transaction"):
            with self.db.transaction() as tx:
                tx.execute(
                    "DELETE FROM rate_limits WHERE window_start < ?",
                    (window_start - window_seconds,),
                )
                row = tx.fetch_one(
                    "SELECT count FROM rate_limits WHERE key = ? AND window_start = ?",
                    (key, window_start),
                )
                count = int(row["count"]) if row is not None else 0
                if count >= limit:
                    return False, window_seconds - (now - window_start)
                if row is None:
                    tx.execute(
                        "INSERT INTO rate_limits (key, window_start, count) VALUES (?, ?, 1)",
                        (key, window_start),
                    )
                else:
                    tx.execute(
                        "UPDATE rate_limits SET count = count + 1 WHERE key = ? AND window_start = ?",
                        (key, window_start),
                    )
            return True, 0
        with self.db.connection() as connection:
            connection.execute(
                "DELETE FROM rate_limits WHERE window_start < ?",
                (window_start - window_seconds,),
            )
            row = connection.execute(
                "SELECT count FROM rate_limits WHERE key = ? AND window_start = ?",
                (key, window_start),
            ).fetchone()
            count = int(row["count"]) if row is not None else 0
            if count >= limit:
                return False, window_seconds - (now - window_start)
            if row is None:
                connection.execute(
                    "INSERT INTO rate_limits (key, window_start, count) VALUES (?, ?, 1)",
                    (key, window_start),
                )
            else:
                connection.execute(
                    "UPDATE rate_limits SET count = count + 1 WHERE key = ? AND window_start = ?",
                    (key, window_start),
                )
        return True, 0


__all__ = ["RateLimiter"]
