"""Main desktop window: sidebar navigation, page stack and global shortcuts."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication,
    QAbstractSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.config import ASSETS_DIR
from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.app.sound import SoundManager
from chess_project.desktop.app.theme import build_stylesheet
from chess_project.desktop.pages.analysis_page import AnalysisPage
from chess_project.desktop.pages.community_page import CommunityPage
from chess_project.desktop.pages.learn_page import LearnPage
from chess_project.desktop.pages.play_page import PlayPage
from chess_project.desktop.pages.profile_page import ProfilePage
from chess_project.desktop.pages.puzzles_page import PuzzlesPage
from chess_project.desktop.pages.settings_page import SettingsPage
from chess_project.desktop.pages.watch_page import WatchPage
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.dialogs import AuthDialog
from chess_project.i18n import t

NAV_ITEMS: list[tuple[str, str, str]] = [
    ("play", "Chơi", "play"),
    ("puzzles", "Câu đố", "puzzles"),
    ("learn", "Học", "learn"),
    ("analysis", "Phân tích", "analysis"),
    ("watch", "Xem", "watch"),
    ("community", "Cộng đồng", "community"),
    ("profile", "Hồ sơ", "profile"),
    ("settings", "Cài đặt", "settings"),
]


def _icon_pixmap(name: str, size: int = 20) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    path = ASSETS_DIR / "icons" / f"{name}.svg"
    if path.is_file():
        renderer = QSvgRenderer(str(path))
        if renderer.isValid():
            from PyQt6.QtGui import QPainter

            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter)
            painter.end()
    return pixmap


class MainWindow(QMainWindow):
    """Top-level window coordinating shared services, pages and workers."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.notifications = NotificationBus(self)
        self.sound = SoundManager(enabled=context.settings.sound)
        self._current_page = "play"
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(4200)
        self._toast_timer.timeout.connect(self._hide_toast)
        self._shortcuts: list[QShortcut] = []
        self._shortcut_handlers: dict[str, Any] = {}

        self.setWindowTitle("Neon Chess Desktop")
        self.setWindowIcon(QIcon(_icon_pixmap("logo", 32)))
        self.resize(context.settings.window_width, context.settings.window_height)
        self.setMinimumSize(1080, 720)
        self._build_ui()
        self._wire_signals()
        self.apply_theme()
        self._refresh_account()
        self._install_shortcuts()
        self.show_page("play")

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(224)
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(12, 14, 12, 12)
        side_layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(_icon_pixmap("logo", 32))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_title = QLabel("Neon Chess")
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel("BẢN MÁY TÍNH · CỜ VUA")
        brand_sub.setObjectName("BrandSub")
        brand_text.addWidget(brand_title)
        brand_text.addWidget(brand_sub)
        brand.addWidget(logo)
        brand.addLayout(brand_text)
        brand.addStretch(1)
        side_layout.addLayout(brand)
        side_layout.addSpacing(10)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, label, icon_name in NAV_ITEMS:
            button = QPushButton(f"  {label}")
            button.setObjectName("NavItem")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setIcon(QIcon(_icon_pixmap(icon_name, 18)))
            button.setIconSize(QSize(18, 18))
            button.setMinimumHeight(42)
            button.clicked.connect(lambda _checked=False, target=key: self.show_page(target))
            self.nav_buttons[key] = button
            side_layout.addWidget(button)

        side_layout.addStretch(1)

        engine_box = QFrame()
        engine_box.setObjectName("SidebarEngine")
        engine_layout = QVBoxLayout(engine_box)
        engine_layout.setContentsMargins(10, 9, 10, 9)
        engine_layout.setSpacing(4)
        engine_title = QLabel("ENGINE MẶC ĐỊNH")
        engine_title.setObjectName("SectionTitle")
        self.side_engine_label = QLabel("")
        self.side_engine_label.setObjectName("Accent")
        self.side_engine_label.setWordWrap(True)
        engine_layout.addWidget(engine_title)
        engine_layout.addWidget(self.side_engine_label)
        side_layout.addWidget(engine_box)

        account_box = QFrame()
        account_box.setObjectName("SidebarEngine")
        account_layout = QVBoxLayout(account_box)
        account_layout.setContentsMargins(10, 9, 10, 9)
        account_layout.setSpacing(5)
        self.account_label = QLabel("Khách")
        self.account_label.setObjectName("CardTitle")
        self.account_label.setWordWrap(True)
        self.account_meta = QLabel("Chưa đăng nhập")
        self.account_meta.setObjectName("Faint")
        self.account_btn = QPushButton("Đăng nhập")
        self.account_btn.setObjectName("Primary")
        self.account_btn.clicked.connect(self._account_action)
        account_layout.addWidget(self.account_label)
        account_layout.addWidget(self.account_meta)
        account_layout.addWidget(self.account_btn)
        side_layout.addWidget(account_box)

        layout.addWidget(self.sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)

        self.topbar = QFrame()
        self.topbar.setObjectName("Topbar")
        top_layout = QHBoxLayout(self.topbar)
        top_layout.setContentsMargins(18, 8, 18, 8)
        top_layout.setSpacing(10)
        self.page_title = QLabel("Chơi")
        self.page_title.setObjectName("CardTitle")
        top_layout.addWidget(self.page_title)
        top_layout.addStretch(1)
        self.top_search = QLineEdit()
        self.top_search.setPlaceholderText("Tìm trong ứng dụng (FEN, PGN, bài học...)")
        self.top_search.setMaximumWidth(300)
        self.top_search.returnPressed.connect(self._quick_search)
        top_layout.addWidget(self.top_search)
        self.top_engine = QLabel("")
        self.top_engine.setObjectName("EngineBadge")
        top_layout.addWidget(self.top_engine)
        self.user_chip = QLabel("Khách")
        self.user_chip.setObjectName("Badge")
        top_layout.addWidget(self.user_chip)
        right.addWidget(self.topbar)

        self.toast = QLabel("")
        self.toast.setObjectName("Toast")
        self.toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.toast.setVisible(False)
        right.addWidget(self.toast)

        self.stack = QStackedWidget()
        self.play_page = PlayPage(self.context, self.notifications, self.sound)
        self.puzzles_page = PuzzlesPage(self.context, self.notifications, self.sound)
        self.learn_page = LearnPage(self.context, self.notifications)
        self.analysis_page = AnalysisPage(self.context, self.notifications, self.sound)
        self.watch_page = WatchPage(self.context, self.notifications, self.sound)
        self.community_page = CommunityPage(self.context, self.notifications)
        self.profile_page = ProfilePage(self.context, self.notifications)
        self.settings_page = SettingsPage(self.context, self.notifications)
        self.pages: dict[str, QWidget] = {
            "play": self.play_page,
            "puzzles": self.puzzles_page,
            "learn": self.learn_page,
            "analysis": self.analysis_page,
            "watch": self.watch_page,
            "community": self.community_page,
            "profile": self.profile_page,
            "settings": self.settings_page,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        right.addWidget(self.stack, 1)
        layout.addLayout(right, 1)

    def _wire_signals(self) -> None:
        self.notifications.message.connect(self.show_toast)
        self.settings_page.settingsChanged.connect(self._on_settings_changed)
        self.profile_page.accountChanged.connect(self._on_account_changed)
        self.profile_page.gameReviewRequested.connect(self._review_saved_game)
        self.profile_page.gameAnalysisRequested.connect(self._analyse_saved_game)
        self.learn_page.drillRequested.connect(self._start_drill)

    # ------------------------------------------------------------------
    # Navigation and shortcuts
    # ------------------------------------------------------------------
    def show_page(self, key: str) -> None:
        if key not in self.pages:
            return
        self._current_page = key
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        for name, button in self.nav_buttons.items():
            button.setChecked(name == key)
        labels = {item[0]: item[1] for item in NAV_ITEMS}
        self.page_title.setText(labels.get(key, "Neon Chess"))
        if key == "play":
            self.play_page.apply_settings()
        elif key == "puzzles":
            self.puzzles_page.refresh()
        elif key == "learn":
            self.learn_page.refresh()
        elif key == "analysis":
            self.analysis_page.refresh()
        elif key == "watch":
            self.watch_page.refresh()
        elif key == "community":
            self.community_page.refresh()
        elif key == "profile":
            self.profile_page.refresh()
        elif key == "settings":
            self.settings_page.refresh()

    def _install_shortcuts(self) -> None:
        bindings = [
            ("X", self._shortcut_flip),
            ("Z", self._shortcut_focus),
            ("F", self._shortcut_slam),
            ("H", self._shortcut_hint),
            ("Left", self._shortcut_previous),
            ("Right", self._shortcut_next),
            ("Home", self._shortcut_first),
            ("End", self._shortcut_last),
            ("E", self._shortcut_reaction_e),
            ("B", self._shortcut_reaction_b),
        ]
        for key, handler in bindings:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(handler)
            self._shortcuts.append(shortcut)
            self._shortcut_handlers[key] = handler
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)

    def _on_focus_changed(self, _old: Any, new: Any) -> None:
        typing = self._is_text_input(new)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(not typing)

    @staticmethod
    def _is_text_input(widget: Any) -> bool:
        if widget is None:
            return False
        return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def _typing(self) -> bool:
        return self._is_text_input(self._focused_widget())

    def _focused_widget(self) -> Any:
        focused = QApplication.focusWidget()
        if focused is not None:
            return focused
        active = QApplication.activeWindow()
        if active is not None and active.focusWidget() is not None:
            return active.focusWidget()
        return self.focusWidget()

    def _board_target(self) -> BoardWidget | None:
        if self._current_page == "play":
            return self.play_page.board
        if self._current_page == "analysis":
            return self.analysis_page.board
        if self._current_page == "puzzles":
            return self.puzzles_page.board
        return None

    def _shortcut_flip(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page.flip_board()
        elif self._current_page == "analysis":
            self.analysis_page._flip()

    def _shortcut_focus(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page.toggle_focus_mode()

    def _shortcut_slam(self) -> None:
        if self._typing():
            return
        board = self._board_target()
        if board is not None:
            board.slam()
            self.sound.play("click")

    def _shortcut_hint(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page.handle_hint_key()

    def _shortcut_previous(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page._previous_ply()
        elif self._current_page == "analysis":
            self.analysis_page._previous()
        elif self._current_page == "puzzles":
            self._puzzle_nav(-1)

    def _shortcut_next(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page._next_ply()
        elif self._current_page == "analysis":
            self.analysis_page._next()
        elif self._current_page == "puzzles":
            self._puzzle_nav(1)

    def _shortcut_first(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page._show_ply(0)
        elif self._current_page == "analysis":
            self.analysis_page._show_ply(0)

    def _shortcut_last(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page._show_ply(self.play_page._last_ply())
        elif self._current_page == "analysis":
            self.analysis_page._show_ply(len(self.analysis_page.moves_san) - 1)

    def _shortcut_reaction_e(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page.attach_reaction("👍")

    def _shortcut_reaction_b(self) -> None:
        if self._typing():
            return
        if self._current_page == "play":
            self.play_page.attach_reaction("😂")

    def _puzzle_nav(self, delta: int) -> None:
        count = self.puzzles_page.list_widget.count()
        if count <= 0:
            return
        current = self.puzzles_page.list_widget.currentRow()
        self.puzzles_page.list_widget.setCurrentRow((current + delta) % count)

    # ------------------------------------------------------------------
    # Theme, notifications, account
    # ------------------------------------------------------------------
    def apply_theme(self) -> None:
        settings = self.context.settings
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(
                build_stylesheet(dark=not settings.light_mode, accent_theme=settings.accent_theme)
            )
        for page in self.pages.values():
            apply = getattr(page, "apply_settings", None)
            if callable(apply):
                apply()
        self._refresh_engine_badges()

    def _on_settings_changed(self) -> None:
        self.apply_theme()
        self.play_page.apply_settings()
        self.settings_page.refresh()
        self._refresh_account()
        self.notifications.success(t("settings.applied"))

    def _refresh_engine_badges(self) -> None:
        engine, message, _fallback = self.context.selected_engine()
        label = self.context.engine_label(engine)
        if message:
            label = t("engine.unavailable_badge", engine=label)
        self.side_engine_label.setText(label)
        self.top_engine.setText(t("game.engine_label", engine=label))

    def show_toast(self, text: str, level: str = "info") -> None:
        self.toast.setText(text)
        self.toast.setProperty("level", level)
        self.toast.style().unpolish(self.toast)
        self.toast.style().polish(self.toast)
        self.toast.setVisible(True)
        self._toast_timer.start()

    def _hide_toast(self) -> None:
        self.toast.setVisible(False)

    def _refresh_account(self) -> None:
        user = self.context.user
        if user is None:
            self.account_label.setText("Khách")
            self.account_meta.setText("Chưa đăng nhập")
            self.account_btn.setText("Đăng nhập")
            self.user_chip.setText("Khách")
        else:
            name = user.get("display_name") or user.get("username") or "Người chơi"
            self.account_label.setText(str(name))
            self.account_meta.setText(f"Elo {user.get('elo', 1200)} · @{user.get('username')}")
            self.account_btn.setText("Đăng xuất")
            self.user_chip.setText(str(name))
        self._refresh_engine_badges()

    def _account_action(self) -> None:
        if self.context.user is not None:
            self.context.logout()
            self.notifications.info("Đã đăng xuất.")
            self._on_account_changed()
            return
        dialog = AuthDialog(self.context, self)
        if dialog.exec() == AuthDialog.DialogCode.Accepted:
            self.notifications.success("Đăng nhập thành công.")
            self._on_account_changed()

    def _on_account_changed(self) -> None:
        self._refresh_account()
        self.profile_page.refresh()
        self.community_page.refresh()
        self.play_page.apply_settings()

    def _quick_search(self) -> None:
        query = self.top_search.text().strip()
        if not query:
            return
        from chess_project.engine.board import Board

        if query.count("/") >= 5:
            try:
                Board(query)
            except ValueError:
                pass
            else:
                self.analysis_page.load_fen(query)
                self.show_page("analysis")
                self.top_search.clear()
                return
        self.analysis_page.search_edit.setText(query)
        self.show_page("analysis")
        self.analysis_page.tabs.setCurrentIndex(1)
        self.analysis_page._search_database()
        self.top_search.clear()

    # ------------------------------------------------------------------
    # Cross-page workflows
    # ------------------------------------------------------------------
    def _review_saved_game(self, game_id: int) -> None:
        self.show_page("play")
        self.play_page.load_saved_game(game_id, auto_review=True)

    def _analyse_saved_game(self, game_id: int) -> None:
        import json

        row = self.context.db.fetch_one("SELECT * FROM games WHERE id = ?", (game_id,))
        if row is None:
            self.notifications.error("Không tìm thấy ván đã lưu.")
            return
        try:
            moves = [str(item) for item in json.loads(row["moves_uci"] or "[]")]
        except Exception:
            moves = []
        self.analysis_page.load_moves(str(row["start_fen"] or ""), moves)
        self.show_page("analysis")
        self.notifications.success("Đã tải ván vào bàn phân tích.")

    def _start_drill(self, drill: dict[str, Any]) -> None:
        self.show_page("play")
        self.play_page.start_practice_drill(drill)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------
    def closeEvent(self, event: Any) -> None:  # noqa: N802
        app = QApplication.instance()
        if app is not None:
            try:
                app.focusChanged.disconnect(self._on_focus_changed)
            except (TypeError, RuntimeError):
                pass
        settings = self.context.settings
        settings.window_width = self.width()
        settings.window_height = self.height()
        try:
            self.context.save_preferences()
        except Exception:
            pass
        for page in (
            self.play_page,
            self.puzzles_page,
            self.learn_page,
            self.analysis_page,
            self.watch_page,
            self.community_page,
            self.profile_page,
            self.settings_page,
        ):
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                try:
                    shutdown()
                except Exception:
                    pass
        try:
            self.sound.close()
        except Exception:
            pass
        try:
            self.context.close()
        except Exception:
            pass
        event.accept()


__all__ = ["MainWindow", "NAV_ITEMS"]
