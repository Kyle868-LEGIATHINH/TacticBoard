"""Custom-painted interactive chess board widget.

The board renders our original SVG pieces, coordinates, legal-move markers,
last-move highlights, right-click arrows/highlights, suggestion arrows,
classification badges, premove markers and smooth QVariantAnimation piece
movement. All chess legality comes from engine/board.py; the widget only sends
UCI intents through Qt signals.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QMenu, QWidget

from chess_project.desktop.app.config import ASSETS_DIR
from chess_project.desktop.app.theme import BOARD_PALETTES, BoardPalette
from chess_project.desktop.widgets.board_animation import (
    BoardAnimationController,
    MoveAnimation,
    move_duration_ms,
)
from chess_project.i18n import t

FILES = "abcdefgh"
RANKS = "12345678"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

ARROW_COLORS = {
    "none": "#7ee787",
    "shift": "#f2c94c",
    "ctrl": "#4f9cf9",
    "alt": "#eb5757",
}

CLASSIFICATION_BADGES = {
    "Brilliant": ("!!", "#66e0ff"),
    "Great": ("!", "#7ee787"),
    "Best": ("★", "#8be9a0"),
    "Excellent": ("✓", "#7fb9ff"),
    "Good": ("✓", "#b9d6c0"),
    "Book": ("B", "#d3b48c"),
    "Inaccuracy": ("?!", "#f2c94c"),
    "Mistake": ("?", "#f2994a"),
    "Miss": ("✗", "#eb5757"),
    "Blunder": ("??", "#d64545"),
}


def square_to_index(square: str) -> int:
    if not square or len(square) < 2:
        return -1
    file_index = FILES.find(square[0])
    rank_index = RANKS.find(square[1])
    if file_index < 0 or rank_index < 0:
        return -1
    return rank_index * 8 + file_index


def index_to_square(index: int) -> str:
    if index < 0 or index >= 64:
        return ""
    return FILES[index % 8] + RANKS[index // 8]


def parse_fen(fen: str) -> dict[str, Any]:
    parts = str(fen or START_FEN).strip().split()
    board: list[str | None] = [None] * 64
    if len(parts) >= 1:
        rows = parts[0].split("/")
        for row_index, row in enumerate(rows[:8]):
            rank = 7 - row_index
            file_index = 0
            for char in row:
                if char.isdigit():
                    file_index += int(char)
                elif file_index < 8:
                    board[rank * 8 + file_index] = char
                    file_index += 1
    return {
        "board": board,
        "turn": "black" if len(parts) > 1 and parts[1] == "b" else "white",
        "castling": parts[2] if len(parts) > 2 else "-",
        "ep": parts[3] if len(parts) > 3 else "-",
    }


def piece_url(piece: str, piece_set: str = "classic") -> str:
    raw = str(piece or "P")
    if len(raw) == 2 and raw[0].lower() in {"w", "b"}:
        color = raw[0].lower()
        kind = raw[1].upper()
    else:
        color = "w" if raw.isupper() else "b"
        kind = raw.upper()
    set_name = "neon" if piece_set == "neon" else "classic"
    return str(ASSETS_DIR / "pieces" / set_name / f"{color}{kind}.svg")


def _move_color(kind: str) -> QColor:
    return QColor(ARROW_COLORS.get(kind, ARROW_COLORS["none"]))


def _lerp_color(start: QColor, end: QColor, amount: float) -> QColor:
    t_value = max(0.0, min(1.0, float(amount)))
    return QColor(
        int(round(start.red() + (end.red() - start.red()) * t_value)),
        int(round(start.green() + (end.green() - start.green()) * t_value)),
        int(round(start.blue() + (end.blue() - start.blue()) * t_value)),
        int(round(start.alpha() + (end.alpha() - start.alpha()) * t_value)),
    )


class BoardWidget(QWidget):
    """Interactive board widget with drag-and-drop and click-to-move."""

    moveRequested = pyqtSignal(str)
    premoveRequested = pyqtSignal(str)
    squareSelected = pyqtSignal(str)
    squareClicked = pyqtSignal(str)
    annotationsChanged = pyqtSignal()
    soundCue = pyqtSignal(str)
    animationFinished = pyqtSignal()

    def __init__(self, parent: QWidget | None = None, *, orientation: str = "white") -> None:
        super().__init__(parent)
        self.setObjectName("BoardWidget")
        self.setMinimumSize(320, 320)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._fen = START_FEN
        self._board: list[str | None] = [None] * 64
        self._turn = "white"
        self._legal_moves: list[dict[str, Any]] = []
        self._last_move: dict[str, str] | None = None
        self._selected: str | None = None
        self._hint: dict[str, Any] | None = None
        self._hint_piece: str | None = None
        self._arrows: list[dict[str, str]] = []
        self._highlights: dict[str, str] = {}
        self._classifications: dict[str, str] = {}
        self._premove: str | None = None
        self._in_check = False

        self._orientation = "black" if orientation == "black" else "white"
        self._palette: BoardPalette = BOARD_PALETTES["ocean"]
        self._piece_set = "classic"
        self._show_coordinates = True
        self._interactive = True
        self._premove_enabled = False
        self._human_color = "white"
        self._animate = True
        self._animation_mode = "normal"
        self._auto_promote = False

        self._pressed_square: str | None = None
        self._drag_piece: str | None = None
        self._drag_pos = QPointF()
        self._dragging = False
        self._right_from: str | None = None
        self._right_current: str | None = None
        self._right_color = ARROW_COLORS["none"]
        self._promotion_context: dict[str, Any] | None = None
        self._checkmate = False
        self._drag_return: dict[str, Any] | None = None
        self._drag_return_animation: QVariantAnimation | None = None

        self._anim_move: dict[str, str] | None = None
        self._anim_progress = 0.0
        self._reaction: dict[str, Any] | None = None
        self._reaction_timer = QTimer(self)
        self._reaction_timer.setSingleShot(True)
        self._reaction_timer.setInterval(1100)
        self._reaction_timer.timeout.connect(self._clear_reaction)
        self._animation: QVariantAnimation | None = None
        self._slam_progress = 0.0
        self._slam_animation: QVariantAnimation | None = None

        self._renderers: dict[str, QSvgRenderer] = {}
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(45)
        self._pulse_timer.timeout.connect(self._tick_slam)

        self._animation_controller = BoardAnimationController(self)
        self._animation_controller.updated.connect(self._on_animation_updated)
        self._animation_controller.soundCue.connect(self.soundCue.emit)
        self._animation_controller.animationFinished.connect(self.animationFinished.emit)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @property
    def fen(self) -> str:
        return self._fen

    @property
    def orientation(self) -> str:
        return self._orientation

    @property
    def board(self) -> list[str | None]:
        return list(self._board)

    @property
    def turn(self) -> str:
        return self._turn

    @property
    def selected(self) -> str | None:
        return self._selected

    def set_position(
        self,
        fen: str,
        *,
        legal_moves: list[dict[str, Any]] | None = None,
        last_move: dict[str, str] | None = None,
        in_check: bool = False,
        checkmate: bool | None = None,
        premove: str | None = None,
        animate: bool = False,
    ) -> None:
        previous_board = list(self._board)
        previous_last = self._last_move
        previous_premove = self._premove
        parsed = parse_fen(fen)
        self._fen = fen
        self._board = parsed["board"]
        self._turn = parsed["turn"]
        self._legal_moves = list(legal_moves or [])
        self._last_move = last_move
        self._in_check = bool(in_check)
        if checkmate is None:
            checkmate = bool(
                self._in_check
                and legal_moves is not None
                and len(legal_moves) == 0
                and last_move
                and last_move.get("from")
                and last_move.get("to")
            )
        self._checkmate = bool(checkmate)
        self._premove = premove
        self._selected = None
        self._promotion_context = None
        self._clear_drag_return()
        moved = bool(
            last_move
            and last_move.get("from")
            and last_move.get("to")
            and any(previous_board)
            and (
                not previous_last
                or previous_last.get("from") != last_move.get("from")
                or previous_last.get("to") != last_move.get("to")
            )
        )
        if animate and moved and last_move:
            animation = self._build_move_animation(
                previous_board,
                self._board,
                last_move,
                in_check=self._in_check,
                checkmate=self._checkmate,
            )
            skip_active = bool(previous_premove and not self._premove)
            self._animation_controller.enqueue(animation, skip_active=skip_active)
            if self._animate and self._animation_mode != "off":
                self._animation_controller.start_last_move_fade()
                if self._checkmate:
                    self._animation_controller.start_checkmate_shake()
                    self._animation_controller.start_check_pulse()
                elif self._in_check:
                    self._animation_controller.start_check_pulse()
            else:
                self._animation_controller.reset_effects()
        else:
            self._animation_controller.finish_all()
            self._animation_controller.reset_effects()
            self._anim_move = None
            self._anim_progress = 0.0
            self._animation = None
        self.update()

    def set_legal_moves(self, moves: list[dict[str, Any]]) -> None:
        self._legal_moves = list(moves or [])
        self.update()

    def set_orientation(self, orientation: str) -> None:
        self._orientation = "black" if orientation == "black" else "white"
        self.update()

    def flip(self) -> None:
        self._orientation = "black" if self._orientation == "white" else "white"
        self.update()

    def set_board_theme(self, name: str) -> None:
        self._palette = BOARD_PALETTES.get(name, BOARD_PALETTES["ocean"])
        self.update()

    def set_piece_set(self, name: str) -> None:
        self._piece_set = "neon" if name == "neon" else "classic"
        self.update()

    def set_coordinates(self, visible: bool) -> None:
        self._show_coordinates = bool(visible)
        self.update()

    def set_interactive(self, interactive: bool) -> None:
        self._interactive = bool(interactive)
        if not self._interactive:
            self._selected = None
        self.update()

    def set_premove_enabled(self, enabled: bool) -> None:
        self._premove_enabled = bool(enabled)

    def set_human_color(self, color: str) -> None:
        self._human_color = "black" if color == "black" else "white"

    def set_animation_enabled(self, enabled: bool) -> None:
        self._animate = bool(enabled)
        self._animation_controller.set_mode(self._animation_mode if self._animate else "off")
        self.update()

    def set_animation_mode(self, mode: str) -> None:
        normalized = str(mode or "normal").strip().lower()
        if normalized not in {"off", "fast", "normal", "slow"}:
            normalized = "normal"
        self._animation_mode = normalized
        self._animate = normalized != "off"
        self._animation_controller.set_mode(normalized if self._animate else "off")
        self.update()

    def set_particles_enabled(self, enabled: bool) -> None:
        self._animation_controller.set_particles_enabled(enabled)
        self.update()

    @property
    def animation_controller(self) -> BoardAnimationController:
        return self._animation_controller

    @property
    def animation_queue_length(self) -> int:
        return self._animation_controller.queue_length

    def finish_animations(self) -> None:
        self._animation_controller.finish_all()
        self._on_animation_updated()

    def finish_current_animation(self) -> None:
        self._animation_controller.finish_current()
        self._on_animation_updated()

    def set_auto_promote(self, enabled: bool) -> None:
        self._auto_promote = bool(enabled)

    def set_hint(self, hint: dict[str, Any] | None) -> None:
        self._hint = hint
        self._hint_piece = None
        self.update()

    def set_hint_piece(self, square: str | None) -> None:
        self._hint_piece = square
        self._hint = None
        self.update()

    def clear_hint(self) -> None:
        self._hint = None
        self._hint_piece = None
        self.update()

    def set_classifications(self, classifications: dict[str, str] | None) -> None:
        self._classifications = dict(classifications or {})
        self.update()

    def set_classification(self, square: str, classification: str | None) -> None:
        if square and classification:
            self._classifications[square] = classification
        else:
            self._classifications.pop(square, None)
        self.update()

    def clear_classifications(self) -> None:
        self._classifications.clear()
        self.update()

    def set_arrows(self, arrows: list[dict[str, str]] | None) -> None:
        self._arrows = [
            {
                "from": str(item.get("from", "")),
                "to": str(item.get("to", "")),
                "color": str(item.get("color") or ARROW_COLORS["none"]),
            }
            for item in (arrows or [])
            if item.get("from") and item.get("to")
        ]
        self.update()

    def clear_annotations(self) -> None:
        self._arrows.clear()
        self._highlights.clear()
        self.annotationsChanged.emit()
        self.update()

    def set_premove(self, uci: str | None) -> None:
        self._premove = uci
        self.update()

    def set_selected(self, square: str | None) -> None:
        self._selected = square
        self.update()

    def slam(self) -> None:
        """Trigger the F-key board slam effect."""
        self._slam_progress = 1.0
        if not self._pulse_timer.isActive():
            self._pulse_timer.start()

    def set_reaction(self, symbol: str, square: str | None = None) -> None:
        """Attach a short-lived emoji reaction to a square (E/B + left click)."""
        target = square if square and square_to_index(square) >= 0 else "e4"
        self._reaction = {"symbol": str(symbol or "👍")[:4], "square": target}
        self._reaction_timer.start()
        self.update()

    def _clear_reaction(self) -> None:
        self._reaction = None
        self.update()

    def _tick_slam(self) -> None:
        self._slam_progress = max(0.0, self._slam_progress - 0.12)
        if self._slam_progress <= 0.0:
            self._pulse_timer.stop()
        self.update()

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------
    def board_rect(self) -> QRectF:
        side = min(self.width(), self.height()) - 16
        side = max(80.0, float(side))
        x = (self.width() - side) / 2.0
        y = (self.height() - side) / 2.0
        return QRectF(x, y, side, side)

    def square_rect(self, square: str) -> QRectF:
        index = square_to_index(square)
        if index < 0:
            return QRectF()
        rect = self.board_rect()
        file_index = index % 8
        rank_index = index // 8
        col = file_index if self._orientation == "white" else 7 - file_index
        row = 7 - rank_index if self._orientation == "white" else rank_index
        cell = rect.width() / 8.0
        return QRectF(rect.x() + col * cell, rect.y() + row * cell, cell, cell)

    def square_at(self, point: QPointF) -> str | None:
        rect = self.board_rect()
        if not rect.contains(point):
            return None
        cell = rect.width() / 8.0
        col = int((point.x() - rect.x()) / cell)
        row = int((point.y() - rect.y()) / cell)
        col = max(0, min(7, col))
        row = max(0, min(7, row))
        if self._orientation == "white":
            file_index = col
            rank_index = 7 - row
        else:
            file_index = 7 - col
            rank_index = row
        return index_to_square(rank_index * 8 + file_index)

    def _center_for_square(self, square: str) -> QPointF:
        rect = self.square_rect(square)
        return rect.center()

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _renderer(self, piece: str) -> QSvgRenderer | None:
        path = piece_url(piece, self._piece_set)
        if path not in self._renderers:
            if not Path(path).is_file():
                return None
            self._renderers[path] = QSvgRenderer(path)
        return self._renderers[path]

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = self.board_rect()
        shake_x = 0.0
        shake_y = 0.0
        shake = self._animation_controller.shake_progress
        if shake > 0:
            strength = max(0.0, 1.0 - shake)
            shake_x = 8.0 * math.sin(shake * math.pi * 10) * strength
            shake_y = 3.5 * math.sin(shake * math.pi * 14) * strength
        if self._slam_progress > 0:
            scale = 1.0 + 0.018 * math.sin(self._slam_progress * math.pi * 6) * self._slam_progress
            offset_x = 7.0 * math.sin(self._slam_progress * math.pi * 10) * self._slam_progress
            painter.translate(rect.center())
            painter.scale(scale, scale)
            painter.translate(-rect.center() + QPointF(offset_x + shake_x, shake_y))
        elif shake_x or shake_y:
            painter.translate(shake_x, shake_y)

        rounded = QPainterPath()
        rounded.addRoundedRect(rect, 14, 14)
        painter.save()
        painter.setClipPath(rounded)
        painter.fillPath(rounded, QColor(self._palette.light))

        cell = rect.width() / 8.0
        squares = self._ordered_squares()
        for square in squares:
            srect = self.square_rect(square)
            index = square_to_index(square)
            file_index = index % 8
            rank_index = index // 8
            is_light = (file_index + rank_index) % 2 == 1
            color = QColor(self._palette.light if is_light else self._palette.dark)
            if square in self._highlights:
                color = QColor(self._highlights[square])
            if self._last_move and square in {self._last_move.get("from"), self._last_move.get("to")}:
                active = self._palette.light_active if is_light else self._palette.dark_active
                color = _lerp_color(color, QColor(active), self._animation_controller.last_move_fade)
            if self._hint and square in {self._hint.get("from"), self._hint.get("to")}:
                color = color.lighter(112)
            if self._hint_piece and square == self._hint_piece:
                color = color.lighter(112)
            if square == self._selected:
                color = QColor(self._palette.light_active if is_light else self._palette.dark_active)
            if self._premove and square in {self._premove[:2], self._premove[2:4]}:
                color = QColor("#a56de2")
            painter.fillRect(srect, color)

            if self._in_check and square == self._king_square(self._turn):
                glow = QColor("#eb5757")
                pulse = self._animation_controller.check_pulse
                alpha = 110 + int(round(105 * math.sin(math.pi * pulse))) if pulse > 0 else 125
                glow.setAlpha(max(0, min(255, alpha)))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawRoundedRect(srect.adjusted(2, 2, -2, -2), 10, 10)
            if self._hint and square == self._hint.get("from"):
                overlay = QColor("#7ee787")
                overlay.setAlpha(125)
                painter.fillRect(srect, overlay)
            if self._hint_piece and square == self._hint_piece:
                overlay = QColor("#7ee787")
                overlay.setAlpha(150)
                painter.fillRect(srect, overlay)

            if self._show_coordinates:
                self._paint_coordinate(painter, srect, square)

        self._paint_legal_markers(painter, cell)
        self._paint_pieces(painter)
        self._paint_drag_return(painter)
        self._paint_checkmate_overlay(painter, rect)
        self._paint_classifications(painter)
        self._paint_arrows(painter)
        self._paint_right_drag(painter)
        self._paint_promotion_picker(painter)
        self._paint_reaction(painter)
        self._paint_drag_ghost(painter)
        painter.restore()

        border_pen = QPen(QColor(self._palette.border), 2.0)
        painter.setPen(border_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(rounded)

    def _ordered_squares(self) -> list[str]:
        files = range(8) if self._orientation == "white" else range(7, -1, -1)
        ranks = range(7, -1, -1) if self._orientation == "white" else range(8)
        return [index_to_square(rank * 8 + file_index) for rank in ranks for file_index in files]

    def _paint_coordinate(self, painter: QPainter, rect: QRectF, square: str) -> None:
        index = square_to_index(square)
        file_index = index % 8
        rank_index = index // 8
        show_rank = (file_index == 0) if self._orientation == "white" else (file_index == 7)
        show_file = (rank_index == 0) if self._orientation == "white" else (rank_index == 7)
        is_light = (file_index + rank_index) % 2 == 1
        color = QColor("#334155") if is_light else QColor("#f1f5f9")
        painter.setPen(color)
        font = QFont("Menlo", 8)
        font.setBold(True)
        painter.setFont(font)
        margin = 4.0
        if show_rank:
            painter.drawText(
                QRectF(rect.left() + margin, rect.top() + 1, 16, 14),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                square[1],
            )
        if show_file:
            painter.drawText(
                QRectF(rect.right() - 16, rect.bottom() - 15, 13, 13),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom),
                square[0],
            )

    def _paint_legal_markers(self, painter: QPainter, cell: float) -> None:
        if not self._selected:
            return
        targets = [
            move
            for move in self._legal_moves
            if move.get("from") == self._selected and move.get("to") != self._selected
        ]
        seen: set[str] = set()
        for move in targets:
            target = str(move.get("to") or "")
            if not target or target in seen:
                continue
            seen.add(target)
            rect = self.square_rect(target)
            center = rect.center()
            occupied = bool(self._board[square_to_index(target)])
            if occupied:
                radius = cell * 0.43
                pen = QPen(QColor(20, 35, 25, 165), max(4.0, cell * 0.085))
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, radius, radius)
            else:
                dot = QColor(20, 35, 25, 105)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(dot)
                painter.drawEllipse(center, cell * 0.13, cell * 0.13)

    def _paint_pieces(self, painter: QPainter) -> None:
        animation = self._animation_controller.current
        if animation is None:
            for square in self._ordered_squares():
                if self._dragging and square == self._pressed_square:
                    continue
                if self._drag_return and square == self._drag_return.get("from"):
                    continue
                piece = self._board[square_to_index(square)]
                if not piece:
                    continue
                rect = self.square_rect(square).adjusted(3, 3, -3, -3)
                self._draw_piece(painter, piece, rect)
            return

        hidden = {animation.from_square, animation.to_square}
        if animation.is_castle and animation.rook_to:
            hidden.update({animation.rook_from, animation.rook_to})
        for square in self._ordered_squares():
            if square in hidden:
                continue
            piece = animation.after_board[square_to_index(square)]
            if not piece:
                continue
            rect = self.square_rect(square).adjusted(3, 3, -3, -3)
            self._draw_piece(painter, piece, rect)

        progress = max(0.0, min(1.0, animation.progress))
        cell = self.board_rect().width() / 8.0

        if animation.captured_piece and animation.captured_square:
            captured_progress = min(1.0, progress / 0.58)
            if captured_progress < 1.0:
                captured_rect = self.square_rect(animation.captured_square).adjusted(3, 3, -3, -3)
                scale = 1.0 - 0.42 * captured_progress
                opacity = 1.0 - captured_progress
                self._draw_piece(painter, animation.captured_piece, captured_rect, scale=scale, opacity=opacity)

        start = self.square_rect(animation.from_square).adjusted(3, 3, -3, -3)
        end = self.square_rect(animation.to_square).adjusted(3, 3, -3, -3)
        x = start.x() + (end.x() - start.x()) * progress
        y = start.y() + (end.y() - start.y()) * progress
        if animation.is_knight:
            y -= math.sin(math.pi * progress) * cell * 0.34
        moving_scale = 1.0
        if animation.promotion_piece and progress >= 0.72:
            pop = (progress - 0.72) / 0.28
            moving_scale = 1.0 + 0.12 * math.sin(math.pi * pop)
        self._draw_piece(
            painter,
            animation.moving_piece,
            QRectF(x, y, end.width(), end.height()),
            scale=moving_scale,
        )

        if animation.is_castle and animation.rook_piece and animation.rook_from and animation.rook_to:
            rook_start = self.square_rect(animation.rook_from).adjusted(3, 3, -3, -3)
            rook_end = self.square_rect(animation.rook_to).adjusted(3, 3, -3, -3)
            rook_x = rook_start.x() + (rook_end.x() - rook_start.x()) * progress
            rook_y = rook_start.y() + (rook_end.y() - rook_start.y()) * progress
            self._draw_piece(
                painter,
                animation.rook_piece,
                QRectF(rook_x, rook_y, rook_end.width(), rook_end.height()),
            )

        if animation.promotion_piece and progress >= 0.68:
            flash_progress = min(1.0, (progress - 0.68) / 0.32)
            flash_alpha = int(round(190 * math.sin(math.pi * flash_progress)))
            flash_rect = self.square_rect(animation.to_square).adjusted(-2, -2, 2, 2)
            painter.save()
            painter.setPen(QPen(QColor(255, 247, 214, max(0, flash_alpha)), 3.0))
            painter.setBrush(QColor(255, 245, 200, max(0, flash_alpha // 2)))
            painter.drawRoundedRect(flash_rect, 10, 10)
            painter.restore()

        if animation.is_capture and animation.particles and animation.captured_square:
            particle_progress = max(0.0, min(1.0, (progress - 0.12) / 0.88))
            if 0.0 < particle_progress < 1.0:
                center = self.square_rect(animation.captured_square).center()
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                for particle in animation.particles:
                    distance = cell * particle.speed * particle_progress
                    px = center.x() + math.cos(particle.angle) * distance
                    py = center.y() + math.sin(particle.angle) * distance + cell * 0.18 * particle_progress * particle_progress
                    radius = max(1.0, cell * particle.size * (1.0 - particle_progress * 0.55))
                    color = QColor(particle.color)
                    color.setAlpha(int(round(230 * (1.0 - particle_progress))))
                    painter.setBrush(color)
                    painter.drawEllipse(QPointF(px, py), radius, radius)
                painter.restore()

    @staticmethod
    def _ease_out(value: float) -> float:
        clamped = max(0.0, min(1.0, value))
        return 1.0 - (1.0 - clamped) ** 3

    def _draw_piece(
        self,
        painter: QPainter,
        piece: str,
        rect: QRectF,
        *,
        scale: float = 1.0,
        opacity: float = 1.0,
    ) -> None:
        renderer = self._renderer(piece)
        if renderer is None:
            return
        painter.save()
        if opacity < 1.0:
            painter.setOpacity(painter.opacity() * max(0.0, opacity))
        target = rect
        if abs(scale - 1.0) > 0.001:
            center = rect.center()
            width = rect.width() * scale
            height = rect.height() * scale
            target = QRectF(center.x() - width / 2.0, center.y() - height / 2.0, width, height)
        renderer.render(painter, target)
        painter.restore()

    def _paint_drag_return(self, painter: QPainter) -> None:
        state = self._drag_return
        if not state:
            return
        progress = max(0.0, min(1.0, float(state.get("progress") or 0.0)))
        start = state.get("start")
        end = state.get("end")
        if not isinstance(start, QPointF) or not isinstance(end, QPointF):
            return
        cell = self.board_rect().width() / 8.0
        x = start.x() + (end.x() - start.x()) * progress
        y = start.y() + (end.y() - start.y()) * progress
        rect = QRectF(x - cell / 2.0, y - cell / 2.0, cell, cell)
        scale = 1.04 - 0.04 * progress
        self._draw_piece(painter, str(state.get("piece") or "P"), rect.adjusted(3, 3, -3, -3), scale=scale)

    def _paint_checkmate_overlay(self, painter: QPainter, rect: QRectF) -> None:
        if not self._checkmate:
            return
        painter.save()
        painter.setPen(QPen(QColor("#eb5757"), 2.5))
        painter.setBrush(QColor(8, 12, 10, 168))
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 14, 14)
        font = QFont("Menlo", max(16, int(rect.width() * 0.055)))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#fff1f1"))
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), t("game.checkmate"))
        painter.restore()

    def _paint_classifications(self, painter: QPainter) -> None:
        for square, classification in self._classifications.items():
            if classification not in CLASSIFICATION_BADGES:
                continue
            symbol, color = CLASSIFICATION_BADGES[classification]
            rect = self.square_rect(square)
            badge_size = max(18.0, rect.width() * 0.30)
            badge = QRectF(rect.right() - badge_size - 3, rect.top() + 3, badge_size, badge_size)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(badge)
            painter.setPen(QColor("#08110b"))
            font = QFont("Menlo", max(7, int(badge_size * 0.38)))
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), symbol)

    def _paint_arrows(self, painter: QPainter) -> None:
        arrows = list(self._arrows)
        if self._hint and self._hint.get("from") and self._hint.get("to"):
            arrows.insert(0, {"from": self._hint["from"], "to": self._hint["to"], "color": "#7ee787"})
        for arrow in arrows:
            self._draw_arrow(painter, arrow["from"], arrow["to"], QColor(arrow.get("color") or ARROW_COLORS["none"]))

    def _draw_arrow(self, painter: QPainter, from_square: str, to_square: str, color: QColor) -> None:
        if from_square == to_square:
            return
        start = self._center_for_square(from_square)
        end = self._center_for_square(to_square)
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        length = math.hypot(dx, dy)
        if length < 1.0:
            return
        unit_x = dx / length
        unit_y = dy / length
        cell = self.board_rect().width() / 8.0
        start_trim = cell * 0.28
        end_trim = cell * 0.36
        p1 = QPointF(start.x() + unit_x * start_trim, start.y() + unit_y * start_trim)
        p2 = QPointF(end.x() - unit_x * end_trim, end.y() - unit_y * end_trim)
        pen = QPen(color, max(5.0, cell * 0.12), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(p1, p2)
        head_len = cell * 0.28
        head_width = cell * 0.19
        base = p2
        tip = QPointF(base.x() + unit_x * head_len, base.y() + unit_y * head_len)
        left = QPointF(base.x() - unit_y * head_width, base.y() + unit_x * head_width)
        right = QPointF(base.x() + unit_y * head_width, base.y() - unit_x * head_width)
        polygon = QPolygonF([tip, left, right])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(polygon)

    def _paint_right_drag(self, painter: QPainter) -> None:
        if not self._right_from or not self._right_current or self._right_from == self._right_current:
            return
        self._draw_arrow(painter, self._right_from, self._right_current, QColor(self._right_color))

    def _paint_promotion_picker(self, painter: QPainter) -> None:
        context = self._promotion_context
        if not context:
            return
        to_square = context["to"]
        rect = self.square_rect(to_square)
        cell = rect.width()
        color_prefix = "w" if self._turn == "white" else "b"
        for index, kind in enumerate(("q", "r", "b", "n")):
            option_rect = QRectF(rect.left(), rect.top() + index * cell * 0.85, cell * 0.8, cell * 0.8)
            painter.setPen(QPen(QColor("#7ee787"), 2))
            painter.setBrush(QColor(18, 30, 22, 235))
            painter.drawRoundedRect(option_rect, 8, 8)
            renderer = self._renderer(color_prefix + kind.upper())
            if renderer is not None:
                renderer.render(painter, option_rect.adjusted(5, 5, -5, -5))

    def _paint_drag_ghost(self, painter: QPainter) -> None:
        if not self._dragging or not self._drag_piece:
            return
        cell = self.board_rect().width() / 8.0
        rect = QRectF(self._drag_pos.x() - cell / 2, self._drag_pos.y() - cell / 2, cell, cell)
        painter.save()
        shadow = QColor(0, 0, 0, 92)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(
            QRectF(
                rect.left() + cell * 0.10,
                rect.bottom() - cell * 0.16,
                cell * 0.80,
                cell * 0.20,
            )
        )
        painter.restore()
        self._draw_piece(painter, self._drag_piece, rect.adjusted(3, 3, -3, -3), scale=1.08, opacity=0.96)

    def _paint_reaction(self, painter: QPainter) -> None:
        if not self._reaction:
            return
        rect = self.square_rect(str(self._reaction["square"]))
        bubble = QRectF(rect.right() - rect.width() * 0.66, rect.top() + 2, rect.width() * 0.62, rect.width() * 0.48)
        painter.setPen(QPen(QColor("#7ee787"), 1.5))
        painter.setBrush(QColor(15, 26, 20, 235))
        painter.drawRoundedRect(bubble, 10, 10)
        painter.setPen(QColor("#eef6f0"))
        font = QFont("Apple Color Emoji", max(12, int(rect.width() * 0.27)))
        painter.setFont(font)
        painter.drawText(bubble, int(Qt.AlignmentFlag.AlignCenter), str(self._reaction["symbol"]))

    def _king_square(self, color: str) -> str:
        target = "K" if color == "white" else "k"
        index = self._board.index(target) if target in self._board else -1
        return index_to_square(index) if index >= 0 else ""

    # ------------------------------------------------------------------
    # Animation
    # ------------------------------------------------------------------
    def _build_move_animation(
        self,
        before_board: list[str | None],
        after_board: list[str | None],
        last_move: dict[str, str],
        *,
        in_check: bool,
        checkmate: bool,
    ) -> MoveAnimation:
        from_square = str(last_move.get("from") or "")
        to_square = str(last_move.get("to") or "")
        uci = str(last_move.get("uci") or (from_square + to_square))
        from_index = square_to_index(from_square)
        to_index = square_to_index(to_square)
        piece = ""
        if 0 <= from_index < 64:
            piece = str(before_board[from_index] or "")
        if not piece and 0 <= to_index < 64:
            piece = str(after_board[to_index] or "P")
        captured_piece = before_board[to_index] if 0 <= to_index < 64 else None
        captured_square = to_square if captured_piece else None
        is_en_passant = False
        if (
            piece.lower() == "p"
            and len(from_square) == 2
            and len(to_square) == 2
            and from_square[0] != to_square[0]
            and not captured_piece
        ):
            ep_square = f"{to_square[0]}{from_square[1]}"
            ep_index = square_to_index(ep_square)
            if 0 <= ep_index < 64 and before_board[ep_index]:
                candidate = str(before_board[ep_index] or "")
                if candidate.lower() == "p":
                    captured_piece = candidate
                    captured_square = ep_square
                    is_en_passant = True

        is_castle = bool(
            piece.lower() == "k"
            and len(from_square) == 2
            and len(to_square) == 2
            and abs(ord(to_square[0]) - ord(from_square[0])) == 2
        )
        rook_from: str | None = None
        rook_to: str | None = None
        rook_piece: str | None = None
        if is_castle:
            rank = from_square[1]
            if to_square[0] > from_square[0]:
                rook_from, rook_to = f"h{rank}", f"f{rank}"
            else:
                rook_from, rook_to = f"a{rank}", f"d{rank}"
            rook_index = square_to_index(rook_from)
            if 0 <= rook_index < 64:
                rook_piece = before_board[rook_index]

        promotion_piece: str | None = None
        if len(uci) >= 5 and uci[4].lower() in "qrbn":
            color_prefix = "w" if piece.isupper() else "b"
            promotion_piece = color_prefix + uci[4].upper()
        elif piece.lower() == "p" and len(to_square) == 2 and to_square[1] in {"1", "8"} and 0 <= to_index < 64:
            promotion_piece = after_board[to_index]

        dx = (to_index % 8) - (from_index % 8) if from_index >= 0 and to_index >= 0 else 0
        dy = (to_index // 8) - (from_index // 8) if from_index >= 0 and to_index >= 0 else 0
        distance = max(1.0, math.hypot(dx, dy))
        return MoveAnimation(
            from_square=from_square,
            to_square=to_square,
            piece=piece or "P",
            before_board=list(before_board),
            after_board=list(after_board),
            captured_piece=captured_piece,
            captured_square=captured_square,
            is_castle=is_castle,
            rook_from=rook_from,
            rook_to=rook_to,
            rook_piece=rook_piece,
            is_en_passant=is_en_passant,
            promotion_piece=promotion_piece,
            is_knight=piece.lower() == "n",
            is_check=bool(in_check),
            is_checkmate=bool(checkmate),
            distance=distance,
        )

    def _start_piece_animation(self, move: dict[str, str]) -> None:
        from_square = str(move.get("from") or "")
        to_square = str(move.get("to") or "")
        if not from_square or not to_square:
            return
        before = list(self._board)
        from_index = square_to_index(from_square)
        to_index = square_to_index(to_square)
        if 0 <= to_index < 64 and 0 <= from_index < 64:
            before[from_index] = before[to_index] or "P"
            before[to_index] = None
        animation = self._build_move_animation(
            before,
            self._board,
            move,
            in_check=self._in_check,
            checkmate=self._checkmate,
        )
        self._animation_controller.enqueue(animation)
        self._on_animation_updated()

    def _on_animation_updated(self) -> None:
        animation = self._animation_controller.current
        if animation is None:
            self._anim_move = None
            self._anim_progress = 0.0
            self._animation = None
        else:
            self._anim_move = {"from": animation.from_square, "to": animation.to_square}
            self._anim_progress = animation.progress
            self._animation = self._animation_controller.move_animation
        self.update()

    def _on_animation_value(self, value: Any) -> None:
        self._anim_progress = float(value)
        self.update()

    def _on_animation_finished(self) -> None:
        self._on_animation_updated()

    def _clear_drag_return(self) -> None:
        animation = self._drag_return_animation
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
        self._drag_return_animation = None
        self._drag_return = None

    def _start_drag_return(self, from_square: str, piece: str, release_pos: QPointF) -> None:
        if not self._animate or self._animation_mode == "off" or not from_square:
            self._clear_drag_return()
            return
        self._clear_drag_return()
        self._drag_return = {
            "piece": piece,
            "from": from_square,
            "start": QPointF(release_pos),
            "end": self.square_rect(from_square).center(),
            "progress": 0.0,
        }
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(max(80, move_duration_ms(1.0, self._animation_mode)))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._on_drag_return_value)
        animation.finished.connect(self._clear_drag_return)
        self._drag_return_animation = animation
        animation.start()

    def _on_drag_return_value(self, value: Any) -> None:
        if self._drag_return is not None:
            self._drag_return["progress"] = float(value)
        self.update()

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------
    def _piece_owner_is_human(self, piece: str, allow_premove: bool) -> bool:
        white_piece = piece.isupper()
        mover_is_white = (self._human_color if allow_premove else self._turn) == "white"
        return white_piece == mover_is_white

    def _moves_from_to(self, from_square: str, to_square: str) -> list[dict[str, Any]]:
        return [
            move
            for move in self._legal_moves
            if move.get("from") == from_square and move.get("to") == to_square
        ]

    def _allow_premove(self) -> bool:
        return bool(self._premove_enabled and self._turn != self._human_color)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        square = self.square_at(event.position())
        if not square:
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._right_from = square
            self._right_current = square
            modifiers = event.modifiers()
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self._right_color = ARROW_COLORS["shift"]
            elif modifiers & Qt.KeyboardModifier.ControlModifier:
                self._right_color = ARROW_COLORS["ctrl"]
            elif modifiers & Qt.KeyboardModifier.AltModifier:
                self._right_color = ARROW_COLORS["alt"]
            else:
                self._right_color = ARROW_COLORS["none"]
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.squareClicked.emit(square)
        if self._promotion_context:
            self._handle_promotion_click(event.position())
            event.accept()
            return
        if not self._interactive:
            return
        allow_premove = self._allow_premove()
        if self._turn != self._human_color and not allow_premove:
            return
        piece = self._board[square_to_index(square)]
        if self._selected and self._moves_from_to(self._selected, square):
            self._try_move(self._selected, square)
            event.accept()
            return
        if piece and self._piece_owner_is_human(piece, allow_premove):
            self._clear_drag_return()
            self._selected = square
            self._pressed_square = square
            self._drag_piece = piece
            self._drag_pos = event.position()
            self._dragging = False
            self.squareSelected.emit(square)
            self.update()
            event.accept()
            return
        self._selected = None
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        square = self.square_at(event.position())
        if self._right_from is not None:
            self._right_current = square or self._right_from
            self.update()
            return
        if self._pressed_square and self._drag_piece:
            self._drag_pos = event.position()
            if not self._dragging:
                start = self.square_rect(self._pressed_square).center()
                if math.hypot(event.position().x() - start.x(), event.position().y() - start.y()) > 7:
                    self._dragging = True
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton and self._right_from is not None:
            target = self.square_at(event.position()) or self._right_from
            from_square = self._right_from
            color = self._right_color
            self._right_from = None
            self._right_current = None
            if target == from_square:
                if from_square in self._highlights:
                    self._highlights.pop(from_square, None)
                else:
                    self._highlights[from_square] = color
            else:
                existing = next(
                    (
                        index
                        for index, arrow in enumerate(self._arrows)
                        if arrow["from"] == from_square and arrow["to"] == target
                    ),
                    -1,
                )
                if existing >= 0:
                    self._arrows.pop(existing)
                else:
                    self._arrows.append({"from": from_square, "to": target, "color": color})
            self.annotationsChanged.emit()
            self.update()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._dragging and self._pressed_square:
            target = self.square_at(event.position())
            from_square = self._pressed_square
            piece = self._drag_piece
            self._dragging = False
            self._pressed_square = None
            self._drag_piece = None
            if target and target != from_square:
                if self._allow_premove() or self._moves_from_to(from_square, target):
                    self._try_move(from_square, target)
                elif piece:
                    self._start_drag_return(from_square, piece, event.position())
            elif piece:
                self._start_drag_return(from_square, piece, event.position())
            self.update()
            return
        self._pressed_square = None
        self._drag_piece = None
        self.update()

    def _try_move(self, from_square: str, to_square: str) -> None:
        candidates = self._moves_from_to(from_square, to_square)
        is_premove = self._allow_premove()
        if not candidates:
            if is_premove:
                self._selected = None
                self.premoveRequested.emit(from_square + to_square)
                self.update()
            return
        if len(candidates) > 1 or any(move.get("promotion") for move in candidates):
            if self._auto_promote:
                queen = next((move for move in candidates if move.get("promotion") in {"q", None}), candidates[0])
                self._selected = None
                self.update()
                if is_premove:
                    self.premoveRequested.emit(str(queen["uci"]))
                else:
                    self.moveRequested.emit(str(queen["uci"]))
                return
            self._promotion_context = {"from": from_square, "to": to_square, "candidates": candidates, "premove": is_premove}
            self.update()
            return
        move = candidates[0]
        self._selected = None
        self.update()
        self.moveRequested.emit(str(move["uci"]))

    def _handle_promotion_click(self, point: QPointF) -> None:
        context = self._promotion_context
        if not context:
            return
        rect = self.square_rect(context["to"])
        cell = rect.width()
        for index, kind in enumerate(("q", "r", "b", "n")):
            option_rect = QRectF(rect.left(), rect.top() + index * cell * 0.85, cell * 0.8, cell * 0.8)
            if option_rect.contains(point):
                self._choose_promotion(kind)
                return
        self._promotion_context = None
        self.update()

    def _choose_promotion(self, kind: str) -> None:
        context = self._promotion_context
        if not context:
            return
        self._promotion_context = None
        self._selected = None
        self.update()
        uci = context["from"] + context["to"] + kind
        if context.get("premove"):
            self.premoveRequested.emit(uci)
        else:
            self.moveRequested.emit(uci)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._selected = None
            self._promotion_context = None
            self.update()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Test helpers
    # ------------------------------------------------------------------
    def simulate_move(self, from_square: str, to_square: str) -> bool:
        """Test-friendly move attempt that bypasses synthetic mouse events."""
        if not self._interactive:
            return False
        self._try_move(from_square, to_square)
        return True

    def click_square(self, square: str) -> None:
        if self._interactive:
            self.squareClicked.emit(square)
        if not self._interactive:
            return
        if self._promotion_context:
            self._choose_promotion("q")
            return
        if self._selected and self._moves_from_to(self._selected, square):
            self._try_move(self._selected, square)
            return
        piece = self._board[square_to_index(square)]
        allow_premove = self._allow_premove()
        if piece and self._piece_owner_is_human(piece, allow_premove):
            self._selected = square
            self.squareSelected.emit(square)
            self.update()
        else:
            self._selected = None
            self.update()


__all__ = [
    "BoardWidget",
    "parse_fen",
    "piece_url",
    "square_to_index",
    "index_to_square",
    "ARROW_COLORS",
    "CLASSIFICATION_BADGES",
    "START_FEN",
]
