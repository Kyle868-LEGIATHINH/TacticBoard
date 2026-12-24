"""Evaluation graph widget drawn from review eval_graph data."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget


class EvalGraph(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setMaximumHeight(170)
        self._graph: list[dict[str, Any]] = []
        self._active_ply: int | None = None

    def set_graph(self, graph: list[dict[str, Any]] | None, active_ply: int | None = None) -> None:
        self._graph = list(graph or [])
        self._active_ply = active_ply
        self.update()

    def set_active_ply(self, ply: int | None) -> None:
        self._active_ply = ply
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.fillRect(rect, QColor("#111713"))
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1))
        painter.drawLine(QPointF(0, rect.height() / 2), QPointF(rect.width(), rect.height() / 2))
        painter.setPen(QColor("#8ea397"))
        font = QFont("Menlo", 8)
        painter.setFont(font)
        painter.drawText(QRectF(4, 3, 90, 14), int(Qt.AlignmentFlag.AlignLeft), "Trắng")
        painter.drawText(QRectF(4, rect.height() - 17, 90, 14), int(Qt.AlignmentFlag.AlignLeft), "Đen")

        if len(self._graph) < 2:
            painter.setPen(QColor("#5d7064"))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "Chưa có biểu đồ đánh giá")
            return

        points: list[QPointF] = []
        for index, point in enumerate(self._graph):
            x = (index / max(1, len(self._graph) - 1)) * (rect.width() - 8) + 4
            eval_cp = max(-1000.0, min(1000.0, float(point.get("eval") or 0)))
            y = rect.height() / 2 - (eval_cp / 1000.0) * (rect.height() / 2 - 10)
            points.append(QPointF(x, y))

        area = QPainterPath()
        area.moveTo(points[0].x(), rect.height() / 2)
        for point in points:
            area.lineTo(point)
        area.lineTo(points[-1].x(), rect.height() / 2)
        area.closeSubpath()
        gradient = QLinearGradient(0, 0, 0, rect.height())
        gradient.setColorAt(0, QColor(126, 231, 135, 70))
        gradient.setColorAt(0.5, QColor(126, 231, 135, 18))
        gradient.setColorAt(1, QColor(235, 87, 87, 70))
        painter.fillPath(area, gradient)

        line = QPainterPath()
        line.moveTo(points[0])
        for point in points[1:]:
            line.lineTo(point)
        painter.setPen(QPen(QColor("#7ee787"), 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)

        if self._active_ply is not None and 0 <= self._active_ply < len(points):
            point = points[self._active_ply]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#f2c94c"))
            painter.drawEllipse(point, 4, 4)
            painter.setPen(QPen(QColor(242, 201, 76, 110), 1))
            painter.drawLine(QPointF(point.x(), 0), QPointF(point.x(), rect.height()))


__all__ = ["EvalGraph"]
