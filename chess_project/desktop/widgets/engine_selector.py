"""Reusable engine selector widget shared by Play, Analysis and Review."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE, normalize_engine_name
from chess_project.i18n import t


class EngineSelector(QWidget):
    """Combo box listing the Original model and Stockfish when available."""

    engineChanged = pyqtSignal(str)

    def __init__(
        self,
        engines: list[dict[str, Any]] | None = None,
        *,
        selected: str = "stockfish",
        compact: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engines: list[dict[str, Any]] = []
        self._loading = False
        self._compact = bool(compact)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.label = QLabel(t("game.engine"))
        self.label.setObjectName("Faint")
        if not compact:
            top.addWidget(self.label)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(150)
        top.addWidget(self.combo, 1)
        layout.addLayout(top)
        self.message = QLabel("")
        self.message.setObjectName("Faint")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.set_engines(engines or [], selected=selected)
        self.combo.currentIndexChanged.connect(self._on_changed)

    def set_engines(self, engines: list[dict[str, Any]], *, selected: str | None = None) -> None:
        self._engines = list(engines)
        self._loading = True
        self.combo.clear()
        current = normalize_engine_name(selected or self.current_engine())
        available_ids: list[str] = []
        for engine in self._engines:
            engine_id = normalize_engine_name(str(engine.get("id") or engine.get("name") or ""))
            available = bool(engine.get("available", True))
            label = t("engine.original") if engine_id == ORIGINAL_MODEL else t("engine.stockfish")
            if not available:
                label = f"{label} ({t('engine.unavailable', engine=label)})"
            self.combo.addItem(label, engine_id)
            index = self.combo.count() - 1
            if not available:
                model = self.combo.model()
                item = model.item(index) if model is not None else None
                if item is not None:
                    item.setEnabled(False)
            else:
                available_ids.append(engine_id)
        if current not in available_ids:
            current = STOCKFISH_ENGINE if STOCKFISH_ENGINE in available_ids else ORIGINAL_MODEL
        index = self.combo.findData(current)
        if index >= 0:
            self.combo.setCurrentIndex(index)
        self._loading = False
        self._refresh_message()
        self.setEnabled(bool(available_ids))

    def current_engine(self) -> str:
        data = self.combo.currentData()
        return normalize_engine_name(str(data or ORIGINAL_MODEL))

    def select(self, engine: str) -> None:
        normalized = normalize_engine_name(engine)
        info = self.engine_info(normalized)
        if not bool(info.get("available", True)):
            normalized = STOCKFISH_ENGINE if self._is_available(STOCKFISH_ENGINE) else ORIGINAL_MODEL
        index = self.combo.findData(normalized)
        if index >= 0:
            self.combo.setCurrentIndex(index)

    def _is_available(self, engine: str) -> bool:
        normalized = normalize_engine_name(engine)
        for item in self._engines:
            if normalize_engine_name(str(item.get("id") or "")) == normalized:
                return bool(item.get("available", True))
        return normalized == ORIGINAL_MODEL

    def engine_info(self, engine: str | None = None) -> dict[str, Any]:
        target = normalize_engine_name(engine or self.current_engine())
        for item in self._engines:
            if normalize_engine_name(str(item.get("id") or "")) == target:
                return dict(item)
        return {"id": target, "available": target == ORIGINAL_MODEL, "message": None}

    def set_engine_enabled(self, engine: str, enabled: bool) -> None:
        index = self.combo.findData(normalize_engine_name(engine))
        if index < 0:
            return
        model = self.combo.model()
        item = model.item(index) if model is not None else None
        if item is not None:
            item.setEnabled(bool(enabled))

    def _refresh_message(self) -> None:
        info = self.engine_info(self.current_engine())
        if not info.get("available", True):
            text = str(info.get("message") or t("engine.missing_stockfish"))
            display = t("engine.missing_stockfish") if self._compact else text
            self.message.setText(display)
            self.message.setVisible(True)
            self.message.setToolTip(text)
            self.combo.setToolTip(text)
            self.setToolTip(text)
            return
        unavailable = next(
            (
                item
                for item in self._engines
                if not bool(item.get("available", True)) and item.get("message")
            ),
            None,
        )
        text = str(unavailable.get("message") or "") if unavailable else ""
        display = t("engine.missing_stockfish") if unavailable and self._compact else text
        self.message.setText(display)
        self.message.setVisible(bool(display))
        self.message.setToolTip(text)
        self.combo.setToolTip(text)
        self.setToolTip(text)

    def _on_changed(self, _index: int) -> None:
        if self._loading:
            return
        self._refresh_message()
        self.engineChanged.emit(self.current_engine())


__all__ = ["EngineSelector"]
