"""CLI for bootstrapping administrator accounts safely against SQLite or DATABASE_URL."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import urllib.parse
from datetime import datetime, timezone

from chess_project.online.migrations.runner import apply_migrations
from chess_project.online.storage.factory import create_storage, storage_from_env
from chess_project.services.accounts import (
    EMAIL_RE,
    USERNAME_RE,
    AccountService,
    generate_totp_secret,
    verify_totp,
)


def _validate_admin_password(password: str) -> str | None:
    if len(password) < 12:
        return "Admin password must be at least 12 characters long."
    if len(password) > 128:
        return "Admin password must be at most 128 characters long."
    has_upper = any(ch.isupper() for ch in password)
    has_lower = any(ch.islower() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    has_symbol = any(not ch.isalnum() for ch in password)
    if sum([has_upper, has_lower, has_digit, has_symbol]) < 3:
        return "Admin password must include at least 3 of: uppercase, lowercase, digits, symbols."
    return None


def _prompt(text: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{text}{suffix}: ").strip()
    return value or default


def _prompt_secret(text: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(f"{text}: ")
    return sys.stdin.readline().rstrip("\r\n")


def _cmd_create_admin(args: argparse.Namespace) -> int:
    if args.database_url:
        storage = create_storage(database_url=args.database_url)
    elif args.sqlite_path:
        storage = create_storage(sqlite_path=args.sqlite_path)
    else:
        storage = storage_from_env()

    try:
        apply_migrations(storage)
        accounts = AccountService(storage)

        username = (args.username or _prompt("Admin username (3-24 letters/digits/_)")).strip()
        if not USERNAME_RE.fullmatch(username):
            print("Error: Username must be 3-24 characters using letters, digits or underscores.", file=sys.stderr)
            return 1

        email = (args.email or _prompt("Admin email")).strip().lower()
        if not EMAIL_RE.fullmatch(email):
            print("Error: Invalid email address.", file=sys.stderr)
            return 1

        display_name = (args.display_name or _prompt("Display name", username)).strip()[:40] or username

        password = _prompt_secret("Strong admin password (min 12 chars)")
        err = _validate_admin_password(password)
        if err:
            print(f"Error: {err}", file=sys.stderr)
            return 1
        confirm = _prompt_secret("Confirm admin password")
        if password != confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1

        totp_secret: str | None = None
        setup_totp = args.enable_totp
        if not setup_totp and not args.no_totp and sys.stdin.isatty():
            answer = _prompt("Set up optional TOTP 2FA now? (recommended) [y/N]", "n").lower()
            setup_totp = answer in {"y", "yes"}

        if setup_totp:
            candidate_secret = generate_totp_secret()
            issuer = urllib.parse.quote("Neon Chess")
            label = urllib.parse.quote(f"Neon Chess:{username}")
            uri = f"otpauth://totp/{label}?secret={candidate_secret}&issuer={issuer}"
            print("\nTOTP secret (add to your authenticator app):")
            print(f"  Secret: {candidate_secret}")
            print(f"  URI:    {uri}")
            code = _prompt("Enter the 6-digit code from your authenticator app to confirm")
            if not verify_totp(candidate_secret, code):
                print("Error: TOTP verification code did not match. Aborting.", file=sys.stderr)
                return 1
            totp_secret = candidate_secret

        now_iso = datetime.now(timezone.utc).isoformat()
        pwd_hash = accounts.hasher.hash(password)

        with storage.transaction() as tx:
            existing = tx.fetch_one(
                "SELECT id, username, email FROM users WHERE username = ? OR email = ?",
                (username, email),
            )
            if existing is not None:
                if not args.promote_existing:
                    print(
                        "Error: Username or email already exists. Pass --promote-existing to promote and rotate password.",
                        file=sys.stderr,
                    )
                    return 1
                user_id = int(existing["id"])
                tx.execute(
                    "UPDATE users SET password_hash = ?, display_name = ?, role = 'admin', is_guest = 0, "
                    "totp_secret = COALESCE(?, totp_secret), banned_until = NULL, suspended_until = NULL, "
                    "updated_at = ? WHERE id = ?",
                    (pwd_hash, display_name, totp_secret, now_iso, user_id),
                )
                tx.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                action_name = "cli.promote_admin"
            else:
                user_id = tx.execute(
                    "INSERT INTO users (username, email, password_hash, display_name, role, is_guest, totp_secret, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 'admin', 0, ?, ?, ?)",
                    (username, email, pwd_hash, display_name, totp_secret, now_iso, now_iso),
                )
                action_name = "cli.create_admin"

            tx.execute(
                "INSERT INTO audit_log "
                "(actor_id, actor_username, actor_role, action, target_type, target_id, reason, details_json, created_at) "
                "VALUES (?, ?, 'admin', ?, 'user', ?, 'CLI bootstrap', ?, ?)",
                (
                    user_id,
                    username,
                    action_name,
                    str(user_id),
                    json.dumps({"totp_enabled": bool(totp_secret), "dialect": storage.dialect}),
                    now_iso,
                ),
            )

        print(f"Admin account '{username}' (id={user_id}, dialect={storage.dialect}, 2fa={bool(totp_secret)}) is ready.")
        return 0
    finally:
        storage.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chess_project.admin", description="Neon Chess admin bootstrap CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    create_p = sub.add_parser("create-admin", help="Create or promote an administrator account interactively.")
    create_p.add_argument("--database-url", default="", help="Override DATABASE_URL.")
    create_p.add_argument("--sqlite-path", default="", help="Override local SQLite database path.")
    create_p.add_argument("--username", default="", help="Admin username.")
    create_p.add_argument("--email", default="", help="Admin email.")
    create_p.add_argument("--display-name", default="", help="Display name.")
    create_p.add_argument("--promote-existing", action="store_true", help="Promote existing user and update password.")
    create_p.add_argument("--enable-totp", action="store_true", help="Enroll TOTP two-factor authentication.")
    create_p.add_argument("--no-totp", action="store_true", help="Skip the interactive TOTP prompt.")

    args = parser.parse_args(argv)
    if args.command == "create-admin":
        return _cmd_create_admin(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
