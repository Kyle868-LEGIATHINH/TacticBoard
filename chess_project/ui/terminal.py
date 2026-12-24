"""Terminal presentation helpers: themes, Unicode board, arrows and clocks."""

from __future__ import annotations

from dataclasses import dataclass

from chess_project.engine.board import Board
from chess_project.engine.constants import (
    BLACK,
    UNICODE_PIECES,
    WHITE,
    file_of,
    piece_color,
    piece_type,
    rank_of,
    square_name,
)


@dataclass(frozen=True, slots=True)
class TerminalTheme:
    name: str
    label: str
    background: str
    foreground: str
    accent: str
    light_square: str
    dark_square: str
    highlight: str
    muted: str


THEMES: dict[str, TerminalTheme] = {
    "neon": TerminalTheme(
        "neon", "Neon xanh", "#050b08", "#39ff88", "#7dffb2",
        "#143324", "#0a1d14", "#1f6f49", "#2c7a56",
    ),
    "amber": TerminalTheme(
        "amber", "Hổ phách", "#120d04", "#ffc857", "#ffe08a",
        "#3b2a0d", "#1f1607", "#7a5a16", "#806322",
    ),
    "ice": TerminalTheme(
        "ice", "Băng xanh", "#041019", "#7dd3fc", "#bae6fd",
        "#123247", "#0a1d2c", "#1d5d82", "#286f96",
    ),
    "magenta": TerminalTheme(
        "magenta", "Hồng neon", "#120512", "#ff6ad5", "#ffb3ec",
        "#3a1337", "#210b20", "#782767", "#85336f",
    ),
}

PIECE_GLYPHS = UNICODE_PIECES
ARROW_DIRECTIONS: dict[tuple[int, int], str] = {}
for _from in range(64):
    for _to in range(64):
        if _from == _to:
            continue
        _df = file_of(_to) - file_of(_from)
        _dr = rank_of(_to) - rank_of(_from)
        if _dr == 0:
            ARROW_DIRECTIONS[(_from, _to)] = "→" if _df > 0 else "←"
        elif _df == 0:
            ARROW_DIRECTIONS[(_from, _to)] = "↑" if _dr > 0 else "↓"
        elif _df > 0 and _dr > 0:
            ARROW_DIRECTIONS[(_from, _to)] = "↗"
        elif _df < 0 and _dr > 0:
            ARROW_DIRECTIONS[(_from, _to)] = "↖"
        elif _df > 0 and _dr < 0:
            ARROW_DIRECTIONS[(_from, _to)] = "↘"
        else:
            ARROW_DIRECTIONS[(_from, _to)] = "↙"


def format_clock(milliseconds: int) -> str:
    seconds = max(0, milliseconds) // 1000
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def board_lines(
    board: Board,
    *,
    flipped: bool = False,
    selected: int | None = None,
    targets: set[int] | None = None,
    last_move: tuple[int, int] | None = None,
    hint_from: int | None = None,
    hint_to: int | None = None,
    check_square: int | None = None,
) -> list[str]:
    """Render a Unicode board with simple, unambiguous coordinate highlights."""
    targets = targets or set()
    files = "hgfedcba" if flipped else "abcdefgh"
    ranks = range(1, 9) if flipped else range(8, 0, -1)
    lines: list[str] = []
    for rank_number in ranks:
        cells: list[str] = [f"{rank_number}"]
        for file_char in files:
            square = (rank_number - 1) * 8 + "abcdefgh".index(file_char)
            piece = board.squares[square]
            glyph = "·" if piece < 0 else PIECE_GLYPHS[(piece_color(piece), piece_type(piece))]
            marker = " "
            if square == selected:
                marker = "["
            elif square in targets:
                marker = "·"
            elif hint_from == square or hint_to == square:
                marker = "◆"
            elif check_square == square:
                marker = "!"
            elif last_move and square in last_move:
                marker = "·"
            cells.append(f"{marker}{glyph}")
        lines.append(" ".join(cells))
    lines.append("   " + "  ".join(files))
    if hint_from is not None and hint_to is not None:
        arrow = ARROW_DIRECTIONS.get((hint_from, hint_to), "→")
        lines.append(f"Gợi ý: {square_name(hint_from)} {arrow} {square_name(hint_to)}")
    return lines


def move_list_text(history_san: list[str], max_items: int = 40) -> str:
    if not history_san:
        return "Chưa có nước đi."
    pairs: list[str] = []
    for index in range(0, len(history_san), 2):
        white = history_san[index]
        black = history_san[index + 1] if index + 1 < len(history_san) else ""
        pairs.append(f"{index // 2 + 1}. {white} {black}".rstrip())
    if len(pairs) > max_items:
        pairs = pairs[-max_items:]
        pairs.insert(0, "…")
    return "  ".join(pairs)


__all__ = [
    "TerminalTheme",
    "THEMES",
    "board_lines",
    "format_clock",
    "move_list_text",
]
