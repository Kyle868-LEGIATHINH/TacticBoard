"""Tests for board animation timing, queueing, effects and final state."""

from __future__ import annotations

from chess_project.desktop.widgets.board_animation import (
    BoardAnimationController,
    MoveAnimation,
    generate_particles,
    move_duration_ms,
)
from chess_project.desktop.widgets.board_widget import BoardWidget, parse_fen
from chess_project.desktop.widgets.utils import legal_moves_for_fen
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN


def _move_position(fen: str, uci: str) -> tuple[str, dict[str, str], Board]:
    board = Board(fen)
    move = board.parse_uci(uci)
    board.make_move(move)
    last_move = {"from": uci[:2], "to": uci[2:4], "uci": uci}
    return board.fen(), last_move, board


def _show_position(
    widget: BoardWidget,
    fen: str,
    *,
    uci: str | None = None,
    in_check: bool = False,
    checkmate: bool | None = None,
    animate: bool = False,
) -> None:
    last_move = None
    if uci:
        last_move = {"from": uci[:2], "to": uci[2:4], "uci": uci}
    widget.set_position(
        fen,
        legal_moves=legal_moves_for_fen(fen),
        last_move=last_move,
        in_check=in_check,
        checkmate=checkmate,
        animate=animate,
    )


def test_move_duration_scales_with_distance_and_mode() -> None:
    assert move_duration_ms(1, "normal") == 120
    assert move_duration_ms(7, "normal") == 260
    assert move_duration_ms(4, "off") == 0
    fast = move_duration_ms(4, "fast")
    normal = move_duration_ms(4, "normal")
    slow = move_duration_ms(4, "slow")
    assert fast < normal < slow


def test_particle_generation_is_deterministic() -> None:
    first = generate_particles(42)
    second = generate_particles(42)
    assert first == second
    assert len(first) == 12
    assert all(0.0 <= particle.angle < 6.3 for particle in first)
    assert all(particle.speed > 0 for particle in first)


def test_controller_queues_and_finishes_cleanly(qapp) -> None:
    controller = BoardAnimationController()
    finished: list[bool] = []
    sounds: list[str] = []
    controller.animationFinished.connect(lambda: finished.append(True))
    controller.soundCue.connect(sounds.append)
    board = [None] * 64
    first = MoveAnimation("e2", "e4", "P", board, board, distance=2.0)
    second = MoveAnimation("e7", "e5", "p", board, board, distance=2.0)
    controller.enqueue(first)
    controller.enqueue(second)
    assert controller.current is first
    assert controller.queue_length == 1
    assert controller.move_animation is not None
    assert controller.move_animation.duration() == first.duration_ms
    assert sounds == ["move"]
    controller.finish_current()
    assert controller.current is second
    assert controller.queue_length == 0
    assert finished == [True]
    controller.finish_current()
    assert controller.current is None
    assert finished == [True, True]
    controller.finish_all()
    assert finished == [True, True]


def test_controller_modes_particles_and_off_sounds(qapp) -> None:
    controller = BoardAnimationController()
    sounds: list[str] = []
    controller.soundCue.connect(sounds.append)
    board = [None] * 64
    controller.set_mode("fast")
    fast = MoveAnimation(
        "e4",
        "d5",
        "P",
        board,
        board,
        captured_piece="p",
        captured_square="d5",
        distance=2.0,
    )
    controller.enqueue(fast)
    assert fast.duration_ms == move_duration_ms(2.0, "fast")
    assert fast.particles
    assert sounds == ["capture"]
    controller.finish_all()

    controller.set_particles_enabled(False)
    plain = MoveAnimation(
        "e4",
        "d5",
        "P",
        board,
        board,
        captured_piece="p",
        captured_square="d5",
    )
    controller.enqueue(plain)
    assert plain.particles == []
    controller.finish_all()

    controller.set_mode("off")
    sounds.clear()
    off = MoveAnimation("e2", "e4", "P", board, board)
    controller.enqueue(off)
    assert controller.current is None
    assert controller.queue_length == 0
    assert sounds == ["move"]


def test_board_animation_metadata_for_special_moves(qapp) -> None:
    widget = BoardWidget()
    widget.resize(640, 640)
    widget.set_animation_mode("normal")

    capture_before = "4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1"
    capture_after, last_move, board = _move_position(capture_before, "e4d5")
    _show_position(widget, capture_before)
    _show_position(
        widget,
        capture_after,
        uci="e4d5",
        in_check=board.in_check(),
        checkmate=board.is_checkmate(),
        animate=True,
    )
    animation = widget.animation_controller.current
    assert animation is not None
    assert animation.is_capture is True
    assert animation.captured_piece == "p"
    assert animation.captured_square == "d5"
    assert animation.particles
    assert last_move["uci"] == "e4d5"

    castle_before = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
    castle_after, _castle_move, castle_board = _move_position(castle_before, "e1g1")
    _show_position(widget, castle_before)
    _show_position(
        widget,
        castle_after,
        uci="e1g1",
        in_check=castle_board.in_check(),
        checkmate=castle_board.is_checkmate(),
        animate=True,
    )
    animation = widget.animation_controller.current
    assert animation is not None
    assert animation.is_castle is True
    assert animation.rook_from == "h1"
    assert animation.rook_to == "f1"
    assert animation.rook_piece == "R"

    ep_before = "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
    ep_after, _ep_move, ep_board = _move_position(ep_before, "e5d6")
    _show_position(widget, ep_before)
    _show_position(
        widget,
        ep_after,
        uci="e5d6",
        in_check=ep_board.in_check(),
        checkmate=ep_board.is_checkmate(),
        animate=True,
    )
    animation = widget.animation_controller.current
    assert animation is not None
    assert animation.is_en_passant is True
    assert animation.captured_piece == "p"
    assert animation.captured_square == "d5"

    promotion_before = "4k3/6P1/8/8/8/8/8/4K3 w - - 0 1"
    promotion_after, _promotion_move, promotion_board = _move_position(promotion_before, "g7g8q")
    _show_position(widget, promotion_before)
    _show_position(
        widget,
        promotion_after,
        uci="g7g8q",
        in_check=promotion_board.in_check(),
        checkmate=promotion_board.is_checkmate(),
        animate=True,
    )
    animation = widget.animation_controller.current
    assert animation is not None
    assert animation.promotion_piece == "wQ"
    assert animation.moving_piece == "P"
    animation.progress = 0.9
    assert animation.moving_piece == "wQ"

    knight_after, _knight_move, knight_board = _move_position(START_FEN, "g1f3")
    _show_position(widget, START_FEN)
    _show_position(
        widget,
        knight_after,
        uci="g1f3",
        in_check=knight_board.in_check(),
        checkmate=knight_board.is_checkmate(),
        animate=True,
    )
    animation = widget.animation_controller.current
    assert animation is not None
    assert animation.is_knight is True
    widget.finish_animations()
    widget.grab()


