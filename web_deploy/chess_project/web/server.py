"""FastAPI application for the Neon Chess graphical web interface and Vercel target.

Supports both local development (SQLite + in-process game manager via run_web.py)
and stateless production deployment (PostgreSQL via DATABASE_URL + stateless online API).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from chess_project.online.migrations.runner import apply_migrations
from chess_project.online.storage.base import Storage
from chess_project.online.storage.factory import storage_from_env
from chess_project.services.database import Database
from chess_project.web.api import admin, analysis, auth, content, games, online, ws
from chess_project.web.api.deps import SESSION_COOKIE, bearer_token, json_error
from chess_project.web.state import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_DB_PATH,
    STATIC_DIR,
    AppState,
)

_CSRF_EXEMPT_PATHS: frozenset[str] = frozenset(
    {
        "/api/auth/login",
        "/api/auth/register",
        "/api/auth/guest",
        "/api/auth/password-reset/request",
        "/api/auth/password-reset/confirm",
        "/api/cron/cleanup",
    }
)


def _allowed_origins() -> set[str]:
    raw = os.environ.get("ALLOWED_ORIGINS", "")
    return {item.strip().rstrip("/") for item in raw.split(",") if item.strip()}


def _origin_matches_request(origin: str, request: Request, configured: set[str]) -> bool:
    cleaned = origin.strip().rstrip("/")
    if not cleaned:
        return True
    if cleaned in configured:
        return True
    parsed = urlparse(cleaned)
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if parsed.netloc and host and parsed.netloc.lower() == host.lower():
        return True
    return False


def create_app(
    db_path: str | Path | None = None,
    config_path: str | Path | None = None,
    storage: Database | Storage | None = None,
) -> FastAPI:
    resolved_config = (
        str(config_path)
        if config_path is not None
        else (str(DEFAULT_CONFIG_PATH) if DEFAULT_CONFIG_PATH else None)
    )
    if storage is not None:
        db: Database | Storage = storage
        apply_migrations(db)  # type: ignore[arg-type]
    elif db_path is not None:
        db = Database(str(db_path))
    elif os.environ.get("DATABASE_URL", "").strip():
        db = storage_from_env(default_sqlite_path=DEFAULT_DB_PATH)
        apply_migrations(db)
    else:
        db = Database(str(DEFAULT_DB_PATH))

    state = AppState(db, resolved_config)

    app = FastAPI(title="Neon Chess", version="2.0.0", docs_url="/api/docs", redoc_url=None)
    app.state.chess = state

    @app.middleware("http")
    async def security_and_csrf_middleware(request: Request, call_next: Any) -> Any:
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > 2_000_000:
            return json_error(413, "Request payload too large.")

        method = request.method.upper()
        path = request.url.path

        if method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and not _origin_matches_request(origin, request, _allowed_origins()):
                return json_error(403, "Cross-origin request blocked.")

            auth_header = request.headers.get("authorization")
            cookie_token = request.cookies.get(SESSION_COOKIE)
            using_cookie_auth = bool(cookie_token) and not bearer_token(auth_header)

            if using_cookie_auth and path not in _CSRF_EXEMPT_PATHS:
                csrf_header = request.headers.get("x-csrf-token", "")
                if not state.accounts.sessions.verify_csrf(cookie_token or "", csrf_header):
                    return json_error(403, "CSRF token missing or invalid.")

            if (
                not path.startswith("/api/auth/")
                and not path.startswith("/api/admin/")
                and path != "/api/cron/cleanup"
                and state.admin.is_flag_enabled("maintenance_mode")
            ):
                token = bearer_token(auth_header) or cookie_token
                actor = state.accounts.user_from_token(token) if token else None
                if not actor or str(actor.get("role") or "user") not in {"moderator", "admin"}:
                    return json_error(503, "Neon Chess is currently under maintenance. Please try again shortly.")

        response = await call_next(request)
        if request.url.path.startswith(("/static/js/", "/static/css/")) or request.url.path in ("/", "/admin"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; media-src 'self' data:; "
            "connect-src 'self' ws: wss: https://rest.ably.io https://realtime.ably.io wss://realtime.ably.io; "
            "worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        return response

    from fastapi.staticfiles import StaticFiles

    app.include_router(auth.router)
    app.include_router(online.router)
    app.include_router(admin.router)
    app.include_router(games.router)
    app.include_router(analysis.router)
    app.include_router(content.router)
    app.include_router(ws.router)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/admin")
        async def admin_index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/favicon.svg")
        async def favicon() -> FileResponse:
            return FileResponse(STATIC_DIR / "assets" / "favicon.svg")

        @app.get("/{path:path}")
        async def spa(path: str) -> Any:
            if path.startswith("api/") or path.startswith("ws/"):
                raise HTTPException(status_code=404, detail="Endpoint not found.")
            candidate = (STATIC_DIR / path).resolve()
            try:
                candidate.relative_to(STATIC_DIR.resolve())
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="Endpoint not found.") from exc
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()


__all__ = ["app", "create_app"]
