"""Two-column move list with piece icons, classification badges and review tools."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.widgets.utils import (
    classification_info,
    piece_letter_for_san,
    piece_pixmap,
)


class MoveCellButton(QPushButton):
    """A single move cell painted with a piece icon and classification badge."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MoveCellButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(30)
        self._san = ""
        self._piece = "wP"
        self._classification: str | None = None
        self._active = False
        self._piece_set = "classic"
        self._ply: int | None = None

    @property
    def ply(self) -> int | None:
        return self._ply

    def set_move(
        self,
        *,
        san: str,
        ply: int,
        piece: str,
        classification: str | None = None,
        active: bool = False,
        piece_set: str = "classic",
    ) -> None:
        self._san = str(san or "")
        self._ply = int(ply)
        self._piece = piece
        self._classification = classification
        self._active = bool(active)
        self._piece_set = piece_set
        self.setToolTip(f"Nước {ply}: {self._san}")
        self.setAccessibleName(self._san)
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active != bool(active):
            self._active = bool(active)
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(120, 30)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._active:
            painter.setPen(QPen(QColor("#7ee787"), 1.2))
            painter.setBrush(QColor(126, 231, 135, 34))
            painter.drawRoundedRect(rect, 7, 7)
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 16))
            painter.drawRoundedRect(rect, 7, 7)

        if not self._san:
            return
        pixmap = piece_pixmap(self._piece, self._piece_set, 22)
        painter.drawPixmap(7, 4, pixmap)

        symbol, color = classification_info(self._classification)
        badge_width = 28.0 if symbol else 0.0
        text_rect = QRectF(32, 0, rect.width() - 38 - badge_width, rect.height())
        painter.setPen(QColor("#eef6f0") if self._active else QColor("#c8d8cc"))
        font = QFont("JetBrains Mono", 11)
        font.setBold(self._active)
        painter.setFont(font)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self._san,
        )

        if symbol:
            badge = QRectF(rect.right() - badge_width, 5, badge_width - 4, rect.height() - 10)
            badge_color = QColor(color)
            badge_color.setAlpha(48)
            painter.setPen(QPen(QColor(color), 1.0))
            painter.setBrush(badge_color)
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(QColor(color))
            badge_font = QFont("Menlo", 8)
            badge_font.setBold(True)
            painter.setFont(badge_font)
            painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), symbol)


