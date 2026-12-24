"""Shared desktop widget helpers and chess display utilities."""

from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.engine.move import move_from, move_to
from chess_project.desktop.widgets.board_widget import (
    CLASSIFICATION_BADGES,
    index_to_square,
    piece_url,
    square_to_index,
)

PIECE_ORDER = "QRBNP"


def format_clock(ms: int | float) -> str:
    value = max(0, int(ms or 0))
    if value >= 3_600_000:
        hours = value // 3_600_000
        minutes = (value % 3_600_000) // 60_000
        seconds = (value % 60_000) // 1000
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    if value >= 60_000:
        minutes = value // 60_000
        seconds = (value % 60_000) // 1000
        return f"{minutes}:{seconds:02d}"
    seconds = value // 1000
        # tenths are useful under ten seconds
    tenths = (value % 1000) // 100
    return f"{seconds}.{tenths}"


def score_text(score_cp: int | None, mate_in: int | None = None) -> str:
    if mate_in is not None:
        return f"#{mate_in}" if mate_in >= 0 else f"#-{abs(mate_in)}"
    value = float(score_cp or 0) / 100.0
    return f"{value:+.2f}"


def eval_fraction(score_cp: int | None, mate_in: int | None = None) -> float:
    """Return white's share of the evaluation bar in [0, 1]."""
    if mate_in is not None:
        return 1.0 if mate_in > 0 else 0.0
    cp = max(-1000.0, min(1000.0, float(score_cp or 0)))
    return 1.0 / (1.0 + math.exp(-cp / 320.0))


def classification_info(name: str | None) -> tuple[str, str]:
    return CLASSIFICATION_BADGES.get(str(name or ""), ("", "#8ea397"))


def piece_pixmap(piece: str, piece_set: str = "classic", size: int = 32) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(piece_url(piece, piece_set))
    if renderer.isValid():
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter)
        painter.end()
    return pixmap


def piece_icon(piece: str, piece_set: str = "classic", size: int = 28) -> QIcon:
    return QIcon(piece_pixmap(piece, piece_set, size))


def piece_letter_for_san(san: str) -> str:
    text = str(san or "").strip()
    if not text:
        return ""
    if text.startswith("O-O"):
        return "K"
    if text[0] in "KQRBN":
        return text[0]
    return "P"


def captured_pieces(board: Board, start_fen: str = START_FEN) -> dict[str, list[str]]:
    try:
        start = Board(start_fen)
    except ValueError:
        start = Board(START_FEN)
    index_letters = ["P", "N", "B", "R", "Q", "K", "p", "n", "b", "r", "q", "k"]
    initial = [0] * 12
    current = [0] * 12
    for piece in start.squares:
        if piece >= 0:
            initial[piece] += 1
    for piece in board.squares:
        if piece >= 0:
            current[piece] += 1
    white_captured: list[str] = []
    black_captured: list[str] = []
    for index, letter in enumerate(index_letters):
        missing = max(0, initial[index] - current[index])
        if not missing:
            continue
        target = white_captured if index >= 6 else black_captured
        target.extend([letter] * missing)
    order = "QRBNP"
    white_captured.sort(key=lambda item: order.find(item.upper()) if item.upper() in order else 9)
    black_captured.sort(key=lambda item: order.find(item.upper()) if item.upper() in order else 9)
    return {"white": white_captured, "black": black_captured}


def legal_moves_for_fen(fen: str) -> list[dict[str, Any]]:
    board = Board(fen)
    moves: list[dict[str, Any]] = []
    for move in board.legal_moves():
        uci = board.uci_for_move(move)
        moves.append(
            {
                "uci": uci,
                "from": uci[:2],
                "to": uci[2:4],
                "promotion": uci[4:5] or None,
                "san": board.move_to_san(move),
            }
        )
    return moves


def replay_position(start_fen: str, moves_uci: list[str], ply: int) -> tuple[Board, dict[str, str] | None]:
    board = Board(start_fen)
    last_move: dict[str, str] | None = None
    for index, uci in enumerate(moves_uci[: max(0, ply + 1)]):
        try:
            move = board.parse_uci(uci)
        except ValueError:
            break
        san = board.move_to_san(move)
        board.make_move(move)
        last_move = {"from": uci[:2], "to": uci[2:4], "san": san, "uci": uci}
    return board, last_move


__all__ = [
    "format_clock",
    "score_text",
    "eval_fraction",
    "classification_info",
    "piece_pixmap",
    "piece_icon",
    "piece_letter_for_san",
    "captured_pieces",
    "legal_moves_for_fen",
    "replay_position",
]