def test_board_sound_cues_synchronize_with_animation(qapp) -> None:
    widget = BoardWidget()
    widget.resize(640, 640)
    widget.set_animation_mode("normal")
    sounds: list[str] = []
    widget.soundCue.connect(sounds.append)

    capture_before = "4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1"
    capture_after, _last_move, capture_board = _move_position(capture_before, "e4d5")
    _show_position(widget, capture_before)
    sounds.clear()
    _show_position(
        widget,
        capture_after,
        uci="e4d5",
        in_check=capture_board.in_check(),
        checkmate=capture_board.is_checkmate(),
        animate=True,
    )
    assert sounds == ["capture"]
    widget.finish_animations()

    check_before = "4k3/8/8/8/8/8/8/4K2R w K - 0 1"
    check_after, _check_move, check_board = _move_position(check_before, "h1h8")
    _show_position(widget, check_before)
    sounds.clear()
    _show_position(
        widget,
        check_after,
        uci="h1h8",
        in_check=check_board.in_check(),
        checkmate=check_board.is_checkmate(),
        animate=True,
    )
    assert sounds == ["move"]
    controller = widget.animation_controller
    controller._on_move_value(0.6)
    assert "check" in sounds
    controller._on_move_value(0.9)
    assert sounds.count("check") == 1
    widget.finish_animations()

    mate_before = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    mate_after, _mate_move, mate_board = _move_position(mate_before, "a1a8")
    _show_position(widget, mate_before)
    sounds.clear()
    _show_position(
        widget,
        mate_after,
        uci="a1a8",
        in_check=mate_board.in_check(),
        checkmate=mate_board.is_checkmate(),
        animate=True,
    )
    controller = widget.animation_controller
    controller._on_move_value(0.9)
    assert "end" in sounds
    widget.finish_animations()


def test_board_off_mode_moves_instantly_with_sound(qapp) -> None:
    widget = BoardWidget()
    widget.resize(640, 640)
    widget.set_animation_mode("off")
    sounds: list[str] = []
    widget.soundCue.connect(sounds.append)
    after, _last_move, _board = _move_position(START_FEN, "e2e4")
    _show_position(widget, START_FEN)
    _show_position(widget, after, uci="e2e4", animate=True)
    assert widget.animation_controller.current is None
    assert widget.animation_queue_length == 0
    assert widget.fen == after
    assert widget.board == parse_fen(after)["board"]
    assert sounds == ["move"]


def test_final_board_state_matches_latest_fen_after_rapid_sequence(qapp) -> None:
    widget = BoardWidget()
    widget.resize(640, 640)
    widget.set_animation_mode("normal")
    _show_position(widget, START_FEN)
    sequence = [
        ("e2e4",),
        ("e7e5",),
        ("g1f3",),
        ("b8c6",),
        ("f1b5",),
    ]
    current_fen = START_FEN
    last_after = START_FEN
    for (uci,) in sequence:
        after, _last_move, _board = _move_position(current_fen, uci)
        _show_position(widget, after, uci=uci, animate=True)
        current_fen = after
        last_after = after
        assert widget.fen == after
        assert widget.board == parse_fen(after)["board"]
    assert widget.animation_controller.is_animating is True
    widget.grab()
    while widget.animation_controller.current is not None:
        widget.finish_current_animation()
    assert widget.animation_controller.current is None
    assert widget.fen == last_after
    assert widget.board == parse_fen(last_after)["board"]


def test_checkmate_detection_requires_explicit_legal_moves(qapp) -> None:
    widget = BoardWidget()
    widget.resize(640, 640)
    mate_before = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    mate_after, _mate_move, mate_board = _move_position(mate_before, "a1a8")
    widget.set_position(mate_before, animate=False)
    widget.set_position(
        mate_after,
        last_move={"from": "a1", "to": "a8", "uci": "a1a8"},
        in_check=mate_board.in_check(),
        animate=False,
    )
    assert widget._checkmate is False
    widget.set_position(
        mate_after,
        legal_moves=[],
        last_move={"from": "a1", "to": "a8", "uci": "a1a8"},
        in_check=mate_board.in_check(),
        animate=False,
    )
    assert widget._checkmate is True
