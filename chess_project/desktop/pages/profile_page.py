"""Profile page: authentication, ratings per engine, achievements and history."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.widgets.dialogs import AuthDialog
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE


class ProfilePage(QWidget):
    """Account profile, login/register forms, game history and trends."""

    gameReviewRequested = pyqtSignal(int)
    gameAnalysisRequested = pyqtSignal(int)
    accountChanged = pyqtSignal()

    def __init__(
        self,
        context: AppContext,
        notifications: NotificationBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.notifications = notifications
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Hồ sơ")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Tài khoản, Elo riêng theo từng engine, thành tích và lịch sử ván đấu.")
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.login_btn = QPushButton("Đăng nhập")
        self.login_btn.setObjectName("Primary")
        self.login_btn.clicked.connect(self._open_login)
        self.register_btn = QPushButton("Đăng ký")
        self.register_btn.clicked.connect(self._open_login)
        self.logout_btn = QPushButton("Đăng xuất")
        self.logout_btn.setObjectName("Danger")
        self.logout_btn.clicked.connect(self._logout)
        header.addWidget(self.login_btn)
        header.addWidget(self.register_btn)
        header.addWidget(self.logout_btn)
        root.addLayout(header)

        self.guest_box = QFrame()
        self.guest_box.setObjectName("Panel")
        guest_layout = QVBoxLayout(self.guest_box)
        guest_layout.setContentsMargins(20, 20, 20, 20)
        guest_layout.setSpacing(8)
        guest_title = QLabel("Bạn đang chơi với tư cách khách")
        guest_title.setObjectName("PageTitle")
        guest_text = QLabel(
            "Đăng nhập hoặc tạo tài khoản để lưu Elo, thành tích, tiến độ bài học, "
            "lịch sử ván đấu và tham gia cộng đồng. Mật khẩu được băm bằng Argon2."
        )
        guest_text.setWordWrap(True)
        guest_text.setObjectName("Muted")
        guest_layout.addWidget(guest_title)
        guest_layout.addWidget(guest_text)
        root.addWidget(self.guest_box)

        self.content = QWidget()
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(10)
        root.addWidget(self.content, 1)

        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.profile_card = self._card("HỒ SƠ", cards)
        self.original_card = self._card("ELO VỚI MÔ HÌNH GỐC", cards)
        self.stockfish_card = self._card("ELO VỚI STOCKFISH", cards)
        content_layout.addLayout(cards)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_history_tab(), "Lịch sử ván")
        self.tabs.addTab(self._build_achievements_tab(), "Thành tích")
        self.tabs.addTab(self._build_trends_tab(), "Xu hướng")
        content_layout.addWidget(self.tabs, 1)

    def _card(self, title: str, parent_layout: QHBoxLayout) -> QLabel:
        card = QFrame()
        card.setObjectName("Panel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        heading = QLabel(title)
        heading.setObjectName("SectionTitle")
        body = QLabel("—")
        body.setWordWrap(True)
        body.setObjectName("Mono")
        layout.addWidget(heading)
        layout.addWidget(body)
        parent_layout.addWidget(card, 1)
        return body

    def _build_history_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.history_table = QTableWidget(0, 6)
        self.history_table.setHorizontalHeaderLabels(
            ["Ngày", "Đối thủ", "Kết quả", "Thời gian", "Bộ máy", "Mã ván"]
        )
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.cellDoubleClicked.connect(self._open_history_review)
        layout.addWidget(self.history_table, 1)
        buttons = QHBoxLayout()
        review_btn = QPushButton("Xem lại ván đã chọn")
        review_btn.setObjectName("Primary")
        review_btn.clicked.connect(self._review_selected)
        analysis_btn = QPushButton("Phân tích ván đã chọn")
        analysis_btn.clicked.connect(self._analysis_selected)
        buttons.addWidget(review_btn)
        buttons.addWidget(analysis_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return widget

    def _build_achievements_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.achievements_host = QWidget()
        self.achievements_layout = QVBoxLayout(self.achievements_host)
        self.achievements_layout.setContentsMargins(0, 0, 6, 0)
        self.achievements_layout.setSpacing(8)
        self.achievements_layout.addStretch(1)
        scroll.setWidget(self.achievements_host)
        layout.addWidget(scroll, 1)
        return widget

    def _build_trends_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        self.trends_summary = QLabel("Đăng nhập để xem xu hướng từ lịch sử ván đấu.")
        self.trends_summary.setObjectName("PageTitle")
        self.trends_summary.setWordWrap(True)
        layout.addWidget(self.trends_summary)
        self.trends_detail = QLabel("")
        self.trends_detail.setObjectName("Muted")
        self.trends_detail.setWordWrap(True)
        layout.addWidget(self.trends_detail)
        layout.addStretch(1)
        return widget

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    def _open_login(self) -> None:
        dialog = AuthDialog(self.context, self)
        if dialog.exec() == AuthDialog.DialogCode.Accepted:
            self.notifications.success("Đăng nhập thành công.")
            self.refresh()
            self.accountChanged.emit()

    def _logout(self) -> None:
        self.context.logout()
        self.notifications.info("Đã đăng xuất.")
        self.refresh()
        self.accountChanged.emit()

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        user = self.context.refresh_user() if self.context.user is not None else None
        logged_in = user is not None
        self.guest_box.setVisible(not logged_in)
        self.content.setVisible(logged_in)
        self.login_btn.setVisible(not logged_in)
        self.register_btn.setVisible(not logged_in)
        self.logout_btn.setVisible(logged_in)
        if not logged_in:
            return
        ratings = user.get("ratings") or {}
        engine_ratings = user.get("engine_ratings") or {}
        original_stats = user.get("engine_stats", {}).get(ORIGINAL_MODEL, {})
        stockfish_stats = user.get("engine_stats", {}).get(STOCKFISH_ENGINE, {})
        self.profile_card.setText(
            f"{user.get('display_name')} (@{user.get('username')})\n"
            f"{user.get('email')}\n"
            f"Bullet {ratings.get('bullet', 0)} · Blitz {ratings.get('blitz', 0)} · "
            f"Rapid {ratings.get('rapid', 0)} · Daily {ratings.get('daily', 0)}\n"
            f"Tham gia: {user.get('created_at') or '—'}"
        )
        self.original_card.setText(
            f"Elo: {engine_ratings.get('original', 1200)}\n"
            f"Thắng {original_stats.get('win', 0)} · Hòa {original_stats.get('draw', 0)} · "
            f"Thua {original_stats.get('loss', 0)}"
        )
        self.stockfish_card.setText(
            f"Elo: {engine_ratings.get('stockfish', 1200)}\n"
            f"Thắng {stockfish_stats.get('win', 0)} · Hòa {stockfish_stats.get('draw', 0)} · "
            f"Thua {stockfish_stats.get('loss', 0)}"
        )
        self._load_history(int(user["id"]))
        self._load_achievements(int(user["id"]))
        self._load_trends(int(user["id"]))

    def _load_history(self, user_id: int) -> None:
        rows = self.context.db.fetch_all(
            """
            SELECT gh.game_id, gh.result, gh.opponent, gh.played_at, g.time_control, g.engine_used
            FROM game_history gh LEFT JOIN games g ON g.id = gh.game_id
            WHERE gh.user_id = ? ORDER BY gh.played_at DESC LIMIT 50
            """,
            (user_id,),
        )
        self.history_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [
                str(row["played_at"] or ""),
                str(row["opponent"] or ""),
                {"win": "Thắng", "loss": "Thua", "draw": "Hòa"}.get(str(row["result"]), str(row["result"])),
                str(row["time_control"] or ""),
                self.context.engine_label(row["engine_used"]),
                str(row["game_id"] or ""),
            ]
            for col, value in enumerate(values):
                self.history_table.setItem(index, col, QTableWidgetItem(value))

    def _load_achievements(self, user_id: int) -> None:
        from chess_project.services.community import AchievementService

        items = AchievementService(self.context.db).for_user(user_id)
        while self.achievements_layout.count() > 1:
            item = self.achievements_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for achievement in items:
            card = QFrame()
            card.setObjectName("CardFlat")
            layout = QHBoxLayout(card)
            layout.setContentsMargins(12, 10, 12, 10)
            marker = "✓" if achievement.get("unlocked") else "○"
            title = QLabel(f"{marker} {achievement.get('title')}")
            title.setObjectName("CardTitle")
            description = QLabel(str(achievement.get("description") or ""))
            description.setObjectName("Muted")
            description.setWordWrap(True)
            layout.addWidget(title)
            layout.addWidget(description, 1)
            self.achievements_layout.insertWidget(self.achievements_layout.count() - 1, card)

    def _load_trends(self, user_id: int) -> None:
        try:
            trends = self.context.analysis.trends(user_id)
        except Exception as exc:
            self.trends_summary.setText(f"Không tải được xu hướng: {exc}")
            return
        self.trends_summary.setText(
            f"{trends.get('games', 0)} ván · {trends.get('wins', 0)} thắng · "
            f"{trends.get('draws', 0)} hòa · {trends.get('losses', 0)} thua · "
            f"Tỷ lệ thắng {trends.get('win_rate', 0)}%"
        )
        engine_lines = []
        for engine_id, bucket in (trends.get("by_engine") or {}).items():
            engine_lines.append(
                f"{self.context.engine_label(engine_id)}: {bucket.get('games', 0)} ván "
                f"({bucket.get('win', 0)}T/{bucket.get('draw', 0)}H/{bucket.get('loss', 0)}B)"
            )
        tc_lines = []
        for tc, bucket in (trends.get("by_time_control") or {}).items():
            tc_lines.append(
                f"{tc}: {bucket.get('games', 0)} ván ({bucket.get('win', 0)}T/{bucket.get('draw', 0)}H/{bucket.get('loss', 0)}B)"
            )
        classifications = trends.get("move_classifications") or {}
        class_lines = [f"{key}: {value}" for key, value in sorted(classifications.items())]
        self.trends_detail.setText(
            "Theo engine đối thủ:\n"
            + ("\n".join(engine_lines) if engine_lines else "Chưa có dữ liệu.")
            + "\n\nTheo thời gian:\n"
            + ("\n".join(tc_lines) if tc_lines else "Chưa có dữ liệu.")
            + "\n\nPhân loại nước đi đã xem lại:\n"
            + (", ".join(class_lines) if class_lines else "Chưa có dữ liệu xem lại.")
        )

    def _selected_game_id(self) -> int | None:
        row = self.history_table.currentRow()
        if row < 0:
            return None
        item = self.history_table.item(row, 5)
        if item is None:
            return None
        try:
            return int(item.text())
        except ValueError:
            return None

    def _review_selected(self) -> None:
        game_id = self._selected_game_id()
        if game_id is None:
            self.notifications.info("Hãy chọn một ván trong lịch sử.")
            return
        self.gameReviewRequested.emit(game_id)

    def _analysis_selected(self) -> None:
        game_id = self._selected_game_id()
        if game_id is None:
            self.notifications.info("Hãy chọn một ván trong lịch sử.")
            return
        self.gameAnalysisRequested.emit(game_id)

    def _open_history_review(self, row: int, _column: int) -> None:
        item = self.history_table.item(row, 5)
        if item is None:
            return
        try:
            self.gameReviewRequested.emit(int(item.text()))
        except ValueError:
            return

    def shutdown(self) -> None:
        return None


__all__ = ["ProfilePage"]
