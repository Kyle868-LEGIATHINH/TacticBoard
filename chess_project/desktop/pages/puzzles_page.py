"""Puzzles page: puzzle library, daily puzzle, rush mode and vision drills."""

from __future__ import annotations

import time
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.app.sound import SoundManager
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.desktop.widgets.utils import legal_moves_for_fen
from chess_project.desktop.workers.engine_worker import EngineWorker
from chess_project.engine.base import STOCKFISH_ENGINE
from chess_project.engine.board import Board
from chess_project.i18n import t


DIFFICULTY_LABELS = {1: "Dễ", 2: "Trung bình", 3: "Khó"}


class PuzzlesPage(QWidget):
    """Interactive puzzle solver backed by PuzzleService."""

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
        self._puzzles: list[dict[str, Any]] = []
        self._current: dict[str, Any] | None = None
        self._started_at = time.time()
        self._solved = False
        self._rush: dict[str, Any] | None = None
        self._rush_index = 0
        self._rush_score = 0
        self._rush_remaining = 0
        self._verify_worker: EngineWorker | None = None
        self._rush_timer = QTimer(self)
        self._rush_timer.setInterval(1000)
        self._rush_timer.timeout.connect(self._tick_rush)
        self._vision: dict[str, Any] | None = None
        self._vision_score = 0
        self._vision_total = 0
        self._build_ui()
        self.board.soundCue.connect(self.sound.play)
        self.rush_board.soundCue.connect(self.sound.play)
        self.refresh()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Câu đố")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Mỗi câu đố đều được engine kiểm chứng trước khi đưa vào danh sách.")
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.engine_selector = EngineSelector(self.context.engines, selected=self.context.default_engine)
        self.engine_selector.setMaximumWidth(420)
        header.addWidget(self.engine_selector)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_puzzle_tab(), "Câu đố")
        self.tabs.addTab(self._build_rush_tab(), "Rush có giờ")
        self.tabs.addTab(self._build_vision_tab(), "Tầm nhìn bàn cờ")
        root.addWidget(self.tabs, 1)

    def _build_puzzle_tab(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.board = BoardWidget()
        self.board.setMinimumSize(480, 480)
        self.board.set_interactive(True)
        self.board.moveRequested.connect(self._on_board_move)
        left.addWidget(self.board, 1)
        self.puzzle_title = QLabel("Chọn một câu đố để bắt đầu.")
        self.puzzle_title.setObjectName("PageTitle")
        left.addWidget(self.puzzle_title)
        self.puzzle_meta = QLabel("")
        self.puzzle_meta.setObjectName("Faint")
        left.addWidget(self.puzzle_meta)
        self.puzzle_feedback = QLabel("")
        self.puzzle_feedback.setWordWrap(True)
        self.puzzle_feedback.setObjectName("Accent")
        left.addWidget(self.puzzle_feedback)
        self.verify_label = QLabel("")
        self.verify_label.setObjectName("Faint")
        self.verify_label.setWordWrap(True)
        left.addWidget(self.verify_label)
        actions = QHBoxLayout()
        self.check_btn = QPushButton("Xem lời giải")
        self.check_btn.clicked.connect(self._reveal_current)
        self.verify_btn = QPushButton("Kiểm chứng bằng engine")
        self.verify_btn.clicked.connect(self._verify_current)
        self.next_btn = QPushButton("Câu tiếp theo")
        self.next_btn.setObjectName("Primary")
        self.next_btn.clicked.connect(self._next_puzzle)
        actions.addWidget(self.check_btn)
        actions.addWidget(self.verify_btn)
        actions.addWidget(self.next_btn)
        actions.addStretch(1)
        left.addLayout(actions)
        layout.addLayout(left, 3)

        side = QFrame()
        side.setObjectName("Panel")
        side.setMinimumWidth(340)
        side.setMaximumWidth(420)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(8)
        daily_title = QLabel("CÂU ĐỐ HẰNG NGÀY")
        daily_title.setObjectName("SectionTitle")
        side_layout.addWidget(daily_title)
        self.daily_label = QLabel("Đang tải...")
        self.daily_label.setWordWrap(True)
        side_layout.addWidget(self.daily_label)
        daily_btn = QPushButton("Làm câu đố hôm nay")
        daily_btn.clicked.connect(self._load_daily)
        side_layout.addWidget(daily_btn)

        filter_row = QHBoxLayout()
        self.difficulty_combo = QComboBox()
        self.difficulty_combo.addItem("Mọi độ khó", None)
        for key, label in DIFFICULTY_LABELS.items():
            self.difficulty_combo.addItem(label, key)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Mọi chủ đề", None)
        self.difficulty_combo.currentIndexChanged.connect(self._reload_puzzles)
        self.theme_combo.currentIndexChanged.connect(self._reload_puzzles)
        filter_row.addWidget(self.difficulty_combo)
        filter_row.addWidget(self.theme_combo)
        side_layout.addLayout(filter_row)

        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._on_puzzle_selected)
        side_layout.addWidget(self.list_widget, 1)

        self.stats_label = QLabel("")
        self.stats_label.setObjectName("Faint")
        self.stats_label.setWordWrap(True)
        side_layout.addWidget(self.stats_label)

        reload_btn = QPushButton("Kiểm chứng và nạp lại kho câu đố")
        reload_btn.clicked.connect(self._reseed_puzzles)
        side_layout.addWidget(reload_btn)
        layout.addWidget(side, 2)
        return widget

    def _build_rush_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        top = QHBoxLayout()
        self.rush_timer_label = QLabel("02:00")
        self.rush_timer_label.setObjectName("PageTitle")
        self.rush_score_label = QLabel("Điểm: 0 · Câu 0/10")
        self.rush_score_label.setObjectName("Mono")
        self.rush_start_btn = QPushButton("Bắt đầu Rush")
        self.rush_start_btn.setObjectName("Primary")
        self.rush_start_btn.clicked.connect(self._start_rush)
        top.addWidget(self.rush_timer_label)
        top.addSpacing(12)
        top.addWidget(self.rush_score_label)
        top.addStretch(1)
        top.addWidget(self.rush_start_btn)
        layout.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.rush_board = BoardWidget()
        self.rush_board.setMinimumSize(460, 460)
        self.rush_board.set_interactive(True)
        self.rush_board.moveRequested.connect(self._on_rush_move)
        body.addWidget(self.rush_board, 3)

        panel = QFrame()
        panel.setObjectName("Panel")
        panel.setMaximumWidth(420)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 14, 14, 14)
        panel_layout.setSpacing(8)
        self.rush_title = QLabel("Sẵn sàng cho thử thách 2 phút?")
        self.rush_title.setObjectName("CardTitle")
        self.rush_title.setWordWrap(True)
        self.rush_description = QLabel(
            "Mỗi câu trả lời đúng cộng điểm và chuyển ngay sang câu kế tiếp. "
            "Hết giờ hoặc hết câu sẽ kết thúc lượt Rush."
        )
        self.rush_description.setWordWrap(True)
        self.rush_description.setObjectName("Muted")
        self.rush_feedback = QLabel("")
        self.rush_feedback.setObjectName("Accent")
        self.rush_feedback.setWordWrap(True)
        self.rush_next_btn = QPushButton("Bỏ qua câu này")
        self.rush_next_btn.clicked.connect(self._skip_rush)
        self.rush_next_btn.setEnabled(False)
        panel_layout.addWidget(self.rush_title)
        panel_layout.addWidget(self.rush_description)
        panel_layout.addWidget(self.rush_feedback)
        panel_layout.addStretch(1)
        panel_layout.addWidget(self.rush_next_btn)
        body.addWidget(panel, 2)
        layout.addLayout(body, 1)
        return widget

    def _build_vision_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        header = QHBoxLayout()
        self.vision_type = QComboBox()
        self.vision_type.addItem("Tọa độ ô cờ", "coordinate")
        self.vision_type.addItem("Màu ô cờ", "color")
        self.vision_type.addItem("Nước nhảy của Mã", "knight")
        self.vision_type.currentIndexChanged.connect(self._new_vision_question)
        self.vision_score_label = QLabel("Đúng 0/0")
        self.vision_score_label.setObjectName("Mono")
        header.addWidget(QLabel("Loại bài tập"))
        header.addWidget(self.vision_type)
        header.addStretch(1)
        header.addWidget(self.vision_score_label)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("Panel")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        card_layout.setSpacing(14)
        self.vision_prompt = QLabel("Bấm Bắt đầu để nhận câu hỏi.")
        self.vision_prompt.setObjectName("PageTitle")
        self.vision_prompt.setWordWrap(True)
        card_layout.addWidget(self.vision_prompt)
        self.vision_options_host = QWidget()
        self.vision_options = QVBoxLayout(self.vision_options_host)
        self.vision_options.setSpacing(8)
        card_layout.addWidget(self.vision_options_host)
        self.vision_feedback = QLabel("")
        self.vision_feedback.setObjectName("Accent")
        self.vision_feedback.setWordWrap(True)
        card_layout.addWidget(self.vision_feedback)
        buttons = QHBoxLayout()
        start_btn = QPushButton("Câu mới")
        start_btn.setObjectName("Primary")
        start_btn.clicked.connect(self._new_vision_question)
        buttons.addWidget(start_btn)
        buttons.addStretch(1)
        card_layout.addLayout(buttons)
        layout.addWidget(card)
        layout.addStretch(1)
        return widget

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self.apply_settings()
        self._populate_themes()
        self._reload_puzzles()
        self._load_daily()
        self._refresh_stats()

    def apply_settings(self) -> None:
        settings = self.context.settings
        for board in (self.board, self.rush_board):
            board.set_board_theme(settings.board_theme)
            board.set_piece_set(settings.piece_set)
            board.set_coordinates(settings.show_coordinates)
            board.set_animation_mode(settings.animation_mode if settings.animation else "off")
            board.set_particles_enabled(settings.particles)
            board.set_auto_promote(settings.auto_promote)
        self.sound.set_enabled(settings.sound)

    def _populate_themes(self) -> None:
        current = self.theme_combo.currentData()
        self.theme_combo.blockSignals(True)
        self.theme_combo.clear()
        self.theme_combo.addItem("Mọi chủ đề", None)
        for theme in self.context.puzzles.themes():
            self.theme_combo.addItem(str(theme), str(theme))
        index = self.theme_combo.findData(current)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)
        self.theme_combo.blockSignals(False)

    def _reload_puzzles(self) -> None:
        difficulty = self.difficulty_combo.currentData()
        theme = self.theme_combo.currentData()
        try:
            self._puzzles = self.context.puzzles.list_puzzles(
                difficulty=difficulty,
                theme=theme,
                limit=100,
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            self._puzzles = []
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for puzzle in self._puzzles:
            level = DIFFICULTY_LABELS.get(int(puzzle.get("difficulty") or 1), "?")
            item = QListWidgetItem(
                f"{puzzle.get('title')}\n{level} · {puzzle.get('theme')} · {puzzle.get('rating')} Elo"
            )
            item.setData(Qt.ItemDataRole.UserRole, puzzle.get("id"))
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)
        if self._puzzles:
            if self._current is None or all(item.get("id") != self._current.get("id") for item in self._puzzles):
                self.list_widget.setCurrentRow(0)
            else:
                for index, item in enumerate(self._puzzles):
                    if item.get("id") == self._current.get("id"):
                        self.list_widget.setCurrentRow(index)
                        break
        else:
            self.puzzle_title.setText("Chưa có câu đố đã kiểm chứng")
            self.puzzle_meta.setText("Hãy bấm nút kiểm chứng và nạp lại kho câu đố ở bên phải.")
            self.board.set_position(
                "8/8/8/8/8/8/8/8 w - - 0 1",
                legal_moves=[],
                in_check=False,
                animate=False,
            )

    def _load_daily(self) -> None:
        try:
            daily = self.context.puzzles.daily_puzzle()
        except Exception:
            self.daily_label.setText("Chưa có câu đố hằng ngày vì kho câu đố trống.")
            return
        self.daily_label.setText(
            f"{daily.get('title')} · {DIFFICULTY_LABELS.get(int(daily.get('difficulty') or 1), '?')} · {daily.get('theme')}\n"
            f"{daily.get('description')}"
        )
        self._daily = daily

    def _refresh_stats(self) -> None:
        if self.context.user is None:
            self.stats_label.setText("Đăng nhập để lưu lịch sử giải câu đố và xem thống kê cá nhân.")
            return
        try:
            stats = self.context.puzzles.user_stats(int(self.context.user["id"]))
        except Exception:
            self.stats_label.setText("")
            return
        self.stats_label.setText(
            f"Đã giải: {stats['solved']} · Sai: {stats['failed']} · "
            f"Tỷ lệ đúng: {stats['success_rate']}% · Thời gian TB: {stats['avg_time_ms'] / 1000:.1f}s"
        )

    # ------------------------------------------------------------------
    # Puzzle solving
    # ------------------------------------------------------------------
    def _on_puzzle_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._puzzles):
            return
        self._load_puzzle(self._puzzles[row]["id"])

    def _load_puzzle(self, puzzle_id: str) -> None:
        try:
            puzzle = self.context.puzzles.get_puzzle(puzzle_id, include_solution=False)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._current = puzzle
        self._solved = False
        self._started_at = time.time()
        board = Board(puzzle["fen"])
        self.board.set_orientation(puzzle.get("side_to_move") or "white")
        self.board.set_human_color(puzzle.get("side_to_move") or "white")
        self.board.set_position(
            puzzle["fen"],
            legal_moves=legal_moves_for_fen(puzzle["fen"]),
            in_check=board.in_check(),
            animate=False,
        )
        self.board.clear_hint()
        self.board.clear_annotations()
        level = DIFFICULTY_LABELS.get(int(puzzle.get("difficulty") or 1), "?")
        self.puzzle_title.setText(str(puzzle.get("title") or "Câu đố"))
        self.puzzle_meta.setText(
            f"Độ khó: {level} · Chủ đề: {puzzle.get('theme')} · Elo: {puzzle.get('rating')} · "
            f"{'Trắng' if puzzle.get('side_to_move') == 'white' else 'Đen'} đi"
        )
        self.puzzle_feedback.setText(str(puzzle.get("description") or "Hãy tìm nước đi tốt nhất."))
        self.puzzle_feedback.setObjectName("Accent")
        self.verify_label.setText("Trạng thái: đã kiểm chứng trong cơ sở dữ liệu.")

    def _on_board_move(self, uci: str) -> None:
        puzzle = self._current
        if puzzle is None or self._solved:
            return
        elapsed_ms = int((time.time() - self._started_at) * 1000)
        user_id = int(self.context.user["id"]) if self.context.user else None
        try:
            result = self.context.puzzles.submit_attempt(
                str(puzzle["id"]),
                uci,
                user_id=user_id,
                elapsed_ms=elapsed_ms,
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            self.board.set_position(
                str(puzzle["fen"]),
                legal_moves=legal_moves_for_fen(str(puzzle["fen"])),
                animate=False,
            )
            return
        if result["solved"]:
            self._solved = True
            self.puzzle_feedback.setText(
                f"Chính xác! {result['correct_san']} là lời giải. {puzzle.get('description')}"
            )
            self.puzzle_feedback.setObjectName("Accent")
            fen_after = str(result.get("fen_after") or puzzle["fen"])
            board_after = Board(fen_after)
            self.board.set_position(
                fen_after,
                legal_moves=legal_moves_for_fen(fen_after),
                last_move={"from": uci[:2], "to": uci[2:4], "uci": uci},
                in_check=board_after.in_check(),
                checkmate=board_after.is_checkmate(),
                animate=True,
            )
            self.notifications.success(f"Đã giải đúng trong {elapsed_ms / 1000:.1f} giây.")
            self._refresh_stats()
        else:
            self.sound.play("click")
            self.puzzle_feedback.setText(str(result.get("message") or "Chưa đúng, hãy thử lại."))
            self.board.set_position(
                str(puzzle["fen"]),
                legal_moves=legal_moves_for_fen(str(puzzle["fen"])),
                animate=False,
            )
            self.notifications.error("Nước đi chưa đúng. Hãy thử lại hoặc xem lời giải.")

    def _reveal_current(self) -> None:
        puzzle = self._current
        if puzzle is None:
            return
        try:
            result = self.context.puzzles.reveal(str(puzzle["id"]))
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._solved = True
        solution_uci = str(result["solution_uci"])
        fen_after = str(result["fen_after"])
        board_after = Board(fen_after)
        self.board.set_position(
            fen_after,
            legal_moves=legal_moves_for_fen(fen_after),
            last_move={
                "from": solution_uci[:2],
                "to": solution_uci[2:4],
                "uci": solution_uci,
            },
            in_check=board_after.in_check(),
            checkmate=board_after.is_checkmate(),
            animate=True,
        )
        self.puzzle_feedback.setText(f"Lời giải: {result['solution_san']} ({result['solution_uci']}).")
        self.notifications.info(f"Lời giải là {result['solution_san']}.")

    def _next_puzzle(self) -> None:
        if not self._puzzles or self._current is None:
            return
        current_index = next(
            (index for index, item in enumerate(self._puzzles) if item.get("id") == self._current.get("id")),
            0,
        )
        next_index = (current_index + 1) % len(self._puzzles)
        self.list_widget.setCurrentRow(next_index)

    def _verify_current(self) -> None:
        puzzle = self._current
        if puzzle is None:
            return
        if self._verify_worker is not None and self._verify_worker.isRunning():
            return
        engine = self.engine_selector.current_engine()
        self.verify_label.setText(t("puzzle.verifying", engine=self.context.engine_label(engine)))
        from chess_project.desktop.workers.task_worker import TaskWorker

        def run() -> dict[str, Any]:
            return self.context.puzzles.verify_puzzle(
                str(puzzle["fen"]),
                engine_preference=engine,
                depth=5,
                movetime_ms=300,
                config_path=self.context.config_path,
            )

        worker = TaskWorker(run, parent=self)
        self._verify_worker = worker  # type: ignore[assignment]
        worker.finishedResult.connect(self._on_verify_result)
        worker.failed.connect(self._on_verify_failed)
        worker.start()

    def _on_verify_result(self, result: object) -> None:
        self._verify_worker = None
        if not isinstance(result, dict):
            return
        engine = self.context.engine_label(result.get("engine"))
        verified = bool(result.get("verified"))
        self.verify_label.setText(
            t(
                "puzzle.verify_result",
                engine=engine,
                message=result.get("message"),
                score=result.get("score_text") or "-",
            )
        )
        if verified:
            self.notifications.success(t("puzzle.valid", engine=engine))
        else:
            self.notifications.error(
                t("puzzle.invalid", engine=engine, message=result.get("message"))
            )
        if result.get("engine_message"):
            self.notifications.info(str(result["engine_message"]))

    def _on_verify_failed(self, message: str) -> None:
        self._verify_worker = None
        self.verify_label.setText(t("puzzle.verify_failed"))
        self.notifications.error(message)

    def _reseed_puzzles(self) -> None:
        engine = self.engine_selector.current_engine()
        self.verify_label.setText(
            t("puzzle.verifying_all", engine=self.context.engine_label(engine))
        )
        from chess_project.desktop.workers.task_worker import TaskWorker

        def run() -> dict[str, Any]:
            message = self.context.puzzles.seed_puzzles(
                engine_preference=engine, config_path=self.context.config_path
            )
            return {
                "count": len(self.context.puzzles.list_puzzles(limit=200)),
                "message": message,
            }

        worker = TaskWorker(run, parent=self)
        self._verify_worker = worker  # type: ignore[assignment]
        worker.finishedResult.connect(self._on_reseed_done)
        worker.failed.connect(self._on_verify_failed)
        worker.start()

    def _on_reseed_done(self, result: object) -> None:
        self._verify_worker = None
        if isinstance(result, dict):
            count = int(result.get("count") or 0)
            message = result.get("message")
        else:
            count = int(result or 0)
            message = None
        self.notifications.success(t("puzzle.reseeded", count=count))
        if message:
            self.notifications.info(str(message))
        self.refresh()


    # ------------------------------------------------------------------
    # Rush mode
    # ------------------------------------------------------------------
    def _start_rush(self) -> None:
        user_id = int(self.context.user["id"]) if self.context.user else None
        difficulty = self.difficulty_combo.currentData()
        try:
            session = self.context.puzzles.rush_session(user_id, difficulty, seconds=120, count=10)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._rush = session
        self._rush_index = 0
        self._rush_score = 0
        self._rush_remaining = int(session.get("seconds") or 120)
        self.rush_next_btn.setEnabled(True)
        self.rush_start_btn.setText("Bắt đầu lại")
        self._rush_timer.start()
        self._show_rush_puzzle()

    def _show_rush_puzzle(self) -> None:
        rush = self._rush
        if rush is None:
            return
        puzzles = rush.get("puzzles") or []
        if self._rush_index >= len(puzzles):
            self._finish_rush("Hoàn thành tất cả câu đố!")
            return
        puzzle = puzzles[self._rush_index]
        self._current_rush_puzzle = puzzle
        self._rush_started_at = time.time()
        self.rush_title.setText(str(puzzle.get("title") or "Câu đố"))
        self.rush_description.setText(
            f"{DIFFICULTY_LABELS.get(int(puzzle.get('difficulty') or 1), '?')} · {puzzle.get('theme')} · "
            f"{'Trắng' if puzzle.get('side_to_move') == 'white' else 'Đen'} đi. {puzzle.get('description')}"
        )
        self.rush_feedback.setText("")
        self.rush_board.set_orientation(puzzle.get("side_to_move") or "white")
        self.rush_board.set_human_color(puzzle.get("side_to_move") or "white")
        self.rush_board.set_position(
            str(puzzle["fen"]),
            legal_moves=legal_moves_for_fen(str(puzzle["fen"])),
            animate=False,
        )
        self._update_rush_labels()

    def _on_rush_move(self, uci: str) -> None:
        rush = self._rush
        puzzle = getattr(self, "_current_rush_puzzle", None)
        if rush is None or puzzle is None:
            return
        user_id = int(self.context.user["id"]) if self.context.user else None
        elapsed_ms = int((time.time() - getattr(self, "_rush_started_at", time.time())) * 1000)
        try:
            result = self.context.puzzles.submit_attempt(
                str(puzzle["id"]), uci, user_id=user_id, elapsed_ms=elapsed_ms
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        if result["solved"]:
            self._rush_score += 1
            self.rush_feedback.setText(f"Chính xác! {result['correct_san']} (+1 điểm)")
            fen_after = str(result.get("fen_after") or puzzle["fen"])
            board_after = Board(fen_after)
            self.rush_board.set_position(
                fen_after,
                legal_moves=legal_moves_for_fen(fen_after),
                last_move={"from": uci[:2], "to": uci[2:4], "uci": uci},
                in_check=board_after.in_check(),
                checkmate=board_after.is_checkmate(),
                animate=True,
            )
            self._rush_index += 1
            self._update_rush_labels()
            QTimer.singleShot(350, self._show_rush_puzzle)
        else:
            self.rush_feedback.setText("Chưa đúng. Hãy thử lại hoặc bỏ qua.")
            self.rush_board.set_position(
                str(puzzle["fen"]),
                legal_moves=legal_moves_for_fen(str(puzzle["fen"])),
                animate=False,
            )
            self.sound.play("click")

    def _skip_rush(self) -> None:
        if self._rush is None:
            return
        self._rush_index += 1
        self._update_rush_labels()
        self._show_rush_puzzle()

    def _tick_rush(self) -> None:
        if self._rush is None:
            return
        self._rush_remaining -= 1
        if self._rush_remaining <= 0:
            self._finish_rush("Hết giờ!")
            return
        self._update_rush_labels()

    def _update_rush_labels(self) -> None:
        minutes, seconds = divmod(max(0, self._rush_remaining), 60)
        self.rush_timer_label.setText(f"{minutes:02d}:{seconds:02d}")
        total = len((self._rush or {}).get("puzzles") or [])
        self.rush_score_label.setText(f"Điểm: {self._rush_score} · Câu {min(self._rush_index + 1, total)}/{total}")

    def _finish_rush(self, message: str) -> None:
        self._rush_timer.stop()
        self._rush = None
        self.rush_next_btn.setEnabled(False)
        self.rush_start_btn.setText("Bắt đầu lại")
        self.rush_feedback.setText(f"{message} Bạn đạt {self._rush_score} điểm.")
        self.rush_title.setText("Kết thúc lượt Rush")
        self.notifications.success(f"{message} Điểm: {self._rush_score}.")
        self._refresh_stats()

    # ------------------------------------------------------------------
    # Vision drills
    # ------------------------------------------------------------------
    def _new_vision_question(self) -> None:
        kind = str(self.vision_type.currentData() or "coordinate")
        if kind == "color":
            self._vision = self.context.vision.color_question()
        elif kind == "knight":
            self._vision = self.context.vision.knight_move_question()
        else:
            self._vision = self.context.vision.coordinate_question()
        self.vision_prompt.setText(str(self._vision["prompt"]))
        self.vision_feedback.setText("")
        self._clear_vision_options()
        for option in self._vision.get("options", []):
            button = QPushButton(str(option))
            button.setMinimumHeight(40)
            button.clicked.connect(lambda _checked=False, answer=str(option): self._answer_vision(answer))
            self.vision_options.addWidget(button)

    def _clear_vision_options(self) -> None:
        while self.vision_options.count():
            item = self.vision_options.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _answer_vision(self, answer: str) -> None:
        if self._vision is None:
            return
        correct = self.context.vision.check_answer(self._vision, answer)
        self._vision_total += 1
        if correct:
            self._vision_score += 1
            self.vision_feedback.setText(f"Chính xác! {self._vision.get('explanation')}")
            self.sound.play("check")
        else:
            self.vision_feedback.setText(
                f"Chưa đúng. Đáp án: {self._vision.get('answer')}. {self._vision.get('explanation')}"
            )
            self.sound.play("click")
        self.vision_score_label.setText(f"Đúng {self._vision_score}/{self._vision_total}")

    def shutdown(self) -> None:
        self._rush_timer.stop()
        if self._verify_worker is not None and self._verify_worker.isRunning():
            self._verify_worker.cancel()
            self._verify_worker.wait(800)
            if self._verify_worker.isRunning():
                self._verify_worker.terminate()
                self._verify_worker.wait(300)
        self._verify_worker = None


__all__ = ["PuzzlesPage"]
