"""Settings page: board themes, pieces, visual mode, sound and engine choice."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.config import CONFIG_PATH, SETTINGS_FILE
from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.app.theme import BOARD_PALETTES, PIECE_SETS, THEME_OPTIONS
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.desktop.widgets.stockfish_controls import (
    StockfishStrengthWidget,
    StockfishVersionWidget,
)
from chess_project.engine.stockfish.adapter import StockfishUnavailable, add_stockfish_binary
from chess_project.i18n import t


class SettingsPage(QWidget):
    """Persistent desktop settings with live preview and theme reload."""

    settingsChanged = pyqtSignal()

    def __init__(
        self,
        context: AppContext,
        notifications: NotificationBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.notifications = notifications
        self._loading = False
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel(t("game.settings"))
        title.setObjectName("PageTitle")
        subtitle = QLabel(t("settings.subtitle"))
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        save_btn = QPushButton(t("game.save_settings"))
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self.save)
        reset_btn = QPushButton(t("game.reset_defaults"))
        reset_btn.clicked.connect(self._reset_defaults)
        header.addWidget(reset_btn)
        header.addWidget(save_btn)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_host = QWidget()
        form_outer = QVBoxLayout(form_host)
        form_outer.setContentsMargins(0, 0, 8, 0)
        form_outer.setSpacing(12)

        appearance = QFrame()
        appearance.setObjectName("Panel")
        appearance_layout = QFormLayout(appearance)
        appearance_layout.setContentsMargins(16, 14, 16, 14)
        appearance_layout.setSpacing(10)
        self.board_combo = QComboBox()
        for key, palette in BOARD_PALETTES.items():
            self.board_combo.addItem(palette.label, key)
        self.piece_combo = QComboBox()
        for key, label in PIECE_SETS.items():
            self.piece_combo.addItem(label, key)
        self.accent_combo = QComboBox()
        for key, label in THEME_OPTIONS.items():
            self.accent_combo.addItem(label, key)
        self.light_check = QCheckBox(t("game.light"))
        self.coordinates_check = QCheckBox(t("game.coordinates"))
        self.sound_check = QCheckBox(t("game.sound"))
        self.auto_promote_check = QCheckBox(t("game.auto_promote"))
        self.kids_check = QCheckBox(t("game.kids"))
        appearance_layout.addRow(t("game.board_theme"), self.board_combo)
        appearance_layout.addRow(t("game.piece_set"), self.piece_combo)
        appearance_layout.addRow(t("game.accent"), self.accent_combo)
        appearance_layout.addRow("", self.light_check)
        appearance_layout.addRow("", self.coordinates_check)
        self.animation_combo = QComboBox()
        for key, label in (
            ("off", t("animation.off")),
            ("fast", t("animation.fast")),
            ("normal", t("animation.normal")),
            ("slow", t("animation.slow")),
        ):
            self.animation_combo.addItem(label, key)
        appearance_layout.addRow(t("animation.mode"), self.animation_combo)
        self.particles_check = QCheckBox(t("animation.particles"))
        appearance_layout.addRow("", self.particles_check)
        appearance_layout.addRow("", self.sound_check)
        appearance_layout.addRow("", self.auto_promote_check)
        appearance_layout.addRow("", self.kids_check)
        form_outer.addWidget(appearance)

        engine_frame = QFrame()
        engine_frame.setObjectName("Panel")
        engine_layout = QVBoxLayout(engine_frame)
        engine_layout.setContentsMargins(16, 14, 16, 14)
        engine_layout.setSpacing(8)
        engine_title = QLabel(t("engine.section_analysis"))
        engine_title.setObjectName("SectionTitle")
        engine_layout.addWidget(engine_title)
        self.engine_selector = EngineSelector(self.context.engines, selected=self.context.default_engine)
        engine_layout.addWidget(self.engine_selector)
        self.version_widget = StockfishVersionWidget(show_add=True)
        self.version_widget.set_binaries(
            self.context.stockfish_binaries,
            selected_path=self.context.selected_stockfish_binary() or "",
        )
        self.version_widget.set_add_callback(self._add_stockfish_binary)
        engine_layout.addWidget(self.version_widget)
        self.strength_widget = StockfishStrengthWidget()
        defaults = self.context.strength_defaults()
        self.strength_widget.set_bounds(
            elo_min=int(defaults.get("elo_min") or 1320),
            elo_max=int(defaults.get("elo_max") or 3190),
        )
        engine_layout.addWidget(self.strength_widget)
        self.engine_status = QLabel("")
        self.engine_status.setObjectName("Faint")
        self.engine_status.setWordWrap(True)
        engine_layout.addWidget(self.engine_status)
        refresh_engine_btn = QPushButton(t("engine.redetect"))
        refresh_engine_btn.clicked.connect(self._redetect_engines)
        engine_layout.addWidget(refresh_engine_btn, 0, Qt.AlignmentFlag.AlignLeft)
        form_outer.addWidget(engine_frame)

        bot_frame = QFrame()
        bot_frame.setObjectName("Panel")
        bot_layout = QFormLayout(bot_frame)
        bot_layout.setContentsMargins(16, 14, 16, 14)
        bot_layout.setSpacing(8)
        self.bot_speed_combo = QComboBox()
        for key, label in (
            ("instant", t("bot.speed.instant")),
            ("fast", t("bot.speed.fast")),
            ("human", t("bot.speed.human")),
            ("slow", t("bot.speed.slow")),
        ):
            self.bot_speed_combo.addItem(label, key)
        bot_layout.addRow(t("bot.speed"), self.bot_speed_combo)
        self.bot_seed_edit = QLineEdit("")
        self.bot_seed_edit.setPlaceholderText(t("bot.seed"))
        bot_layout.addRow(t("bot.seed"), self.bot_seed_edit)
        form_outer.addWidget(bot_frame)

        info_frame = QFrame()
        info_frame.setObjectName("CardFlat")
        info_layout = QVBoxLayout(info_frame)
        info_layout.setContentsMargins(14, 12, 14, 12)
        info_layout.setSpacing(4)
        info_title = QLabel(t("settings.paths_title"))
        info_title.setObjectName("SectionTitle")
        info_layout.addWidget(info_title)
        for line in (
            t("settings.paths.settings", path=SETTINGS_FILE),
            t("settings.paths.stockfish", path=CONFIG_PATH),
            t("settings.paths.security"),
        ):
            label = QLabel(line)
            label.setWordWrap(True)
            label.setObjectName("Faint")
            info_layout.addWidget(label)
        form_outer.addWidget(info_frame)
        form_outer.addStretch(1)
        scroll.setWidget(form_host)
        body.addWidget(scroll, 3)

        preview_panel = QFrame()
        preview_panel.setObjectName("Panel")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(14, 14, 14, 14)
        preview_layout.setSpacing(8)
        preview_title = QLabel(t("settings.preview_title"))
        preview_title.setObjectName("SectionTitle")
        preview_layout.addWidget(preview_title)
        self.preview = BoardWidget()
        self.preview.setMinimumSize(320, 320)
        self.preview.set_interactive(False)
        self.preview.set_position(
            "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 4 4",
            legal_moves=[],
            animate=False,
        )
        preview_layout.addWidget(self.preview, 1)
        self.preview_caption = QLabel(t("settings.preview_hint"))
        self.preview_caption.setObjectName("Faint")
        self.preview_caption.setWordWrap(True)
        preview_layout.addWidget(self.preview_caption)
        body.addWidget(preview_panel, 2)
        root.addLayout(body, 1)

        self.board_combo.currentIndexChanged.connect(self._on_preview_changed)
        self.piece_combo.currentIndexChanged.connect(self._on_preview_changed)
        self.coordinates_check.toggled.connect(self._on_preview_changed)
        self.version_widget.versionChanged.connect(self._on_version_changed)

    def refresh(self) -> None:
        self._loading = True
        settings = self.context.settings
        self.board_combo.setCurrentIndex(max(0, self.board_combo.findData(settings.board_theme)))
        self.piece_combo.setCurrentIndex(max(0, self.piece_combo.findData(settings.piece_set)))
        self.accent_combo.setCurrentIndex(max(0, self.accent_combo.findData(settings.accent_theme)))
        self.light_check.setChecked(bool(settings.light_mode))
        self.coordinates_check.setChecked(bool(settings.show_coordinates))
        animation_mode = str(settings.animation_mode or "normal")
        if not settings.animation or animation_mode == "off":
            animation_mode = "off"
        self.animation_combo.setCurrentIndex(max(0, self.animation_combo.findData(animation_mode)))
        self.particles_check.setChecked(bool(settings.particles))
        self.sound_check.setChecked(bool(settings.sound))
        self.bot_speed_combo.setCurrentIndex(max(0, self.bot_speed_combo.findData(settings.bot_speed)))
        self.bot_seed_edit.setText("" if settings.bot_seed is None else str(settings.bot_seed))
        self.auto_promote_check.setChecked(bool(settings.auto_promote))
        self.kids_check.setChecked(bool(settings.kids_mode))
        self.engine_selector.set_engines(self.context.engines, selected=self.context.default_engine)
        desired_engine = (
            self.context.default_engine
            if str(settings.analysis_engine).lower() == "auto"
            else settings.analysis_engine
        )
        self.engine_selector.select(desired_engine)
        binaries = self.context.stockfish_binaries
        self.version_widget.set_binaries(binaries, selected_path=self.context.selected_stockfish_binary() or "")
        self._apply_strength_bounds(binaries, self.version_widget.current_path())
        self.strength_widget.set_values(self.context.strength_defaults())
        self._loading = False
        self._refresh_engine_status()
        self._apply_preview()

    def _apply_strength_bounds(self, binaries: list[dict[str, Any]], path: str = "") -> None:
        if binaries:
            target = path or self.version_widget.current_path() or self.context.selected_stockfish_binary() or ""
            info = next((item for item in binaries if str(item.get("path") or "") == target), binaries[0])
            self.strength_widget.set_bounds(
                elo_min=int(info.get("elo_min") or 1320),
                elo_max=int(info.get("elo_max") or 3190),
                skill_min=int(info.get("skill_min") if info.get("skill_min") is not None else 0),
                skill_max=int(info.get("skill_max") if info.get("skill_max") is not None else 20),
            )

    def _on_version_changed(self, path: str) -> None:
        self._apply_strength_bounds(self.context.stockfish_binaries, path)
        self.strength_widget.set_values(self.strength_widget.values())

    def _add_stockfish_binary(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(self, t("engine.add_binary"), "")
        if not selected:
            return
        try:
            info = add_stockfish_binary(self.context.config_path or CONFIG_PATH, selected)
        except (StockfishUnavailable, OSError) as exc:
            self.notifications.error(str(exc))
            return
        self.context.refresh_engines()
        self.version_widget.set_binaries(self.context.stockfish_binaries, selected_path=info.path)
        self._apply_strength_bounds(self.context.stockfish_binaries, info.path)
        self.context.settings.stockfish_binary = info.path
        self.context.settings.stockfish_version = info.display_name
        self.context.save_preferences()
        self._refresh_engine_status()
        self.notifications.success(t("engine.binary_added"))

    def _refresh_engine_status(self) -> None:
        lines = []
        for engine in self.context.engines:
            label = self.context.engine_label(engine.get("id"))
            status = (
                t("engine.available", engine=label)
                if engine.get("available")
                else t("engine.unavailable", engine=label)
            )
            source = engine.get("source") or ""
            binary = engine.get("binary") or ""
            suffix = t("engine.status_source", binary=binary, source=source) if binary else ""
            lines.append(f"{label}: {status}{suffix}")
        message = self.context.engine_message()
        if message:
            lines.append(message)
        self.engine_status.setText("\n".join(lines))

    def _redetect_engines(self) -> None:
        self.context.refresh_engines()
        previous = self.engine_selector.current_engine()
        self.engine_selector.set_engines(self.context.engines, selected=self.context.default_engine)
        self.engine_selector.select(previous)
        self.version_widget.set_binaries(
            self.context.stockfish_binaries,
            selected_path=self.context.selected_stockfish_binary() or "",
        )
        self._apply_strength_bounds(self.context.stockfish_binaries, self.version_widget.current_path())
        self._refresh_engine_status()
        self.notifications.success(t("engine.redetected"))

    def _on_preview_changed(self, *_args: Any) -> None:
        if not self._loading:
            self._apply_preview()

    def _apply_preview(self) -> None:
        self.preview.set_board_theme(str(self.board_combo.currentData() or "ocean"))
        self.preview.set_piece_set(str(self.piece_combo.currentData() or "classic"))
        self.preview.set_coordinates(self.coordinates_check.isChecked())
        palette = BOARD_PALETTES.get(str(self.board_combo.currentData() or "ocean"))
        self.preview_caption.setText(
            t(
                "settings.preview_caption",
                board=palette.label if palette else "",
                pieces=PIECE_SETS.get(str(self.piece_combo.currentData()), ""),
            )
        )

    def _reset_defaults(self) -> None:
        settings = self.context.settings
        settings.board_theme = "ocean"
        settings.piece_set = "classic"
        settings.light_mode = False
        settings.accent_theme = "neon"
        settings.sound = True
        settings.show_coordinates = True
        settings.auto_promote = False
        settings.animation = True
        settings.animation_mode = "normal"
        settings.particles = True
        settings.bot_level = 3
        settings.bot_speed = "human"
        settings.bot_seed = None
        settings.strength_mode = "full"
        settings.strength_elo = 1600
        settings.strength_skill = 10
        settings.strength_depth = None
        settings.strength_movetime_ms = None
        settings.strength_threads = 0
        settings.strength_hash_mb = 128
        settings.stockfish_binary = ""
        settings.stockfish_version = ""
        settings.kids_mode = False
        settings.analysis_engine = "auto"
        self.context.refresh_engines()
        self.refresh()
        self.notifications.info(t("settings.restored"))

    def save(self) -> None:
        settings = self.context.settings
        settings.board_theme = str(self.board_combo.currentData() or "ocean")
        settings.piece_set = str(self.piece_combo.currentData() or "classic")
        settings.accent_theme = str(self.accent_combo.currentData() or "neon")
        settings.light_mode = self.light_check.isChecked()
        settings.show_coordinates = self.coordinates_check.isChecked()
        animation_mode = str(self.animation_combo.currentData() or "normal")
        settings.animation_mode = animation_mode
        settings.animation = animation_mode != "off"
        settings.particles = self.particles_check.isChecked()
        settings.sound = self.sound_check.isChecked()
        settings.auto_promote = self.auto_promote_check.isChecked()
        settings.kids_mode = self.kids_check.isChecked()
        settings.bot_speed = str(self.bot_speed_combo.currentData() or "human")
        seed_text = self.bot_seed_edit.text().strip()
        try:
            settings.bot_seed = int(seed_text) if seed_text else None
        except ValueError:
            settings.bot_seed = None
        settings.analysis_engine = self.engine_selector.current_engine()
        settings.stockfish_binary = self.version_widget.current_path()
        settings.stockfish_version = self.version_widget.current_name()
        strength = self.strength_widget.values()
        settings.strength_mode = str(strength.get("mode") or "full")
        settings.strength_elo = int(strength.get("elo") or 1600)
        settings.strength_skill = int(strength.get("skill") or 10)
        settings.strength_depth = strength.get("depth")
        settings.strength_movetime_ms = strength.get("movetime_ms")
        settings.strength_threads = int(strength.get("threads") or 0)
        settings.strength_hash_mb = int(strength.get("hash_mb") or 128)
        self.context.save_preferences()
        self.context.refresh_engines()
        self.settingsChanged.emit()
        self.notifications.success(t("settings.saved"))

    def shutdown(self) -> None:
        return None


__all__ = ["SettingsPage"]
