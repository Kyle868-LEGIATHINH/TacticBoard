"""Vercel serverless ASGI entry point."""

from chess_project.web.server import app

__all__ = ["app"]
