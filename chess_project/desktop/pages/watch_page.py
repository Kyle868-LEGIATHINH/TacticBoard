"""Watch page: live bot games, tournaments and community vote chess."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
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
from chess_project.desktop.app.sound import SoundManager
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.utils import legal_moves_for_fen
from chess_project.desktop.workers.task_worker import TaskWorker
from chess_project.engine.board import Board
from chess_project.services.bots import BOTS


class WatchPage(QWidget):
    """Spectator page wired to SpectateService."""

    def __init__(
        self,
        context: AppContext,
        notifications: NotificationBus,
        sound: SoundManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.notifications = notifications
        self.sound = sound
        self._live_game: dict[str, Any] | None = None
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(1200)
        self._auto_timer.timeout.connect(self._advance_live)
        self._worker: TaskWorker | None = None
        self._selected_vote: dict[str, Any] | None = None
        self._build_ui()
        self.board.soundCue.connect(self.sound.play)
        self.vote_board.soundCue.connect(self.sound.play)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Xem trực tiếp")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Theo dõi ván bot trực tiếp, giải đấu trong ứng dụng và vote chess cộng đồng.")
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_live_tab(), "Trực tiếp")
        self.tabs.addTab(self._build_tournament_tab(), "Giải đấu")
        self.tabs.addTab(self._build_vote_tab(), "Vote chess")
        root.addWidget(self.tabs, 1)

    def _build_live_tab(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(14)

        board_column = QVBoxLayout()
        board_column.setSpacing(8)
        players = QHBoxLayout()
        self.white_label = QLabel("Trắng: —")
        self.black_label = QLabel("Đen: —")
        self.turn_label = QLabel("")
        self.turn_label.setObjectName("Accent")
        players.addWidget(self.white_label)
        players.addStretch(1)
        players.addWidget(self.turn_label)
        players.addStretch(1)
        players.addWidget(self.black_label)
        board_column.addLayout(players)
        self.board = BoardWidget()
        self.board.setMinimumSize(480, 480)
        self.board.set_interactive(False)
        board_column.addWidget(self.board, 1)
        controls = QHBoxLayout()
        self.start_live_btn = QPushButton("Tạo ván bot trực tiếp")
        self.start_live_btn.setObjectName("Primary")
        self.start_live_btn.clicked.connect(self._start_live)
        self.advance_btn = QPushButton("Đi tiếp 1 nước")
        self.advance_btn.clicked.connect(self._advance_live)
        self.auto_btn = QPushButton("Tự động phát")
        self.auto_btn.setCheckable(True)
        self.auto_btn.toggled.connect(self._toggle_auto)
        controls.addWidget(self.start_live_btn)
        controls.addWidget(self.advance_btn)
        controls.addWidget(self.auto_btn)
        controls.addStretch(1)
        board_column.addLayout(controls)
        layout.addLayout(board_column, 3)

        side = QFrame()
        side.setObjectName("Panel")
        side.setMinimumWidth(340)
        side.setMaximumWidth(430)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(8)
        side_title = QLabel("PHÒNG XEM TRỰC TIẾP")
        side_title.setObjectName("SectionTitle")
        side_layout.addWidget(side_title)
        picker = QHBoxLayout()
        self.white_bot = QComboBox()
        self.black_bot = QComboBox()
        for bot in BOTS:
            label = f"{bot.name} ({bot.elo})"
            self.white_bot.addItem(label, bot.level)
            self.black_bot.addItem(label, bot.level)
        self.white_bot.setCurrentIndex(2)
        self.black_bot.setCurrentIndex(4)
        picker.addWidget(QLabel("Trắng"))
        picker.addWidget(self.white_bot, 1)
        picker.addWidget(QLabel("Đen"))
        picker.addWidget(self.black_bot, 1)
        side_layout.addLayout(picker)
        self.live_status = QLabel("Chưa có ván trực tiếp. Bấm Tạo ván bot trực tiếp.")
        self.live_status.setWordWrap(True)
        self.live_status.setObjectName("Muted")
        side_layout.addWidget(self.live_status)
        self.live_result = QLabel("")
        self.live_result.setObjectName("Accent")
        side_layout.addWidget(self.live_result)
        moves_title = QLabel("DIỄN BIẾN")
        moves_title.setObjectName("SectionTitle")
        side_layout.addWidget(moves_title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.moves_host = QWidget()
        self.moves_layout = QVBoxLayout(self.moves_host)
        self.moves_layout.setContentsMargins(0, 0, 4, 0)
        self.moves_layout.setSpacing(2)
        self.moves_layout.addStretch(1)
        scroll.setWidget(self.moves_host)
        side_layout.addWidget(scroll, 1)
        self.engine_note = QLabel("Bộ máy: Mô hình gốc (theo dịch vụ SpectateService).")
        self.engine_note.setObjectName("Faint")
        self.engine_note.setWordWrap(True)
        side_layout.addWidget(self.engine_note)
        layout.addWidget(side, 2)
        return widget

    def _build_tournament_tab(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(14)
        left = QFrame()
        left.setObjectName("Panel")
        left.setMinimumWidth(330)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)
        title = QLabel("GIẢI ĐẤU")
        title.setObjectName("SectionTitle")
        left_layout.addWidget(title)
        self.tournament_list = QVBoxLayout()
        self.tournament_list.setSpacing(6)
        left_layout.addLayout(self.tournament_list)
        run_btn = QPushButton("Chạy giải bot vòng tròn (1 vòng)")
        run_btn.setObjectName("Primary")
        run_btn.clicked.connect(self._run_bot_tournament)
        left_layout.addWidget(run_btn)
        left_layout.addStretch(1)
        layout.addWidget(left, 1)
        right = QVBoxLayout()
        right.setSpacing(8)
        self.tournament_title = QLabel("Bảng xếp hạng")
        self.tournament_title.setObjectName("PageTitle")
        right.addWidget(self.tournament_title)
        self.standings_table = QTableWidget(0, 4)
        self.standings_table.setHorizontalHeaderLabels(["#", "Kỳ thủ / Bot", "Điểm", "Elo"])
        self.standings_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.standings_table.horizontalHeader().setStretchLastSection(True)
        right.addWidget(self.standings_table, 1)
        self.tournament_games_label = QLabel("")
        self.tournament_games_label.setObjectName("Muted")
        self.tournament_games_label.setWordWrap(True)
        right.addWidget(self.tournament_games_label)
        layout.addLayout(right, 2)
        return widget

    def _build_vote_tab(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.vote_title = QLabel("Vote chess cộng đồng")
        self.vote_title.setObjectName("PageTitle")
        left.addWidget(self.vote_title)
        self.vote_status = QLabel("Chọn một ván vote chess hoặc tạo ván mới.")
        self.vote_status.setObjectName("Muted")
        self.vote_status.setWordWrap(True)
        left.addWidget(self.vote_status)
        self.vote_board = BoardWidget()
        self.vote_board.setMinimumSize(420, 420)
        self.vote_board.set_interactive(False)
        left.addWidget(self.vote_board, 1)
        layout.addLayout(left, 3)

        side = QFrame()
        side.setObjectName("Panel")
        side.setMinimumWidth(340)
        side.setMaximumWidth(430)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(8)
        create_row = QHBoxLayout()
        self.vote_new_title = QLineEdit()
        self.vote_new_title.setPlaceholderText("Tên ván vote mới")
        create_btn = QPushButton("Tạo ván")
        create_btn.clicked.connect(self._create_vote_game)
        create_row.addWidget(self.vote_new_title, 1)
        create_row.addWidget(create_btn)
        side_layout.addLayout(create_row)
        self.vote_list = QVBoxLayout()
        self.vote_list.setSpacing(4)
        side_layout.addLayout(self.vote_list)
        side_layout.addStretch(1)
        self.vote_choices = QVBoxLayout()
        self.vote_choices.setSpacing(4)
        side_layout.addLayout(self.vote_choices)
        resolve_btn = QPushButton("Chốt nước theo phiếu")
        resolve_btn.clicked.connect(self._resolve_vote)
        side_layout.addWidget(resolve_btn)
        layout.addWidget(side, 2)
        return widget

    # ------------------------------------------------------------------
    # Data and actions
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._refresh_tournaments()
        self._refresh_votes()
        if self._live_game is None:
            self.live_status.setText("Chưa có ván trực tiếp. Bấm Tạo ván bot trực tiếp.")

    def _start_live(self) -> None:
        white = int(self.white_bot.currentData() or 3)
        black = int(self.black_bot.currentData() or 5)
        try:
            game = self.context.spectate.start_live_bot_game(white, black, moves_per_tick=1)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._live_game = game
        self.live_result.setText("")
        self._render_live()
        self.notifications.success("Đã tạo ván bot trực tiếp.")

    def _advance_live(self) -> None:
        game = self._live_game
        if game is None:
            return
        if game.get("finished"):
            self._auto_timer.stop()
            self.auto_btn.setChecked(False)
            return
        try:
            self._live_game = self.context.spectate.advance_live_game(int(game["id"]), 1)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._render_live()

    def _render_live(self) -> None:
        game = self._live_game
        if game is None:
            return
        white = game.get("white") or {}
        black = game.get("black") or {}
        self.white_label.setText(f"Trắng: {white.get('name')} ({white.get('elo')})")
        self.black_label.setText(f"Đen: {black.get('name')} ({black.get('elo')})")
        self.turn_label.setText(
            "Đã kết thúc" if game.get("finished") else f"Lượt: {'Trắng' if game.get('turn') == 'white' else 'Đen'}"
        )
        fen = str(game.get("fen") or "")
        board = Board(fen)
        moves_uci = list(game.get("moves_uci") or [])
        last_move = None
        if moves_uci:
            uci = moves_uci[-1]
            last_move = {"from": uci[:2], "to": uci[2:4], "uci": uci}
        self.board.set_position(
            fen,
            legal_moves=legal_moves_for_fen(fen),
            last_move=last_move,
            in_check=board.in_check(),
            checkmate=board.is_checkmate(),
            animate=True,
        )
        self.live_status.setText(
            f"{white.get('style')} đối đầu {black.get('style')} · {len(moves_uci)} nước đã đi"
        )
        if game.get("finished"):
            self.live_result.setText(f"Kết quả: {game.get('result')}")
        self._render_live_moves(list(game.get("moves_san") or []))

    def _render_live_moves(self, moves_san: list[str]) -> None:
        while self.moves_layout.count() > 1:
            item = self.moves_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for index in range(0, len(moves_san), 2):
            white = moves_san[index]
            black = moves_san[index + 1] if index + 1 < len(moves_san) else ""
            label = QLabel(f"{index // 2 + 1}. {white}  {black}")
            label.setObjectName("Mono")
            self.moves_layout.insertWidget(self.moves_layout.count() - 1, label)

    def _toggle_auto(self, enabled: bool) -> None:
        if enabled:
            self._auto_timer.start()
        else:
            self._auto_timer.stop()

    def _refresh_tournaments(self) -> None:
        while self.tournament_list.count():
            item = self.tournament_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        try:
            tournaments = self.context.spectate.list_tournaments()
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        for tournament in tournaments:
            button = QPushButton(
                f"{tournament['name']}\n{tournament.get('status')} · {tournament.get('kind')}"
            )
            button.setObjectName("LessonCard")
            button.clicked.connect(
                lambda _checked=False, item=dict(tournament): self._load_standings(item)
            )
            self.tournament_list.addWidget(button)
        if tournaments and self.standings_table.rowCount() == 0:
            self._load_standings(tournaments[0])

    def _load_standings(self, tournament: dict[str, Any]) -> None:
        self.tournament_title.setText(str(tournament.get("name") or "Bảng xếp hạng"))
        try:
            rows = self.context.spectate.tournament_standings(int(tournament["id"]))
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.standings_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            values = [
                str(index + 1),
                str(row.get("display_name") or row.get("username") or "Người chơi"),
                f"{float(row.get('score') or 0):.1f}",
                "—",
            ]
            for col, value in enumerate(values):
                self.standings_table.setItem(index, col, QTableWidgetItem(value))
        self.tournament_games_label.setText(
            f"{len(rows)} người tham gia." if rows else "Chưa có người tham gia. Hãy tham gia từ trang Cộng đồng."
        )

    def _run_bot_tournament(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.tournament_games_label.setText("Đang chạy giải bot bằng Mô hình gốc...")
        worker = TaskWorker(lambda: self.context.spectate.run_bot_tournament(rounds=1), parent=self)
        self._worker = worker
        worker.finishedResult.connect(self._on_tournament_result)
        worker.failed.connect(self._on_worker_failed)
        worker.start()

    def _on_tournament_result(self, result: object) -> None:
        self._worker = None
        if not isinstance(result, dict):
            return
        standings = result.get("standings") or []
        self.standings_table.setRowCount(len(standings))
        for index, row in enumerate(standings):
            values = [
                str(index + 1),
                str(row.get("name") or ""),
                f"{float(row.get('points') or 0):.1f}",
                str(row.get("elo") or "—"),
            ]
            for col, value in enumerate(values):
                self.standings_table.setItem(index, col, QTableWidgetItem(value))
        games = result.get("games") or []
        lines = [
            f"{item['white']} {item['result']} {item['black']} ({len(item.get('moves_san') or [])} nước)"
            for item in games[:5]
        ]
        self.tournament_title.setText("Kết quả giải bot")
        self.tournament_games_label.setText(
            ("Các ván tiêu biểu:\n" + "\n".join(lines)) if lines else "Không có ván nào."
        )
        self.notifications.success(f"Đã chạy {len(games)} ván giải bot.")

    def _refresh_votes(self) -> None:
        while self.vote_list.count():
            item = self.vote_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        try:
            games = self.context.spectate.list_vote_games()
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        if not games:
            empty = QLabel("Chưa có ván vote chess nào. Hãy tạo ván đầu tiên.")
            empty.setObjectName("Faint")
            self.vote_list.addWidget(empty)
            return
        for game in games:
            button = QPushButton(
                f"{game['title']}\n{game['status']} · {len(game.get('moves_uci') or [])} nước · {len(game.get('votes') or [])} phiếu"
            )
            button.setObjectName("LessonCard")
            button.clicked.connect(
                lambda _checked=False, item=dict(game): self._load_vote(int(item["id"]))
            )
            self.vote_list.addWidget(button)
        if self._selected_vote is None:
            self._load_vote(int(games[0]["id"]))

    def _create_vote_game(self) -> None:
        title = self.vote_new_title.text().strip() or "Ván cờ cộng đồng"
        user_id = int(self.context.user["id"]) if self.context.user else None
        try:
            game = self.context.spectate.create_vote_game(title, created_by=user_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.vote_new_title.clear()
        self._selected_vote = game
        self._refresh_votes()
        self._render_vote(game)
        self.notifications.success("Đã tạo ván vote chess.")

    def _load_vote(self, game_id: int) -> None:
        try:
            game = self.context.spectate.get_vote_game(game_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._selected_vote = game
        self._render_vote(game)

    def _render_vote(self, game: dict[str, Any]) -> None:
        self.vote_title.setText(str(game.get("title") or "Vote chess"))
        self.vote_status.setText(
            f"Trạng thái: {game.get('status')} · Lượt: {game.get('side_to_move')} · "
            f"{len(game.get('moves_uci') or [])} nước · {len(game.get('votes') or [])} phiếu"
        )
        fen = str(game.get("fen") or "")
        board = Board(fen)
        self.vote_board.set_position(
            fen,
            legal_moves=legal_moves_for_fen(fen),
            in_check=board.in_check(),
            checkmate=board.is_checkmate(),
            animate=False,
        )
        self._clear_vote_choices()
        votes_by_move = {item["uci"]: int(item["count"]) for item in game.get("votes") or []}
        for move in game.get("legal_moves") or []:
            uci = str(move["uci"])
            count = votes_by_move.get(uci, 0)
            button = QPushButton(f"{move['san']}  ·  {count} phiếu")
            button.setObjectName("ChoiceCard")
            button.clicked.connect(lambda _checked=False, target=uci: self._cast_vote(target))
            self.vote_choices.addWidget(button)

    def _clear_vote_choices(self) -> None:
        while self.vote_choices.count():
            item = self.vote_choices.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _cast_vote(self, uci: str) -> None:
        game = self._selected_vote
        if game is None:
            return
        if self.context.user is None:
            self.notifications.error("Đăng nhập để bỏ phiếu trong vote chess.")
            return
        try:
            updated = self.context.spectate.cast_vote(
                int(game["id"]), int(self.context.user["id"]), uci
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._selected_vote = updated
        self._render_vote(updated)
        self._refresh_votes()
        self.notifications.success("Đã ghi nhận phiếu của bạn.")

    def _resolve_vote(self) -> None:
        game = self._selected_vote
        if game is None:
            return
        try:
            updated = self.context.spectate.resolve_vote(int(game["id"]))
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._selected_vote = updated
        self._render_vote(updated)
        self._refresh_votes()
        self.notifications.success("Đã chốt nước đi theo phiếu.")

    def _on_worker_failed(self, message: str) -> None:
        self._worker = None
        self.notifications.error(message)

    def shutdown(self) -> None:
        self._auto_timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(800)
        self._worker = None

    def apply_settings(self) -> None:
        settings = self.context.settings
        for board in (self.board, self.vote_board):
            board.set_board_theme(settings.board_theme)
            board.set_piece_set(settings.piece_set)
            board.set_coordinates(settings.show_coordinates)
            board.set_animation_mode(settings.animation_mode if settings.animation else "off")
            board.set_particles_enabled(settings.particles)
            board.set_auto_promote(settings.auto_promote)
        self.sound.set_enabled(settings.sound)


__all__ = ["WatchPage"]
