"""Player bar with avatar, name, rating, captured pieces and clock."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from chess_project.desktop.app.config import ASSETS_DIR
from chess_project.desktop.widgets.clocks import ClockWidget
from chess_project.desktop.widgets.utils import piece_pixmap
from chess_project.i18n import t


class CapturedPiecesWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(80)
        self.setFixedHeight(30)
        self._pieces: list[str] = []
        self._piece_set = "classic"

    def set_pieces(self, pieces: list[str], piece_set: str = "classic") -> None:
        self._pieces = list(pieces or [])
        self._piece_set = piece_set
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = 23
        x = 0.0
        for piece in self._pieces:
            pixmap = piece_pixmap(piece, self._piece_set, size)
            painter.drawPixmap(int(x), 2, pixmap)
            x += size - 7
            if x > self.width() - 12:
                break


class PlayerBar(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PlayerBar")
        self.setMinimumHeight(58)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(10)

        self.avatar = QLabel()
        self.avatar.setFixedSize(38, 38)
        self.avatar.setPixmap(self._avatar_pixmap("player"))
        layout.addWidget(self.avatar)

        info = QVBoxLayout()
        info.setSpacing(0)
        self.name_label = QLabel("Người chơi")
        self.name_label.setObjectName("CardTitle")
        self.meta_label = QLabel("Elo 1200 · Trắng")
        self.meta_label.setObjectName("Faint")
        info.addWidget(self.name_label)
        info.addWidget(self.meta_label)
        layout.addLayout(info)

        self.thinking_label = QLabel("")
        self.thinking_label.setObjectName("Accent")
        self.thinking_label.setVisible(False)
        layout.addWidget(self.thinking_label)

        self.captured = CapturedPiecesWidget()
        layout.addWidget(self.captured, 1)
        self.clock = ClockWidget()
        layout.addWidget(self.clock)
        self._active = False
        self._thinking = False
        self._thinking_dots = 0
        self._thinking_timer = QTimer(self)
        self._thinking_timer.setInterval(320)
        self._thinking_timer.timeout.connect(self._tick_thinking)
        self._refresh_style()

    @staticmethod
    def _avatar_pixmap(kind: str) -> QPixmap:
        path = ASSETS_DIR / "avatars" / f"{kind}.svg"
        pixmap = QPixmap(38, 38)
        pixmap.fill(Qt.GlobalColor.transparent)
        renderer = QSvgRenderer(str(path))
        if renderer.isValid():
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter, QRectF(0, 0, 38, 38))
            painter.end()
        return pixmap

    def set_player(
        self,
        name: str,
        rating: int | str | None,
        color: str,
        *,
        is_bot: bool = False,
        avatar_kind: str | None = None,
    ) -> None:
        self.name_label.setText(str(name or "Người chơi"))
        rating_text = f"Elo {rating}" if rating not in (None, "", 0, "0") else "Không xếp hạng"
        side = "Trắng" if color == "white" else "Đen"
        self.meta_label.setText(f"{rating_text} · {side}")
        kind = avatar_kind or ("bot" if is_bot else "player")
        self.avatar.setPixmap(self._avatar_pixmap(kind))

    def set_captured(self, pieces: list[str], piece_set: str = "classic") -> None:
        self.captured.set_pieces(pieces, piece_set)

    def set_clock(self, ms: int | float, active: bool) -> None:
        self.clock.set_time(ms)
        self.clock.set_active(active)
        self.set_active(active)

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._refresh_style()

    def set_thinking(self, active: bool) -> None:
        active = bool(active)
        if active == self._thinking:
            return
        self._thinking = active
        if active:
            self._thinking_dots = 1
            self.thinking_label.setText(f"{t('bot.thinking')}{'.' * self._thinking_dots}")
            self.thinking_label.setVisible(True)
            self._thinking_timer.start()
        else:
            self._thinking_timer.stop()
            self.thinking_label.setText("")
            self.thinking_label.setVisible(False)

    def is_thinking(self) -> bool:
        return self._thinking

    def _tick_thinking(self) -> None:
        if not self._thinking:
            self._thinking_timer.stop()
            return
        self._thinking_dots = 1 if self._thinking_dots >= 3 else self._thinking_dots + 1
        self.thinking_label.setText(f"{t('bot.thinking')}{'.' * self._thinking_dots}")

    def _refresh_style(self) -> None:
        if self._active:
            self.setStyleSheet(
                "QFrame#PlayerBar { background: rgba(126,231,135,.08); "
                "border: 1px solid rgba(126,231,135,.35); border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#PlayerBar { background: #151e19; border: 1px solid #2b3a31; border-radius: 10px; }"
            )


__all__ = ["PlayerBar", "CapturedPiecesWidget"]
