"""Dialogs for new games, authentication, position editing and game over."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.widgets.board_widget import (
    CLASSIFICATION_BADGES,
    parse_fen,
    piece_url,
)
from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.desktop.widgets.stockfish_controls import (
    StockfishStrengthWidget,
    StockfishVersionWidget,
)
from chess_project.desktop.widgets.utils import piece_icon
from chess_project.engine.base import ORIGINAL_MODEL, normalize_engine_name
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.engine.pgn import game_from_uci_moves
from chess_project.i18n import t
from chess_project.services.bots import BOTS, bot_strength
from chess_project.services.game_service import TIME_CONTROLS

TIME_CHOICES: list[tuple[str, str, int, int]] = [
    ("Bullet · 1+0", "bullet", 60, 0),
    ("Blitz · 3+2", "blitz", 180, 2),
    ("Rapid · 10+5", "rapid", 600, 5),
    ("Rapid · 15+10", "rapid", 900, 10),
    ("Cờ chậm · 30+0", "daily", 1800, 0),
    ("Cờ hằng ngày · 24 giờ", "daily", 86400, 0),
    ("Tùy chỉnh", "custom", 600, 0),
]

VARIANT_LABELS = {
    "standard": "Cờ vua tiêu chuẩn",
    "chess960": "Chess960",
    "solo": "Solo (không đi cùng quân hai lần liên tiếp)",
    "king-of-the-hill": "King of the Hill (đưa Vua vào trung tâm)",
}

RESULT_LABELS = {
    "1-0": "Trắng thắng",
    "0-1": "Đen thắng",
    "1/2-1/2": "Hòa",
    "*": "Chưa kết thúc",
}

REASON_LABELS = {
    "checkmate": "Chiếu hết",
    "stalemate": "Hết nước đi (hòa)",
    "timeout": "Hết giờ",
    "resignation": "Xin thua",
    "agreement": "Hai bên đồng ý hòa",
    "claim": "Xin hòa theo luật",
    "insufficient_material": "Không đủ quân chiếu hết",
    "threefold_repetition": "Lặp lại thế cờ ba lần",
    "fifty_move": "Luật 50 nước",
    "king_of_the_hill": "Vua vào trung tâm",
    "solo_blocked": "Vi phạm luật Solo",
    "timeout_insufficient": "Hết giờ nhưng không đủ quân chiếu hết",
}


class NewGameDialog(QDialog):
    """New game dialog supporting bots, local friends and LAN."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._loading_strength = False
        self._strength_customized = False
        self.setWindowTitle(t("dialog.new_game.title"))
        self.setMinimumWidth(520)
        self._build_ui()
        self._sync_visibility()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        title = QLabel(t("dialog.new_game.title"))
        title.setObjectName("PageTitle")
        root.addWidget(title)
        subtitle = QLabel(t("dialog.new_game.subtitle"))
        subtitle.setObjectName("PageSubtitle")
        root.addWidget(subtitle)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.opponent_combo = QComboBox()
        self.opponent_combo.addItem(t("game.bot"), "bot")
        self.opponent_combo.addItem(t("game.friend"), "friend")
        self.opponent_combo.addItem(t("game.lan"), "lan")
        form.addRow(t("game.opponent"), self.opponent_combo)

        self.bot_combo = QComboBox()
        for bot in BOTS:
            self.bot_combo.addItem(f"Cấp {bot.level} · {bot.name} ({bot.elo})", bot.level)
        desired_level = int(getattr(self.context.settings, "bot_level", 3) or 3)
        level_index = self.bot_combo.findData(desired_level)
        self.bot_combo.setCurrentIndex(level_index if level_index >= 0 else 2)
        form.addRow(t("game.bot_level"), self.bot_combo)

        self.bot_style_label = QLabel("")
        self.bot_style_label.setObjectName("Faint")
        self.bot_style_label.setWordWrap(True)
        form.addRow("", self.bot_style_label)

        self.engine_selector = EngineSelector(
            self.context.engines,
            selected=self.context.default_engine,
        )
        form.addRow(t("game.engine"), self.engine_selector)

        self.version_widget = StockfishVersionWidget()
        self.version_widget.set_binaries(
            self.context.stockfish_binaries,
            selected_path=self.context.selected_stockfish_binary() or "",
        )
        form.addRow(t("engine.version"), self.version_widget)

        self.strength_widget = StockfishStrengthWidget()
        self._apply_strength_bounds()
        self._sync_bot_strength()
        form.addRow("", self.strength_widget)

        self.friend_name = QLineEdit(t("game.friend"))
        self.friend_name.setPlaceholderText(t("dialog.new_game.opponent_name"))
        form.addRow(t("dialog.new_game.opponent_name"), self.friend_name)

        self.time_combo = QComboBox()
        for label, key, initial, increment in TIME_CHOICES:
            self.time_combo.addItem(label, (key, initial, increment))
        self.time_combo.setCurrentIndex(2)
        form.addRow(t("game.time"), self.time_combo)

        self.custom_time_widget = QWidget()
        custom_layout = QHBoxLayout(self.custom_time_widget)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_minutes = QSpinBox()
        self.custom_minutes.setRange(1, 180)
        self.custom_minutes.setValue(10)
        self.custom_minutes.setSuffix(t("dialog.new_game.minutes_suffix"))
        self.custom_increment = QSpinBox()
        self.custom_increment.setRange(0, 60)
        self.custom_increment.setValue(0)
        self.custom_increment.setSuffix(t("dialog.new_game.seconds_suffix"))
        custom_layout.addWidget(QLabel(t("dialog.new_game.minutes")))
        custom_layout.addWidget(self.custom_minutes)
        custom_layout.addWidget(QLabel(t("dialog.new_game.increment")))
        custom_layout.addWidget(self.custom_increment)
        form.addRow(t("dialog.new_game.custom"), self.custom_time_widget)

        self.color_combo = QComboBox()
        self.color_combo.addItem(t("game.white"), "white")
        self.color_combo.addItem(t("game.black"), "black")
        self.color_combo.addItem(t("dialog.new_game.random"), "random")
        form.addRow(t("game.color"), self.color_combo)

        self.variant_combo = QComboBox()
        for key, label in VARIANT_LABELS.items():
            self.variant_combo.addItem(label, key)
        form.addRow(t("game.variant"), self.variant_combo)

        self.rated_check = QCheckBox(t("game.rated"))
        self.rated_check.setEnabled(self.context.user is not None)
        if self.context.user is None:
            self.rated_check.setToolTip(t("dialog.new_game.sign_in_rated"))
        form.addRow("", self.rated_check)

        self.practice_check = QCheckBox(t("game.practice"))
        self.practice_check.setToolTip(t("dialog.new_game.practice_tip"))
        form.addRow("", self.practice_check)

        self.lan_box = QFrame()
        self.lan_box.setObjectName("CardFlat")
        lan_layout = QVBoxLayout(self.lan_box)
        lan_layout.setContentsMargins(12, 12, 12, 12)
        lan_layout.setSpacing(8)
        lan_title = QLabel(t("dialog.new_game.lan_title"))
        lan_title.setObjectName("SectionTitle")
        lan_layout.addWidget(lan_title)
        lan_radio_row = QHBoxLayout()
        self.lan_host_radio = QRadioButton(t("dialog.new_game.lan_host"))
        self.lan_join_radio = QRadioButton(t("dialog.new_game.lan_join"))
        self.lan_host_radio.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.lan_host_radio)
        group.addButton(self.lan_join_radio)
        lan_radio_row.addWidget(self.lan_host_radio)
        lan_radio_row.addWidget(self.lan_join_radio)
        lan_layout.addLayout(lan_radio_row)
        lan_form = QFormLayout()
        self.lan_port = QSpinBox()
        self.lan_port.setRange(1024, 65535)
        self.lan_port.setValue(8765)
        lan_form.addRow(t("dialog.new_game.port"), self.lan_port)
        self.lan_host = QLineEdit("127.0.0.1")
        self.lan_host.setPlaceholderText(t("dialog.new_game.lan_host_placeholder"))
        lan_form.addRow(t("dialog.new_game.lan_host_label"), self.lan_host)
        lan_layout.addLayout(lan_form)
        self.lan_hint = QLabel(t("dialog.new_game.lan_hint"))
        self.lan_hint.setObjectName("Faint")
        self.lan_hint.setWordWrap(True)
        lan_layout.addWidget(self.lan_hint)
        form.addRow("", self.lan_box)

        root.addLayout(form)

        self.warning_label = QLabel("")
        self.warning_label.setObjectName("Accent")
        self.warning_label.setWordWrap(True)
        if not self.context.stockfish_available:
            message = self.context.engine_message()
            if message:
                self.warning_label.setText(message)
        root.addWidget(self.warning_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setText(t("game.start"))
            ok_button.setObjectName("Primary")
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_button is not None:
            cancel_button.setText(t("game.cancel"))
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.opponent_combo.currentIndexChanged.connect(self._sync_visibility)
        self.bot_combo.currentIndexChanged.connect(self._on_bot_changed)
        self.version_widget.versionChanged.connect(self._on_version_changed)
        self.strength_widget.strengthChanged.connect(self._on_strength_changed)
        self.engine_selector.engineChanged.connect(self._sync_visibility)
        self.time_combo.currentIndexChanged.connect(self._sync_visibility)
        self.lan_join_radio.toggled.connect(self._sync_visibility)
        self.variant_combo.currentIndexChanged.connect(self._sync_visibility)
        self._on_bot_changed()

    def _update_bot_style(self) -> None:
        level = int(self.bot_combo.currentData() or 3)
        bot = next((item for item in BOTS if item.level == level), BOTS[2])
        self.bot_style_label.setText(f"{bot.style}: {bot.description}")

    def _apply_strength_bounds(self) -> None:
        path = self.version_widget.current_path() or self.context.selected_stockfish_binary() or ""
        info = self.context.stockfish_binary_info(path) or {}
        self.strength_widget.set_bounds(
            elo_min=int(info.get("elo_min") or 1320),
            elo_max=int(info.get("elo_max") or 3190),
            skill_min=int(info.get("skill_min") if info.get("skill_min") is not None else 0),
            skill_max=int(info.get("skill_max") if info.get("skill_max") is not None else 20),
        )

    def _sync_bot_strength(self) -> None:
        level = int(self.bot_combo.currentData() or 3)
        bot = next((item for item in BOTS if item.level == level), BOTS[2])
        self._loading_strength = True
        try:
            self.strength_widget.set_values(bot_strength(bot).to_dict())
        finally:
            self._loading_strength = False
        self._strength_customized = False

    def _on_bot_changed(self, *_args: Any) -> None:
        self._update_bot_style()
        self._sync_bot_strength()

    def _on_version_changed(self, _path: str) -> None:
        self._apply_strength_bounds()
        self._loading_strength = True
        try:
            self.strength_widget.set_values(self.strength_widget.values())
        finally:
            self._loading_strength = False

    def _on_strength_changed(self, _values: dict[str, Any]) -> None:
        if not self._loading_strength:
            self._strength_customized = True

    def _sync_visibility(self) -> None:
        mode = str(self.opponent_combo.currentData() or "bot")
        self.bot_combo.setVisible(mode == "bot")
        self.bot_style_label.setVisible(mode == "bot")
        self.friend_name.setVisible(mode == "friend")
        self.lan_box.setVisible(mode == "lan")
        self.lan_host.setEnabled(mode == "lan" and self.lan_join_radio.isChecked())
        self.lan_port.setEnabled(mode == "lan")
        self.lan_hint.setVisible(mode == "lan" and self.lan_host_radio.isChecked())
        custom = self.time_combo.currentData()[0] == "custom"
        self.custom_time_widget.setVisible(custom)
        variant = str(self.variant_combo.currentData() or "standard")
        self.rated_check.setEnabled(
            self.context.user is not None and mode == "bot" and variant == "standard"
        )
        if not self.rated_check.isEnabled():
            self.rated_check.setChecked(False)
        self.practice_check.setEnabled(mode == "bot" and variant == "standard")
        if not self.practice_check.isEnabled():
            self.practice_check.setChecked(False)
        if self.practice_check.isChecked():
            self.rated_check.setChecked(False)
        show_stockfish = self.engine_selector.current_engine() == "stockfish" and mode == "bot"
        self.version_widget.setVisible(show_stockfish)
        self.strength_widget.setVisible(show_stockfish)

    def _on_accept(self) -> None:
        engine = self.engine_selector.current_engine()
        mode = str(self.opponent_combo.currentData() or "bot")
        if mode == "lan" and self.lan_join_radio.isChecked():
            host = self.lan_host.text().strip()
            if not host:
                QMessageBox.warning(self, t("dialog.new_game.missing_info"), t("dialog.new_game.lan_host_required"))
                return
        self.accept()

    def values(self) -> dict[str, Any]:
        mode = str(self.opponent_combo.currentData() or "bot")
        time_key, initial, increment = self.time_combo.currentData()
        if time_key == "custom":
            time_key = "rapid"
            initial = int(self.custom_minutes.value()) * 60
            increment = int(self.custom_increment.value())
        variant = str(self.variant_combo.currentData() or "standard")
        color = str(self.color_combo.currentData() or "white")
        if mode == "friend":
            mode_key = "local"
        elif mode == "lan":
            mode_key = "lan_host" if self.lan_host_radio.isChecked() else "lan_join"
        else:
            mode_key = "bot"
        if mode_key in {"local", "lan_host", "lan_join"} and color == "random":
            color = "white"
        return {
            "mode": "practice" if mode_key == "bot" and self.practice_check.isChecked() else mode_key,
            "bot_level": int(self.bot_combo.currentData() or 3),
            "engine": self.engine_selector.current_engine(),
            "engine_binary": self.version_widget.current_path() or self.context.selected_stockfish_binary(),
            "stockfish_version": self.version_widget.current_name(),
            "strength": self.strength_widget.values(),
            "strength_customized": self._strength_customized,
            "opponent_name": self.friend_name.text().strip() or t("game.friend"),
            "time_control": time_key,
            "initial_seconds": int(initial),
            "increment_seconds": int(increment),
            "color": color,
            "variant": variant,
            "rated": bool(self.rated_check.isChecked()),
            "lan_host": self.lan_host.text().strip() or "127.0.0.1",
            "lan_port": int(self.lan_port.value()),
        }


class GameOverDialog(QDialog):
    """Modal result dialog with a shortcut to game review."""

    def __init__(
        self,
        *,
        result: str,
        reason: str,
        white_name: str = "Trắng",
        black_name: str = "Đen",
        engine_label: str | None = None,
        accuracy: tuple[float, float] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kết thúc ván đấu")
        self.setMinimumWidth(420)
        self.review_requested = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(10)
        title = QLabel(RESULT_LABELS.get(result, "Ván đấu kết thúc"))
        title.setObjectName("PageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        reason_label = QLabel(REASON_LABELS.get(reason, reason or "Hoàn tất"))
        reason_label.setObjectName("PageSubtitle")
        reason_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(reason_label)
        names = QLabel(f"{white_name}  {result}  {black_name}")
        names.setObjectName("Mono")
        names.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(names)
        if engine_label:
            engine = QLabel(f"Bộ máy: {engine_label}")
            engine.setObjectName("Faint")
            engine.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(engine)
        if accuracy:
            acc = QLabel(
                f"Độ chính xác: Trắng {accuracy[0]:.1f}% · Đen {accuracy[1]:.1f}%"
            )
            acc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            acc.setObjectName("Accent")
            layout.addWidget(acc)

        row = QHBoxLayout()
        review_btn = QPushButton("Xem lại ván đấu")
        review_btn.setObjectName("Primary")
        close_btn = QPushButton("Đóng")
        row.addWidget(review_btn)
        row.addWidget(close_btn)
        layout.addSpacing(6)
        layout.addLayout(row)
        review_btn.clicked.connect(self._review)
        close_btn.clicked.connect(self.accept)

    def _review(self) -> None:
        self.review_requested = True
        self.accept()


class AuthDialog(QDialog):
    """Login and registration dialog backed by AccountService."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.setWindowTitle("Tài khoản Neon Chess")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)
        title = QLabel("Tài khoản")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        tabs = QTabWidget()
        tabs.addTab(self._build_login_tab(), "Đăng nhập")
        tabs.addTab(self._build_register_tab(), "Đăng ký")
        layout.addWidget(tabs)
        self.error_label = QLabel("")
        self.error_label.setObjectName("DangerText")
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)

    def _build_login_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setContentsMargins(14, 14, 14, 14)
        self.login_identifier = QLineEdit()
        self.login_identifier.setPlaceholderText("Tên đăng nhập hoặc email")
        self.login_password = QLineEdit()
        self.login_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_password.setPlaceholderText("Mật khẩu")
        form.addRow("Tài khoản", self.login_identifier)
        form.addRow("Mật khẩu", self.login_password)
        button = QPushButton("Đăng nhập")
        button.setObjectName("Primary")
        button.clicked.connect(self._login)
        form.addRow("", button)
        self.login_password.returnPressed.connect(self._login)
        return widget

    def _build_register_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setContentsMargins(14, 14, 14, 14)
        self.register_username = QLineEdit()
        self.register_username.setPlaceholderText("3-24 ký tự, chữ, số, gạch dưới")
        self.register_email = QLineEdit()
        self.register_email.setPlaceholderText("email@example.com")
        self.register_display = QLineEdit()
        self.register_display.setPlaceholderText("Tên hiển thị")
        self.register_password = QLineEdit()
        self.register_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.register_password.setPlaceholderText("Ít nhất 8 ký tự")
        form.addRow("Tên đăng nhập", self.register_username)
        form.addRow("Email", self.register_email)
        form.addRow("Tên hiển thị", self.register_display)
        form.addRow("Mật khẩu", self.register_password)
        button = QPushButton("Tạo tài khoản")
        button.setObjectName("Primary")
        button.clicked.connect(self._register)
        form.addRow("", button)
        return widget

    def _login(self) -> None:
        identifier = self.login_identifier.text().strip()
        password = self.login_password.text()
        if not identifier or not password:
            self.error_label.setText("Hãy nhập tài khoản và mật khẩu.")
            return
        user = self.context.login(identifier, password)
        if user is None:
            self.error_label.setText("Sai tài khoản hoặc mật khẩu.")
            return
        self.accept()

    def _register(self) -> None:
        username = self.register_username.text().strip()
        email = self.register_email.text().strip()
        password = self.register_password.text()
        display_name = self.register_display.text().strip() or None
        try:
            self.context.register(username, email, password, display_name)
        except Exception as exc:
            self.error_label.setText(str(exc))
            return
        self.accept()


class PositionEditorDialog(QDialog):
    """Interactive board editor that produces a validated FEN string."""

    def __init__(self, fen: str = START_FEN, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Trình chỉnh sửa thế cờ")
        self.setMinimumSize(520, 610)
        self._piece: str | None = "wP"
        self._cells: dict[str, QPushButton] = {}
        self._fen_result = START_FEN
        self._build_ui()
        self.set_fen(fen or START_FEN)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        title = QLabel("Trình chỉnh sửa thế cờ")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        hint = QLabel("Chọn quân rồi bấm vào ô để đặt; chọn Xóa để bỏ quân. Bấm chuột phải vào ô để xóa nhanh.")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        palette = QHBoxLayout()
        palette.setSpacing(4)
        self._palette_group = QButtonGroup(self)
        self._palette_group.setExclusive(True)
        for piece in ("wK", "wQ", "wR", "wB", "wN", "wP", "bK", "bQ", "bR", "bB", "bN", "bP"):
            button = QPushButton()
            button.setCheckable(True)
            button.setFixedSize(40, 40)
            button.setIcon(piece_icon(piece, "classic", 30))
            button.setIconSize(QSize(30, 30))
            button.setToolTip(piece)
            button.clicked.connect(lambda _checked=False, target=piece: self._select_piece(target))
            self._palette_group.addButton(button)
            palette.addWidget(button)
            if piece == "wP":
                button.setChecked(True)
        erase = QPushButton("Xóa")
        erase.setCheckable(True)
        erase.clicked.connect(lambda: self._select_piece(None))
        self._palette_group.addButton(erase)
        palette.addWidget(erase)
        layout.addLayout(palette)

        board_frame = QFrame()
        board_frame.setObjectName("CardFlat")
        board_layout = QGridLayout(board_frame)
        board_layout.setContentsMargins(8, 8, 8, 8)
        board_layout.setSpacing(0)
        files = "abcdefgh"
        for row in range(8):
            rank = 7 - row
            for col in range(8):
                square = f"{files[col]}{rank + 1}"
                cell = QPushButton()
                cell.setFixedSize(52, 52)
                cell.setIconSize(QSize(40, 40))
                light = (col + rank) % 2 == 1
                cell.setStyleSheet(
                    f"QPushButton {{ background: {'#edf1f6' if light else '#6f9bd1'}; "
                    "border: 0; border-radius: 0; padding: 2px; } "
                    "QPushButton:hover { border: 2px solid #7ee787; }"
                )
                cell.clicked.connect(lambda _checked=False, target=square: self._place_piece(target))
                cell.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                cell.customContextMenuRequested.connect(
                    lambda _pos, target=square: self._erase_square(target)
                )
                board_layout.addWidget(cell, row, col)
                self._cells[square] = cell
        layout.addWidget(board_frame, 0, Qt.AlignmentFlag.AlignCenter)

        options = QFormLayout()
        options.setSpacing(8)
        self.fen_edit = QLineEdit()
        self.fen_edit.setPlaceholderText("FEN đầy đủ")
        options.addRow("FEN", self.fen_edit)
        row = QHBoxLayout()
        self.side_combo = QComboBox()
        self.side_combo.addItem("Trắng đi", "w")
        self.side_combo.addItem("Đen đi", "b")
        row.addWidget(QLabel("Lượt"))
        row.addWidget(self.side_combo)
        self.castle_checks: dict[str, QCheckBox] = {}
        for key, label in (("K", "Trắng ngắn"), ("Q", "Trắng dài"), ("k", "Đen ngắn"), ("q", "Đen dài")):
            check = QCheckBox(label)
            self.castle_checks[key] = check
            row.addWidget(check)
        options.addRow("Nhập thành", row)
        extra = QHBoxLayout()
        self.ep_edit = QLineEdit("-")
        self.ep_edit.setFixedWidth(60)
        self.ep_edit.setToolTip("Ô bắt tốt qua đường, ví dụ e3 hoặc -")
        extra.addWidget(QLabel("Bắt tốt qua đường"))
        extra.addWidget(self.ep_edit)
        self.halfmove_spin = QSpinBox()
        self.halfmove_spin.setRange(0, 200)
        extra.addWidget(QLabel("Nửa nước"))
        extra.addWidget(self.halfmove_spin)
        self.fullmove_spin = QSpinBox()
        self.fullmove_spin.setRange(1, 500)
        self.fullmove_spin.setValue(1)
        extra.addWidget(QLabel("Nước"))
        extra.addWidget(self.fullmove_spin)
        options.addRow("Khác", extra)
        layout.addLayout(options)

        buttons = QHBoxLayout()
        load_btn = QPushButton("Tải FEN")
        load_btn.clicked.connect(self._load_from_fen_edit)
        clear_btn = QPushButton("Xóa bàn")
        clear_btn.clicked.connect(self._clear_board)
        start_btn = QPushButton("Thế ban đầu")
        start_btn.clicked.connect(lambda: self.set_fen(START_FEN))
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("Áp dụng")
        apply_btn.setObjectName("Primary")
        apply_btn.clicked.connect(self._apply)
        for button in (load_btn, clear_btn, start_btn):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(apply_btn)
        layout.addLayout(buttons)

        self.error_label = QLabel("")
        self.error_label.setObjectName("DangerText")
        layout.addWidget(self.error_label)

    def _select_piece(self, piece: str | None) -> None:
        self._piece = piece

    def _place_piece(self, square: str) -> None:
        if self._piece is None:
            self._erase_square(square)
            return
        board = parse_fen(self._fen_result)["board"]
        board[self._index(square)] = self._piece
        self._fen_result = self._compose_fen(board)
        self._refresh_cells()
        self.fen_edit.setText(self._fen_result)

    def _erase_square(self, square: str) -> None:
        board = parse_fen(self._fen_result)["board"]
        board[self._index(square)] = None
        self._fen_result = self._compose_fen(board)
        self._refresh_cells()
        self.fen_edit.setText(self._fen_result)

    @staticmethod
    def _index(square: str) -> int:
        return (int(square[1]) - 1) * 8 + "abcdefgh".index(square[0])

    @staticmethod
    def _fen_from_board(board: list[str | None]) -> str:
        rows: list[str] = []
        for rank in range(7, -1, -1):
            row = ""
            empty = 0
            for file_index in range(8):
                piece = board[rank * 8 + file_index]
                if piece is None:
                    empty += 1
                else:
                    if empty:
                        row += str(empty)
                        empty = 0
                    row += piece
            if empty:
                row += str(empty)
            rows.append(row)
        return "/".join(rows)

    def _compose_fen(self, board: list[str | None]) -> str:
        placement = self._fen_from_board(board)
        side = str(self.side_combo.currentData() or "w")
        castling = "".join(key for key, check in self.castle_checks.items() if check.isChecked()) or "-"
        ep = self.ep_edit.text().strip() or "-"
        return f"{placement} {side} {castling} {ep} {self.halfmove_spin.value()} {self.fullmove_spin.value()}"

    def _refresh_cells(self) -> None:
        board = parse_fen(self._fen_result)["board"]
        for square, cell in self._cells.items():
            piece = board[self._index(square)]
            cell.setIcon(piece_icon(piece, "classic", 40) if piece else self._empty_icon())

    def _empty_icon(self) -> Any:
        from PyQt6.QtGui import QIcon

        return QIcon()

    def set_fen(self, fen: str) -> None:
        try:
            board = Board(fen)
        except ValueError:
            board = Board(START_FEN)
            fen = START_FEN
        parts = board.fen().split()
        self._fen_result = board.fen()
        self.fen_edit.setText(self._fen_result)
        self.side_combo.setCurrentIndex(0 if parts[1] == "w" else 1)
        castling = parts[2] if len(parts) > 2 else "-"
        for key, check in self.castle_checks.items():
            check.setChecked(key in castling)
        self.ep_edit.setText(parts[3] if len(parts) > 3 else "-")
        self.halfmove_spin.setValue(int(parts[4]) if len(parts) > 4 else 0)
        self.fullmove_spin.setValue(int(parts[5]) if len(parts) > 5 else 1)
        self._refresh_cells()

    def _load_from_fen_edit(self) -> None:
        text = self.fen_edit.text().strip()
        try:
            board = Board(text)
        except ValueError as exc:
            self.error_label.setText(f"FEN không hợp lệ: {exc}")
            return
        self.error_label.setText("")
        self.set_fen(board.fen())

    def _clear_board(self) -> None:
        board: list[str | None] = [None] * 64
        self._fen_result = self._compose_fen(board)
        self._refresh_cells()
        self.fen_edit.setText(self._fen_result)

    def _apply(self) -> None:
        fen = self._compose_fen(parse_fen(self._fen_result)["board"])
        try:
            board = Board(fen)
        except ValueError as exc:
            self.error_label.setText(f"Thế cờ không hợp lệ: {exc}")
            return
        self._fen_result = board.fen()
        self.accept()

    def fen(self) -> str:
        return self._fen_result


class PgnImportDialog(QDialog):
    """Import PGN text or a PGN file for analysis."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nhập PGN")
        self.setMinimumSize(560, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        title = QLabel("Nhập PGN")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        hint = QLabel("Dán nội dung PGN (một hoặc nhiều ván). Ứng dụng chỉ dùng dữ liệu bạn nhập, không tự tạo ván lịch sử.")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.editor = QLineEdit()
        self.editor.setPlaceholderText("Đường dẫn tệp .pgn (tùy chọn)")
        layout.addWidget(self.editor)
        from PyQt6.QtWidgets import QPlainTextEdit

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("[Event \"...\"]\n1. e4 e5 2. Nf3 Nc6 ...")
        layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        load_btn = QPushButton("Đọc tệp")
        load_btn.clicked.connect(self._load_file)
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("Nhập")
        ok_btn.setObjectName("Primary")
        ok_btn.clicked.connect(self.accept)
        row.addWidget(load_btn)
        row.addStretch(1)
        row.addWidget(cancel_btn)
        row.addWidget(ok_btn)
        layout.addLayout(row)

    def _load_file(self) -> None:
        from pathlib import Path

        path = Path(self.editor.text().strip()).expanduser()
        if not path.is_file():
            QMessageBox.warning(self, "Không tìm thấy tệp", "Đường dẫn PGN không tồn tại.")
            return
        try:
            self.text.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            QMessageBox.warning(self, "Lỗi đọc tệp", str(exc))

    def pgn_text(self) -> str:
        return self.text.toPlainText().strip()


__all__ = [
    "NewGameDialog",
    "GameOverDialog",
    "AuthDialog",
    "PositionEditorDialog",
    "PgnImportDialog",
    "TIME_CHOICES",
    "VARIANT_LABELS",
    "RESULT_LABELS",
    "REASON_LABELS",
]
