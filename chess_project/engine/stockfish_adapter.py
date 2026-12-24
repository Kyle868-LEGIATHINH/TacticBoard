"""Backward-compatible import shim for chess_project.engine.stockfish."""

from .stockfish.adapter import *  # noqa: F401,F403
from .stockfish.adapter import __all__  # noqa: F401
