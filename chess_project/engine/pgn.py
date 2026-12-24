"""PGN parsing and export without external dependencies."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .board import Board
from .constants import START_FEN


class PGNParseError(ValueError):
    """Raised when a PGN document cannot be parsed."""


@dataclass(slots=True)
class PGNGame:
    tags: dict[str, str] = field(default_factory=dict)
    moves_san: list[str] = field(default_factory=list)
    moves_uci: list[str] = field(default_factory=list)
    start_fen: str = START_FEN
    result: str = "*"
    comments: list[str] = field(default_factory=list)

    @property
    def white(self) -> str:
        return self.tags.get("White", "?")

    @property
    def black(self) -> str:
        return self.tags.get("Black", "?")

    @property
    def event(self) -> str:
        return self.tags.get("Event", "?")

    @property
    def date(self) -> str:
        return self.tags.get("Date", "????.??.??")

    @property
    def eco(self) -> str:
        return self.tags.get("ECO", "")

    @property
    def opening(self) -> str:
        return self.tags.get("Opening", self.tags.get("ECO", ""))

    def to_pgn(self) -> str:
        return export_pgn(self)


TAG_RE = re.compile(r'^\[([A-Za-z0-9_]+)\s+"((?:[^"\\]|\\.)*)"\]\s*$')
RESULT_TOKENS = {"1-0", "0-1", "1/2-1/2", "*"}


def _split_games(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    games: list[list[str]] = []
    current: list[str] = []
    saw_moves = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and saw_moves:
            games.append(current)
            current = []
            saw_moves = False
        current.append(line)
        if stripped and not stripped.startswith("[") and not stripped.startswith(";") and not stripped.startswith("%"):
            saw_moves = True
    if current and any(line.strip() for line in current):
        games.append(current)
    return ["\n".join(game).strip() for game in games if "\n".join(game).strip()]


def _strip_comments_and_variations(movetext: str) -> tuple[str, list[str]]:
    comments: list[str] = []
    output: list[str] = []
    index = 0
    length = len(movetext)
    variation_depth = 0
    while index < length:
        char = movetext[index]
        if char == "{":
            index += 1
            comment_start = index
            while index < length and movetext[index] != "}":
                index += 1
            comment = movetext[comment_start:index].strip()
            if comment and variation_depth == 0:
                comments.append(comment)
            index += 1
            output.append(" ")
            continue
        if char == ";":
            while index < length and movetext[index] != "\n":
                index += 1
            continue
        if char == "(":
            variation_depth += 1
            index += 1
            continue
        if char == ")":
            if variation_depth > 0:
                variation_depth -= 1
            index += 1
            output.append(" ")
            continue
        if variation_depth == 0:
            output.append(char)
        index += 1
    return "".join(output), comments


def parse_game(game_text: str) -> PGNGame:
    tags: dict[str, str] = {}
    movetext_lines: list[str] = []
    for line in game_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("%"):
            continue
        tag_match = TAG_RE.match(stripped)
        if tag_match:
            tags[tag_match.group(1)] = tag_match.group(2).replace('\\"', '"').replace("\\\\", "\\")
        elif stripped.startswith("["):
            raise PGNParseError(f"Invalid PGN tag: {stripped!r}")
        else:
            movetext_lines.append(stripped)
    movetext = " ".join(movetext_lines)
    cleaned, comments = _strip_comments_and_variations(movetext)
    start_fen = tags.get("FEN", START_FEN)
    board = Board(start_fen)
    moves_san: list[str] = []
    moves_uci: list[str] = []
    result = tags.get("Result", "*")
    tokens = cleaned.split()
    for token in tokens:
        if token in RESULT_TOKENS:
            result = token
            continue
        if token.startswith("$"):
            continue
        if re.fullmatch(r"\d+\.+", token):
            continue
        if re.fullmatch(r"\d+\.+.+", token):
            token = token.split("...", 1)[-1] if "..." in token else token.split(".", 1)[-1]
            if not token:
                continue
        if not token or token in ("e.p.", "ep"):
            continue
        token = token.rstrip("!?")
        if not token:
            continue
        try:
            move = board.parse_san(token)
        except ValueError as exc:
            raise PGNParseError(f"Invalid move {token!r} at move {len(moves_san) + 1}") from exc
        san = board.move_to_san(move)
        uci = board.uci_for_move(move)
        moves_san.append(san)
        moves_uci.append(uci)
        board.make_move(move)
    if not moves_san and not tags:
        raise PGNParseError("Empty PGN game")
    return PGNGame(
        tags=tags,
        moves_san=moves_san,
        moves_uci=moves_uci,
        start_fen=start_fen,
        result=result,
        comments=comments,
    )


def parse_pgn(text: str) -> list[PGNGame]:
    if not text.strip():
        raise PGNParseError("Empty PGN document")
    games = _split_games(text)
    if not games:
        raise PGNParseError("No PGN games found")
    return [parse_game(game) for game in games]


def load_pgn_file(path: str | Path) -> list[PGNGame]:
    return parse_pgn(Path(path).read_text(encoding="utf-8"))


def _escape_tag(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def export_pgn(game: PGNGame, include_comments: bool = True) -> str:
    tags = dict(game.tags)
    tags.setdefault("Event", "Neon Chess")
    tags.setdefault("Site", "Neon Chess")
    tags.setdefault("Date", "????.??.??")
    tags.setdefault("Round", "-")
    tags.setdefault("White", "?")
    tags.setdefault("Black", "?")
    tags["Result"] = game.result
    if game.start_fen != START_FEN:
        tags["FEN"] = game.start_fen
        tags.setdefault("SetUp", "1")
    tag_order = ["Event", "Site", "Date", "Round", "White", "Black", "Result", "ECO", "Opening", "FEN", "SetUp", "TimeControl"]
    ordered_keys = [key for key in tag_order if key in tags] + [key for key in tags if key not in tag_order]
    lines = [f'[{key} "{_escape_tag(str(tags[key]))}"]' for key in ordered_keys]
    lines.append("")
    move_parts: list[str] = []
    for index, san in enumerate(game.moves_san):
        if index % 2 == 0:
            move_parts.append(f"{index // 2 + 1}. {san}")
        else:
            move_parts.append(san)
        if include_comments and index < len(game.comments) and game.comments[index]:
            move_parts.append("{" + game.comments[index].replace("}", "") + "}")
    move_parts.append(game.result)
    lines.append(" ".join(move_parts))
    return "\n".join(lines).rstrip() + "\n"


def export_games_pgn(games: list[PGNGame]) -> str:
    return "\n".join(export_pgn(game) for game in games)


def game_from_uci_moves(
    moves_uci: list[str],
    start_fen: str = START_FEN,
    white: str = "Người chơi",
    black: str = "Máy",
    result: str = "*",
    tags: dict[str, str] | None = None,
) -> PGNGame:
    board = Board(start_fen)
    moves_san: list[str] = []
    applied: list[str] = []
    for uci in moves_uci:
        move = board.parse_uci(uci)
        moves_san.append(board.move_to_san(move))
        applied.append(board.uci_for_move(move))
        board.make_move(move)
    merged_tags = {"White": white, "Black": black}
    if tags:
        merged_tags.update(tags)
    return PGNGame(
        tags=merged_tags,
        moves_san=moves_san,
        moves_uci=applied,
        start_fen=start_fen,
        result=result,
    )


__all__ = [
    "PGNGame",
    "PGNParseError",
    "parse_game",
    "parse_pgn",
    "load_pgn_file",
    "export_pgn",
    "export_games_pgn",
    "game_from_uci_moves",
]
