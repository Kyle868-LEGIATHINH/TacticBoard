"""Versioned schema migrations."""

from __future__ import annotations

from dataclasses import dataclass

from .schema_v1 import SCHEMA_V1, to_postgres


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sqlite_sql: str
    postgres_sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "initial_stateless_schema", SCHEMA_V1, to_postgres(SCHEMA_V1)),
    Migration(2, "legacy_sqlite_game_normalization", "", ""),
)


def migration_for(dialect: str, migration: Migration) -> str:
    return migration.postgres_sql if dialect == "postgres" else migration.sqlite_sql


__all__ = ["MIGRATIONS", "Migration", "migration_for"]