class MoveListWidget(QFrame):
    """Move list panel with navigation and optional game-review controls."""

    plySelected = pyqtSignal(int)
    firstRequested = pyqtSignal()
    previousRequested = pyqtSignal()
    playPauseRequested = pyqtSignal()
    nextRequested = pyqtSignal()
    lastRequested = pyqtSignal()
    bestRequested = pyqtSignal()
    followUpRequested = pyqtSignal()
    nextReviewRequested = pyqtSignal()
    momentSelected = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        self._piece_set = "classic"
        self._moves: list[dict[str, Any]] = []
        self._cells: dict[int, MoveCellButton] = {}
        self._active_ply: int = 0
        self._playing = False
        self._review_mode = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("DANH SÁCH NƯỚC ĐI")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.engine_badge = QLabel("Mô hình gốc")
        self.engine_badge.setObjectName("EngineBadge")
        header.addWidget(self.engine_badge)
        layout.addLayout(header)

        self.opening_label = QLabel("Khai cuộc: chưa xác định")
        self.opening_label.setObjectName("Faint")
        self.opening_label.setWordWrap(True)
        layout.addWidget(self.opening_label)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(170)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_host = QWidget()
        self.grid = QVBoxLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(2)
        self.grid.addStretch(1)
        self.scroll.setWidget(self.grid_host)
        layout.addWidget(self.scroll, 1)

        self.empty_label = QLabel("Chưa có nước đi. Hãy bắt đầu ván cờ hoặc nhập PGN/FEN.")
        self.empty_label.setObjectName("Faint")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        nav = QHBoxLayout()
        nav.setSpacing(4)
        self.first_btn = self._nav_button("⏮", "Nước đầu tiên (Home)")
        self.prev_btn = self._nav_button("◀", "Nước trước (←)")
        self.play_btn = self._nav_button("▶", "Tự động phát")
        self.next_btn = self._nav_button("▶|", "Nước tiếp (→)")
        self.last_btn = self._nav_button("⏭", "Nước cuối cùng (End)")
        nav.addWidget(self.first_btn)
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.play_btn)
        nav.addWidget(self.next_btn)
        nav.addWidget(self.last_btn)
        layout.addLayout(nav)

        self.first_btn.clicked.connect(self.firstRequested.emit)
        self.prev_btn.clicked.connect(self.previousRequested.emit)
        self.play_btn.clicked.connect(self.playPauseRequested.emit)
        self.next_btn.clicked.connect(self.nextRequested.emit)
        self.last_btn.clicked.connect(self.lastRequested.emit)

        self.review_box = QFrame()
        self.review_box.setObjectName("CardFlat")
        review_layout = QVBoxLayout(self.review_box)
        review_layout.setContentsMargins(10, 10, 10, 10)
        review_layout.setSpacing(8)
        review_title = QLabel("XEM LẠI VÁN ĐẤU")
        review_title.setObjectName("SectionTitle")
        review_layout.addWidget(review_title)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.best_btn = QPushButton("Hay nhất")
        self.best_btn.setObjectName("Blue")
        self.follow_btn = QPushButton("Xem tiếp")
        self.next_review_btn = QPushButton("Nước tiếp")
        actions.addWidget(self.best_btn)
        actions.addWidget(self.follow_btn)
        actions.addWidget(self.next_review_btn)
        review_layout.addLayout(actions)
        moments_title = QLabel("KHOẢNH KHẮC")
        moments_title.setObjectName("SectionTitle")
        review_layout.addWidget(moments_title)
        self.moments_scroll = QScrollArea()
        self.moments_scroll.setWidgetResizable(True)
        self.moments_scroll.setMaximumHeight(160)
        self.moments_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.moments_host = QWidget()
        self.moments_layout = QVBoxLayout(self.moments_host)
        self.moments_layout.setContentsMargins(0, 0, 4, 0)
        self.moments_layout.setSpacing(4)
        self.moments_layout.addStretch(1)
        self.moments_scroll.setWidget(self.moments_host)
        review_layout.addWidget(self.moments_scroll)
        self.review_box.setVisible(False)
        layout.addWidget(self.review_box)

        self.best_btn.clicked.connect(self.bestRequested.emit)
        self.follow_btn.clicked.connect(self.followUpRequested.emit)
        self.next_review_btn.clicked.connect(self.nextReviewRequested.emit)

    def _nav_button(self, text: str, tooltip: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("IconButton")
        button.setToolTip(tooltip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @property
    def active_ply(self) -> int:
        return self._active_ply

    def set_piece_set(self, piece_set: str) -> None:
        self._piece_set = "neon" if piece_set == "neon" else "classic"
        for ply, cell in self._cells.items():
            move = self._moves[ply - 1] if 0 < ply <= len(self._moves) else None
            if move is None:
                continue
            cell.set_move(
                san=move["san"],
                ply=ply,
                piece=self._piece_for(ply, move["san"]),
                classification=move.get("classification"),
                active=ply == self._active_ply,
                piece_set=self._piece_set,
            )

    def set_engine(self, label: str | None) -> None:
        self.engine_badge.setText(str(label or "Mô hình gốc"))

    def set_opening(self, name: str | None) -> None:
        if name:
            self.opening_label.setText(f"Khai cuộc: {name}")
        else:
            self.opening_label.setText("Khai cuộc: chưa xác định")

    def set_moves(
        self,
        moves: list[dict[str, Any]],
        *,
        active_ply: int | None = None,
        engine_label: str | None = None,
        opening: str | None = None,
    ) -> None:
        self._moves = list(moves or [])
        if engine_label is not None:
            self.set_engine(engine_label)
        if opening is not None:
            self.set_opening(opening)
        self._rebuild_cells()
        if active_ply is not None:
            self.set_active_ply(active_ply)
        else:
            self.set_active_ply(min(self._active_ply, len(self._moves)))

    def set_san_moves(
        self,
        san_moves: list[str],
        uci_moves: list[str] | None = None,
        *,
        active_ply: int | None = None,
        engine_label: str | None = None,
    ) -> None:
        moves: list[dict[str, Any]] = []
        for index, san in enumerate(san_moves):
            moves.append(
                {
                    "ply": index + 1,
                    "san": san,
                    "uci": uci_moves[index] if uci_moves and index < len(uci_moves) else "",
                    "classification": None,
                }
            )
        self.set_moves(moves, active_ply=active_ply, engine_label=engine_label)

    def set_classifications(self, classifications: list[str | None]) -> None:
        for index, move in enumerate(self._moves):
            move["classification"] = classifications[index] if index < len(classifications) else None
        for ply, cell in self._cells.items():
            if 0 < ply <= len(self._moves):
                move = self._moves[ply - 1]
                cell.set_move(
                    san=move["san"],
                    ply=ply,
                    piece=self._piece_for(ply, move["san"]),
                    classification=move.get("classification"),
                    active=ply == self._active_ply,
                    piece_set=self._piece_set,
                )

    def set_active_ply(self, ply: int) -> None:
        ply = max(0, min(len(self._moves), int(ply)))
        self._active_ply = ply
        for cell_ply, cell in self._cells.items():
            cell.set_active(cell_ply == ply)
        if ply in self._cells:
            self.scroll.ensureWidgetVisible(self._cells[ply], 0, 40)

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.play_btn.setText("⏸" if self._playing else "▶")
        self.play_btn.setToolTip("Tạm dừng" if self._playing else "Tự động phát")

    def set_review_mode(self, enabled: bool) -> None:
        self._review_mode = bool(enabled)
        self.review_box.setVisible(self._review_mode)

    def set_moments(self, moments: list[dict[str, Any]]) -> None:
        while self.moments_layout.count() > 1:
            item = self.moments_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not moments:
            empty = QLabel("Chưa có khoảnh khắc đáng chú ý.")
            empty.setObjectName("Faint")
            empty.setWordWrap(True)
            self.moments_layout.insertWidget(0, empty)
            return
        for moment in moments:
            ply = int(moment.get("ply", 0))
            label = str(moment.get("label") or f"Nước {ply}")
            classification = str(moment.get("classification") or "")
            symbol, _color = classification_info(classification)
            button = QPushButton(f"{label}  {symbol}".strip())
            button.setObjectName("MomentItem")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(str(moment.get("explanation") or ""))
            button.clicked.connect(lambda _checked=False, target=ply: self.momentSelected.emit(target))
            self.moments_layout.insertWidget(self.moments_layout.count() - 1, button)

    def clear(self) -> None:
        self.set_moves([])
        self.set_review_mode(False)
        self.set_playing(False)

    # ------------------------------------------------------------------
    # Internal rendering
    # ------------------------------------------------------------------
    def _piece_for(self, ply: int, san: str) -> str:
        color = "w" if ply % 2 == 1 else "b"
        letter = piece_letter_for_san(san)
        return f"{color}{letter}"

    def _rebuild_cells(self) -> None:
        while self.grid.count() > 1:
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cells.clear()
        self.empty_label.setVisible(not self._moves)
        rows = (len(self._moves) + 1) // 2
        for row in range(rows):
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            number = QLabel(f"{row + 1}.")
            number.setObjectName("Faint")
            number.setFixedWidth(28)
            number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row_layout.addWidget(number)
            for offset in range(2):
                move_index = row * 2 + offset
                cell = MoveCellButton()
                if move_index < len(self._moves):
                    move = self._moves[move_index]
                    ply = move_index + 1
                    cell.set_move(
                        san=str(move.get("san") or ""),
                        ply=ply,
                        piece=self._piece_for(ply, str(move.get("san") or "")),
                        classification=move.get("classification"),
                        active=ply == self._active_ply,
                        piece_set=self._piece_set,
                    )
                    cell.clicked.connect(lambda _checked=False, target=ply: self.plySelected.emit(target))
                    self._cells[ply] = cell
                else:
                    cell.setEnabled(False)
                    cell.setFixedHeight(30)
                row_layout.addWidget(cell, 1)
            self.grid.insertWidget(self.grid.count() - 1, row_widget)


__all__ = ["MoveListWidget", "MoveCellButton"]
