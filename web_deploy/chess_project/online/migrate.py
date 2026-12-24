"""CLI entrypoint to apply database migrations against SQLite or DATABASE_URL."""

from __future__ import annotations

import argparse
import sys

from .migrations.runner import apply_migrations, current_version
from .storage.factory import create_storage, storage_from_env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply Neon Chess database migrations.")
    parser.add_argument("--database-url", default="", help="Override DATABASE_URL.")
    parser.add_argument("--sqlite-path", default="", help="Override local SQLite path.")
    parser.add_argument("--status", action="store_true", help="Print current schema version without migrating.")
    args = parser.parse_args(argv)

    if args.database_url:
        storage = create_storage(database_url=args.database_url)
    elif args.sqlite_path:
        storage = create_storage(sqlite_path=args.sqlite_path)
    else:
        storage = storage_from_env()

    try:
        if args.status:
            print(f"dialect={storage.dialect} version={current_version(storage)}")
            return 0
        version = apply_migrations(storage)
        print(f"Migrated ({storage.dialect}) to schema version {version}.")
        return 0
    finally:
        storage.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
