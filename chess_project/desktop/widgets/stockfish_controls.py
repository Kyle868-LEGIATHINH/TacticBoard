"""Reusable Stockfish version and strength controls shared by dialogs and settings."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from chess_project.engine.stockfish.adapter import DEFAULT_HASH_MB, StockfishStrength, default_threads
from chess_project.i18n import t


def estimate_elo(mode: str, value: int, elo_min: int = 1320, elo_max: int = 3190) -> int:
    """Return a human-readable estimate for the selected strength control."""
    if mode == "elo":
        return max(elo_min, min(elo_max, int(value)))
    if mode == "skill":
        low = 500
        high = 3000
        ratio = max(0.0, min(1.0, int(value) / 20.0))
        return int(round(low + (high - low) * ratio))
    return int(elo_max)


class StockfishStrengthWidget(QWidget):
    """Strength selector with mutually exclusive Elo, skill and full-strength modes."""

    strengthChanged = pyqtSignal(dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False
        self._elo_min = 1320
        self._elo_max = 3190
        self._skill_min = 0
        self._skill_max = 20
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        self._form = QFormLayout()
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setSpacing(6)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(t("engine.mode_elo"), "elo")
        self.mode_combo.addItem(t("engine.mode_skill"), "skill")
        self.mode_combo.addItem(t("engine.mode_full"), "full")
        self._form.addRow(t("engine.strength"), self.mode_combo)

        self.elo_spin = QSpinBox()
        self.elo_spin.setRange(self._elo_min, self._elo_max)
        self.elo_spin.setSingleStep(25)
        self.elo_spin.setValue(1600)
        self._form.addRow(t("engine.elo"), self.elo_spin)

        self.skill_spin = QSpinBox()
        self.skill_spin.setRange(self._skill_min, self._skill_max)
        self.skill_spin.setValue(10)
        self._form.addRow(t("engine.skill"), self.skill_spin)

        self.full_box = QWidget()
        full_form = QFormLayout(self.full_box)
        full_form.setContentsMargins(0, 0, 0, 0)
        full_form.setSpacing(6)
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 60)
        self.depth_spin.setSpecialValueText(t("engine.unlimited"))
        self.depth_spin.setValue(0)
        full_form.addRow(t("engine.depth_limit"), self.depth_spin)
        self.movetime_spin = QSpinBox()
        self.movetime_spin.setRange(0, 60000)
        self.movetime_spin.setSingleStep(100)
        self.movetime_spin.setSpecialValueText(t("engine.unlimited"))
        self.movetime_spin.setValue(0)
        full_form.addRow(t("engine.movetime_limit"), self.movetime_spin)
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 256)
        self.threads_spin.setValue(default_threads())
        full_form.addRow(t("engine.threads"), self.threads_spin)
        self.hash_spin = QSpinBox()
        self.hash_spin.setRange(1, 65536)
        self.hash_spin.setSingleStep(64)
        self.hash_spin.setValue(DEFAULT_HASH_MB)
        full_form.addRow(t("engine.hash"), self.hash_spin)
        self._form.addRow("", self.full_box)
        root.addLayout(self._form)

        self.estimate_label = QLabel("")
        self.estimate_label.setObjectName("Faint")
        root.addWidget(self.estimate_label)

        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.elo_spin.valueChanged.connect(self._emit)
        self.skill_spin.valueChanged.connect(self._emit)
        self.depth_spin.valueChanged.connect(self._emit)
        self.movetime_spin.valueChanged.connect(self._emit)
        self.threads_spin.valueChanged.connect(self._emit)
        self.hash_spin.valueChanged.connect(self._emit)
        self._sync_visibility()

    def set_bounds(self, *, elo_min: int | None = None, elo_max: int | None = None,
                   skill_min: int | None = None, skill_max: int | None = None) -> None:
        if elo_min is not None:
            self._elo_min = int(elo_min)
        if elo_max is not None:
            self._elo_max = int(elo_max)
        if self._elo_max < self._elo_min:
            self._elo_max = self._elo_min
        if skill_min is not None:
            self._skill_min = max(0, int(skill_min))
        if skill_max is not None:
            self._skill_max = max(self._skill_min, int(skill_max))
        self._loading = True
        self.elo_spin.setRange(self._elo_min, self._elo_max)
        self.skill_spin.setRange(self._skill_min, self._skill_max)
        self.elo_spin.setValue(max(self._elo_min, min(self._elo_max, self.elo_spin.value())))
        self.skill_spin.setValue(max(self._skill_min, min(self._skill_max, self.skill_spin.value())))
        self._loading = False
        self._sync_visibility()

    def set_values(self, values: dict[str, Any] | StockfishStrength | None) -> None:
        if isinstance(values, StockfishStrength):
            data = values.to_dict()
        else:
            data = dict(values or {})
        self._loading = True
        mode = str(data.get("mode") or "full").lower()
        index = self.mode_combo.findData(mode)
        if index >= 0:
            self.mode_combo.setCurrentIndex(index)
        self.elo_spin.setValue(max(self._elo_min, min(self._elo_max, int(data.get("elo") or self.elo_spin.value()))))
        self.skill_spin.setValue(max(self._skill_min, min(self._skill_max, int(data.get("skill") if data.get("skill") is not None else self.skill_spin.value()))))
        self.depth_spin.setValue(int(data.get("depth") or 0))
        self.movetime_spin.setValue(int(data.get("movetime_ms") or 0))
        self.threads_spin.setValue(max(1, int(data.get("threads") or self.threads_spin.value())))
        self.hash_spin.setValue(max(1, int(data.get("hash_mb") or self.hash_spin.value())))
        self._loading = False
        self._sync_visibility()
        self._emit()

    def values(self) -> dict[str, Any]:
        mode = str(self.mode_combo.currentData() or "full")
        strength = StockfishStrength(
            mode=mode,
            elo=int(self.elo_spin.value()),
            skill=int(self.skill_spin.value()),
            depth=int(self.depth_spin.value()) if mode == "full" and self.depth_spin.value() > 0 else None,
            movetime_ms=int(self.movetime_spin.value()) if mode == "full" and self.movetime_spin.value() > 0 else None,
            threads=int(self.threads_spin.value()),
            hash_mb=int(self.hash_spin.value()),
        )
        return strength.to_dict()

    def current_strength(self) -> StockfishStrength:
        return StockfishStrength.from_dict(self.values())

    def estimated_elo(self) -> int:
        mode = str(self.mode_combo.currentData() or "full")
        value = int(self.elo_spin.value()) if mode == "elo" else int(self.skill_spin.value())
        return estimate_elo(mode, value, self._elo_min, self._elo_max)

    def _sync_visibility(self) -> None:
        mode = str(self.mode_combo.currentData() or "full")
        self.elo_spin.setVisible(mode == "elo")
        self.skill_spin.setVisible(mode == "skill")
        self.full_box.setVisible(mode == "full")
        label = self._form.labelForField(self.elo_spin)
        if label is not None:
            label.setVisible(mode == "elo")
        skill_label = self._form.labelForField(self.skill_spin)
        if skill_label is not None:
            skill_label.setVisible(mode == "skill")
        self.estimate_label.setText(t("engine.estimated_elo", elo=self.estimated_elo()))

    def _on_mode_changed(self, _index: int) -> None:
        self._sync_visibility()
        self._emit()

    def _emit(self, *_args: Any) -> None:
        self._sync_visibility()
        if not self._loading:
            self.strengthChanged.emit(self.values())


class StockfishVersionWidget(QWidget):
    """Dropdown of discovered Stockfish binaries with an optional add button."""

    versionChanged = pyqtSignal(str)

    def __init__(self, *, show_add: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loading = False
        self._show_add = bool(show_add)
        self._add_callback: Any = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(180)
        row.addWidget(self.combo, 1)
        self.add_button = None
        if show_add:
            from PyQt6.QtWidgets import QPushButton

            self.add_button = QPushButton(t("engine.add_binary"))
            row.addWidget(self.add_button)
        root.addLayout(row)
        self.info_label = QLabel(t("engine.no_versions"))
        self.info_label.setObjectName("Faint")
        self.info_label.setWordWrap(True)
        root.addWidget(self.info_label)
        self.combo.currentIndexChanged.connect(self._on_changed)

    def set_add_callback(self, callback: Any) -> None:
        self._add_callback = callback
        if self.add_button is not None:
            self.add_button.clicked.connect(callback)

    def set_binaries(self, binaries: list[dict[str, Any]], *, selected_path: str = "") -> None:
        self._loading = True
        self.combo.clear()
        for binary in binaries:
            name = str(binary.get("name") or _basename(binary.get("path")) or "Stockfish")
            path = str(binary.get("path") or "")
            self.combo.addItem(name, path)
            index = self.combo.count() - 1
            tooltip = f"{name}\n{path}"
            self.combo.setItemData(index, tooltip, Qt.ItemDataRole.ToolTipRole)
        if binaries:
            index = self.combo.findData(selected_path) if selected_path else -1
            if index < 0:
                index = 0
            self.combo.setCurrentIndex(index)
            current = binaries[index]
            self.info_label.setText(
                f"{current.get('name') or 'Stockfish'} - {current.get('path') or ''}"
            )
        else:
            self.combo.addItem(t("engine.no_versions"), "")
            self.info_label.setText(t("engine.no_versions"))
        self.combo.setEnabled(bool(binaries))
        self._loading = False

    def current_path(self) -> str:
        return str(self.combo.currentData() or "")

    def current_name(self) -> str:
        if not self.current_path():
            return ""
        return self.combo.currentText()

    def _on_changed(self, _index: int) -> None:
        if self._loading:
            return
        path = self.current_path()
        self.info_label.setText(f"{self.current_name()} - {path}" if path else t("engine.no_versions"))
        self.versionChanged.emit(path)


def _basename(value: Any) -> str:
    return str(value or "").replace("\\", "/").rsplit("/", 1)[-1]


__all__ = ["StockfishStrengthWidget", "StockfishVersionWidget", "estimate_elo"]
