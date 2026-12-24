"""Community page: leaderboard, friends, clubs and classes."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt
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


class CommunityPage(QWidget):
    """Friends, clubs, classes and leaderboard backed by CommunityService."""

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
        title = QLabel("Cộng đồng")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Bảng xếp hạng, bạn bè, câu lạc bộ và lớp học cờ vua.")
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.account_label = QLabel("")
        self.account_label.setObjectName("Badge")
        header.addWidget(self.account_label)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_leaderboard_tab(), "Bảng xếp hạng")
        self.tabs.addTab(self._build_friends_tab(), "Bạn bè")
        self.tabs.addTab(self._build_clubs_tab(), "Câu lạc bộ")
        self.tabs.addTab(self._build_classes_tab(), "Lớp học")
        root.addWidget(self.tabs, 1)

    def _build_leaderboard_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.leaderboard_table = QTableWidget(0, 5)
        self.leaderboard_table.setHorizontalHeaderLabels(
            ["#", "Người chơi", "Elo tổng", "Elo với Mô hình gốc", "Elo với Stockfish"]
        )
        self.leaderboard_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.leaderboard_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.leaderboard_table, 1)
        self.leaderboard_note = QLabel(
            "Elo được lưu riêng cho từng engine đối thủ. Đăng nhập để tích lũy xếp hạng."
        )
        self.leaderboard_note.setObjectName("Faint")
        self.leaderboard_note.setWordWrap(True)
        layout.addWidget(self.leaderboard_note)
        return widget

    def _build_friends_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        search_row = QHBoxLayout()
        self.user_search = QLineEdit()
        self.user_search.setPlaceholderText("Tìm người dùng theo tên đăng nhập hoặc tên hiển thị...")
        search_btn = QPushButton("Tìm")
        search_btn.clicked.connect(self._search_users)
        search_row.addWidget(self.user_search, 1)
        search_row.addWidget(search_btn)
        layout.addLayout(search_row)
        self.user_results = QVBoxLayout()
        self.user_results.setSpacing(4)
        layout.addLayout(self.user_results)
        self.friends_box = QVBoxLayout()
        self.friends_box.setSpacing(6)
        layout.addLayout(self.friends_box)
        layout.addStretch(1)
        return widget

    def _build_clubs_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        form = QFrame()
        form.setObjectName("CardFlat")
        form_layout = QHBoxLayout(form)
        form_layout.setContentsMargins(10, 10, 10, 10)
        self.club_name = QLineEdit()
        self.club_name.setPlaceholderText("Tên câu lạc bộ (ít nhất 3 ký tự)")
        self.club_description = QLineEdit()
        self.club_description.setPlaceholderText("Mô tả ngắn")
        create_btn = QPushButton("Tạo câu lạc bộ")
        create_btn.setObjectName("Primary")
        create_btn.clicked.connect(self._create_club)
        form_layout.addWidget(self.club_name, 1)
        form_layout.addWidget(self.club_description, 2)
        form_layout.addWidget(create_btn)
        layout.addWidget(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.clubs_host = QWidget()
        self.clubs_layout = QVBoxLayout(self.clubs_host)
        self.clubs_layout.setContentsMargins(0, 0, 6, 0)
        self.clubs_layout.setSpacing(8)
        self.clubs_layout.addStretch(1)
        scroll.setWidget(self.clubs_host)
        layout.addWidget(scroll, 1)
        return widget

    def _build_classes_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        join_row = QHBoxLayout()
        self.join_code = QLineEdit()
        self.join_code.setPlaceholderText("Nhập mã lớp để tham gia")
        join_btn = QPushButton("Tham gia lớp")
        join_btn.clicked.connect(self._join_class)
        join_row.addWidget(self.join_code, 1)
        join_row.addWidget(join_btn)
        layout.addLayout(join_row)
        create_row = QHBoxLayout()
        self.class_name = QLineEdit()
        self.class_name.setPlaceholderText("Tên lớp (ít nhất 3 ký tự)")
        self.class_description = QLineEdit()
        self.class_description.setPlaceholderText("Mô tả lớp")
        create_btn = QPushButton("Tạo lớp")
        create_btn.setObjectName("Primary")
        create_btn.clicked.connect(self._create_class)
        create_row.addWidget(self.class_name, 1)
        create_row.addWidget(self.class_description, 2)
        create_row.addWidget(create_btn)
        layout.addLayout(create_row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.classes_host = QWidget()
        self.classes_layout = QVBoxLayout(self.classes_host)
        self.classes_layout.setContentsMargins(0, 0, 6, 0)
        self.classes_layout.setSpacing(8)
        self.classes_layout.addStretch(1)
        scroll.setWidget(self.classes_host)
        layout.addWidget(scroll, 1)
        return widget

    # ------------------------------------------------------------------
    # Refresh and actions
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        if self.context.user is not None:
            self.account_label.setText(
                f"{self.context.user.get('display_name') or self.context.user.get('username')}"
            )
        else:
            self.account_label.setText("Khách · đăng nhập để tương tác")
        user_id = int(self.context.user["id"]) if self.context.user else None
        try:
            overview = self.context.community.community_overview(user_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._render_leaderboard(overview.get("leaderboard") or [])
        self._render_friends(
            overview.get("friends") or [],
            overview.get("pending_requests") or [],
        )
        self._render_clubs(overview.get("clubs") or [])
        self._render_classes(overview.get("classes") or [])

    def _render_leaderboard(self, rows: list[dict[str, Any]]) -> None:
        self.leaderboard_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [
                str(index + 1),
                str(row.get("display_name") or row.get("username") or ""),
                str(row.get("elo") or 1200),
                str(row.get("elo_original") or 1200),
                str(row.get("elo_stockfish") or 1200),
            ]
            for col, value in enumerate(values):
                self.leaderboard_table.setItem(index, col, QTableWidgetItem(value))

    def _search_users(self) -> None:
        query = self.user_search.text().strip()
        if not query:
            self.notifications.info("Hãy nhập tên người dùng cần tìm.")
            return
        try:
            users = self.context.accounts.search_users(query, limit=10)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._clear_layout(self.user_results)
        if not users:
            empty = QLabel("Không tìm thấy người dùng phù hợp.")
            empty.setObjectName("Faint")
            self.user_results.addWidget(empty)
            return
        for user in users:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            label = QLabel(
                f"{user.get('display_name')} (@{user.get('username')}) · Elo {user.get('elo')}"
            )
            button = QPushButton("Kết bạn")
            button.clicked.connect(
                lambda _checked=False, target=int(user["id"]): self._send_friend_request(target)
            )
            card_layout.addWidget(label, 1)
            card_layout.addWidget(button)
            self.user_results.addWidget(card)

    def _send_friend_request(self, friend_id: int) -> None:
        if self.context.user is None:
            self.notifications.error("Đăng nhập để gửi lời mời kết bạn.")
            return
        try:
            result = self.context.community.send_friend_request(int(self.context.user["id"]), friend_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.notifications.success(str(result.get("message") or "Đã gửi lời mời kết bạn."))
        self.refresh()

    def _render_friends(
        self,
        friends: list[dict[str, Any]],
        pending: list[dict[str, Any]],
    ) -> None:
        self._clear_layout(self.friends_box)
        title = QLabel(f"BẠN BÈ ({len(friends)})")
        title.setObjectName("SectionTitle")
        self.friends_box.addWidget(title)
        if not friends:
            empty = QLabel("Chưa có bạn bè. Hãy tìm và gửi lời mời ở phía trên.")
            empty.setObjectName("Faint")
            self.friends_box.addWidget(empty)
        for friend in friends:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            text = QLabel(
                f"{friend.get('display_name')} (@{friend.get('username')}) · "
                f"Elo {friend.get('elo')} · Mô hình gốc {friend.get('elo_original')} · Stockfish {friend.get('elo_stockfish')}"
            )
            remove_btn = QPushButton("Hủy kết bạn")
            remove_btn.clicked.connect(
                lambda _checked=False, target=int(friend["id"]): self._remove_friend(target)
            )
            card_layout.addWidget(text, 1)
            card_layout.addWidget(remove_btn)
            self.friends_box.addWidget(card)
        if pending:
            pending_title = QLabel(f"LỜI MỜI ĐANG CHỜ ({len(pending)})")
            pending_title.setObjectName("SectionTitle")
            self.friends_box.addWidget(pending_title)
        for request in pending:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            label = QLabel(f"{request.get('display_name')} (@{request.get('username')})")
            accept = QPushButton("Chấp nhận")
            accept.setObjectName("Primary")
            decline = QPushButton("Từ chối")
            accept.clicked.connect(
                lambda _checked=False, target=int(request["id"]): self._respond_friend(target, True)
            )
            decline.clicked.connect(
                lambda _checked=False, target=int(request["id"]): self._respond_friend(target, False)
            )
            card_layout.addWidget(label, 1)
            card_layout.addWidget(accept)
            card_layout.addWidget(decline)
            self.friends_box.addWidget(card)

    def _remove_friend(self, friend_id: int) -> None:
        if self.context.user is None:
            return
        try:
            self.context.community.remove_friend(int(self.context.user["id"]), friend_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.notifications.info("Đã hủy kết bạn.")
        self.refresh()

    def _respond_friend(self, requester_id: int, accept: bool) -> None:
        if self.context.user is None:
            return
        try:
            self.context.community.respond_friend_request(int(self.context.user["id"]), requester_id, accept)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.notifications.success("Đã chấp nhận lời mời." if accept else "Đã từ chối lời mời.")
        self.refresh()

    def _create_club(self) -> None:
        if self.context.user is None:
            self.notifications.error("Đăng nhập để tạo câu lạc bộ.")
            return
        try:
            club = self.context.community.create_club(
                int(self.context.user["id"]),
                self.club_name.text().strip(),
                self.club_description.text().strip(),
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.club_name.clear()
        self.club_description.clear()
        self.notifications.success(f"Đã tạo câu lạc bộ {club.get('name')}.")
        self.refresh()

    def _render_clubs(self, clubs: list[dict[str, Any]]) -> None:
        self._clear_layout(self.clubs_layout)
        if not clubs:
            empty = QLabel("Chưa có câu lạc bộ nào. Hãy tạo câu lạc bộ đầu tiên.")
            empty.setObjectName("Faint")
            self.clubs_layout.insertWidget(0, empty)
            return
        for club in clubs:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            info = QVBoxLayout()
            title = QLabel(f"{club.get('name')} · {club.get('members')} thành viên")
            title.setObjectName("CardTitle")
            description = QLabel(str(club.get("description") or "Chưa có mô tả."))
            description.setWordWrap(True)
            description.setObjectName("Muted")
            info.addWidget(title)
            info.addWidget(description)
            card_layout.addLayout(info, 1)
            join_btn = QPushButton("Tham gia")
            join_btn.clicked.connect(
                lambda _checked=False, target=int(club["id"]): self._join_club(target)
            )
            card_layout.addWidget(join_btn)
            self.clubs_layout.insertWidget(self.clubs_layout.count() - 1, card)

    def _join_club(self, club_id: int) -> None:
        if self.context.user is None:
            self.notifications.error("Đăng nhập để tham gia câu lạc bộ.")
            return
        try:
            self.context.community.join_club(club_id, int(self.context.user["id"]))
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.notifications.success("Đã tham gia câu lạc bộ.")
        self.refresh()

    def _create_class(self) -> None:
        if self.context.user is None:
            self.notifications.error("Đăng nhập để tạo lớp học.")
            return
        try:
            created = self.context.community.create_class(
                int(self.context.user["id"]),
                self.class_name.text().strip(),
                self.class_description.text().strip(),
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.class_name.clear()
        self.class_description.clear()
        self.notifications.success(f"Đã tạo lớp {created.get('name')} · mã {created.get('join_code')}.")
        self.refresh()

    def _join_class(self) -> None:
        if self.context.user is None:
            self.notifications.error("Đăng nhập để tham gia lớp học.")
            return
        code = self.join_code.text().strip()
        if not code:
            self.notifications.error("Hãy nhập mã lớp.")
            return
        try:
            self.context.community.join_class(int(self.context.user["id"]), code)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.join_code.clear()
        self.notifications.success("Đã tham gia lớp học.")
        self.refresh()

    def _render_classes(self, classes: list[dict[str, Any]]) -> None:
        self._clear_layout(self.classes_layout)
        if not classes:
            empty = QLabel(
                "Bạn chưa tham gia lớp nào. Nhập mã lớp hoặc tạo lớp mới ở phía trên."
            )
            empty.setObjectName("Faint")
            self.classes_layout.insertWidget(0, empty)
            return
        for item in classes:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(3)
            title = QLabel(f"{item.get('name')} · mã {item.get('join_code')}")
            title.setObjectName("CardTitle")
            description = QLabel(str(item.get("description") or "Chưa có mô tả."))
            description.setWordWrap(True)
            description.setObjectName("Muted")
            members = QLabel(f"{len(item.get('members') or [])} thành viên")
            members.setObjectName("Faint")
            card_layout.addWidget(title)
            card_layout.addWidget(description)
            card_layout.addWidget(members)
            self.classes_layout.insertWidget(self.classes_layout.count() - 1, card)

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count() > 0:
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def shutdown(self) -> None:
        return None


__all__ = ["CommunityPage"]
