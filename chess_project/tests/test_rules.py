"""Rules, FEN/SAN/UCI/PGN and Chess960 tests."""

from __future__ import annotations

import random

import chess
import pytest

from chess_project.engine import Board
from chess_project.engine.constants import MOVE_CASTLE, START_FEN
from chess_project.engine.move import move_to_uci
from chess_project.engine.pgn import PGNParseError, export_pgn, game_from_uci_moves, parse_pgn


def test_fen_roundtrip_and_initial_board() -> None:
    board = Board()
    assert board.fen() == START_FEN
    assert len(board.legal_moves()) == 20
    board.push_uci("e2e4")
    assert board.fen().split()[1] == "b"
    assert board.fen().split()[3] == "e3"


def test_castling_en_passant_and_promotion() -> None:
    board = Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    assert board.parse_uci("e1g1") in board.legal_moves()
    assert board.parse_uci("e1c1") in board.legal_moves()
    castle_moves = {board.uci_for_move(move) for move in board.legal_moves() if move & MOVE_CASTLE}
    assert castle_moves == {"e1g1", "e1c1"}
    assert board.move_to_san(board.parse_uci("e1g1")) == "O-O"
    board.push_uci("e1g1")
    assert board.squares[6] == 5 and board.squares[5] == 3
    assert board.squares[7] == -1

    ep = Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
    assert ep.parse_uci("e5d6") in ep.legal_moves()
    ep.push_uci("e5d6")
    assert ep.squares[35] == -1 and ep.squares[43] == 0

    promo = Board("4k3/6P1/8/8/8/8/8/4K3 w - - 0 1")
    promos = {move_to_uci(move) for move in promo.legal_moves() if move_to_uci(move).startswith("g7g8")}
    assert promos == {"g7g8q", "g7g8r", "g7g8b", "g7g8n"}


def test_checkmate_stalemate_and_draw_rules() -> None:
    mate = Board("7k/6Q1/6K1/8/8/8/8/8 w - - 0 1")
    mate.push_uci("g7h7")
    assert mate.is_checkmate()
    assert mate.outcome() == ("white", "checkmate")

    stalemate = Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    assert stalemate.is_stalemate()
    assert stalemate.outcome() == ("draw", "stalemate")

    assert Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1").is_insufficient_material()
    assert Board("4k3/8/8/8/8/8/8/4KB2 w - - 0 1").is_insufficient_material()
    assert not Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1").is_insufficient_material()
    assert Board("4k3/8/8/8/8/8/8/4K3 w - - 100 1").is_fifty_move_draw()

    repetition = Board()
    for uci in ("g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"):
        repetition.push_uci(uci)
    assert repetition.is_threefold_repetition()
    assert repetition.is_draw()


def test_san_roundtrip_disambiguation() -> None:
    board = Board("4k3/8/8/8/8/8/8/1N1NK3 w - - 0 1")
    legal = board.legal_moves()
    for move in legal:
        san = board.move_to_san(move)
        assert board.parse_san(san) == move
    assert board.parse_san("Nbc3") in legal
    assert board.parse_san("Ndc3") in legal
    with pytest.raises(ValueError):
        board.parse_san("Nc3")


def test_pgn_import_export_and_errors() -> None:
    pgn_text = """[Event "Test"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 {Ruy Lopez} 1-0
"""
    games = parse_pgn(pgn_text)
    assert len(games) == 1
    game = games[0]
    assert game.moves_san == ["e4", "e5", "Nf3", "Nc6", "Bb5"]
    assert game.moves_uci == ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]
    exported = export_pgn(game)
    again = parse_pgn(exported)[0]
    assert again.moves_uci == game.moves_uci
    with pytest.raises(PGNParseError):
        parse_pgn("1. e4 e5 2. Ke9")


def test_chess960_start_and_castling() -> None:
    fen = "rk2r3/8/8/8/8/8/8/RK2R3 w EAea - 0 1"
    ours = Board(fen, chess960=True)
    theirs = chess.Board(fen, chess960=True)
    assert sorted(ours.uci_for_move(move) for move in ours.legal_moves()) == sorted(m.uci() for m in theirs.legal_moves)
    # Castling with king on b1 and rook on a1 (king-takes-rook UCI).
    ours.push_uci("b1a1")
    theirs.push_uci("b1a1")
    assert ours.squares[2] == 5 and ours.squares[3] == 3
    assert ours.fen().split()[2] == "ea"
    assert ours.fen().split()[0] == theirs.fen().split()[0]


def test_random_positions_match_python_chess() -> None:
    randomizer = random.Random(123)
    for _ in range(5):
        ours = Board()
        theirs = chess.Board()
        for ply in range(24):
            if theirs.is_game_over():
                break
            our_moves = sorted(ours.uci_for_move(move) for move in ours.legal_moves())
            their_moves = sorted(m.uci() for m in theirs.legal_moves)
            assert our_moves == their_moves
            uci = randomizer.choice(their_moves)
            ours.push_uci(uci)
            theirs.push_uci(uci)
        ours_parts = ours.fen().split()
        theirs_parts = theirs.fen().split()
        assert ours_parts[0] == theirs_parts[0]
        assert ours_parts[1] == theirs_parts[1]
        assert sorted(ours_parts[2]) == sorted(theirs_parts[2])
