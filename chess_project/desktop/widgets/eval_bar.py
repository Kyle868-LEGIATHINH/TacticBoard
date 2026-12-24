"""Animated vertical evaluation bar widget."""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from chess_project.desktop.widgets.utils import eval_fraction, score_text


class EvalBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(42)
        self.setMaximumWidth(58)
        self.setMinimumHeight(220)
        self._fraction = 0.5
        self._target_fraction = 0.5
        self._score_cp: int | None = 0
        self._mate_in: int | None = None
        self._animation: QVariantAnimation | None = None

    @property
    def fraction(self) -> float:
        return self._target_fraction

    def set_score(self, score_cp: int | None, mate_in: int | None = None, *, animate: bool = True) -> None:
        self._score_cp = score_cp
        self._mate_in = mate_in
        self._target_fraction = eval_fraction(score_cp, mate_in)
        if not animate:
            self._fraction = self._target_fraction
            self.update()
            return
        if self._animation is not None:
            self._animation.stop()
        anim = QVariantAnimation(self)
        anim.setStartValue(float(self._fraction))
        anim.setEndValue(float(self._target_fraction))
        anim.setDuration(320)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self._on_value)
        self._animation = anim
        anim.start()

    def _on_value(self, value: object) -> None:
        self._fraction = float(value)
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bar = QRectF(10, 14, self.width() - 20, self.height() - 46)
        painter.setPen(QPen(QColor("#3a4b40"), 1.5))
        painter.setBrush(QColor("#1a2420"))
        painter.drawRoundedRect(bar, 6, 6)

        inner = bar.adjusted(2, 2, -2, -2)
        white_height = inner.height() * max(0.0, min(1.0, self._fraction))
        if white_height > 0:
            white_rect = QRectF(inner.left(), inner.bottom() - white_height, inner.width(), white_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#f2f6f3"))
            painter.drawRoundedRect(white_rect, 4, 4)
        black_height = inner.height() - white_height
        if black_height > 0:
            black_rect = QRectF(inner.left(), inner.top(), inner.width(), black_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1b2620"))
            painter.drawRoundedRect(black_rect, 4, 4)

        painter.setPen(QColor("#c2d2c7"))
        font = QFont("Menlo", 9)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QRectF(0, self.height() - 28, self.width(), 24),
            int(Qt.AlignmentFlag.AlignCenter),
            score_text(self._score_cp, self._mate_in),
        )


__all__ = ["EvalBar"]
