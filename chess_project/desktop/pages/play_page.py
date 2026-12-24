"""Play page: bot, local friend and LAN games with clocks and review."""

from __future__ import annotations

import os
import time
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.config import apply_strength_to_settings
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.app.sound import SoundManager
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.dialogs import (
    GameOverDialog,
    NewGameDialog,
    REASON_LABELS,
    RESULT_LABELS,
)
from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.desktop.widgets.eval_bar import EvalBar
from chess_project.desktop.widgets.eval_graph import EvalGraph
from chess_project.desktop.widgets.move_list import MoveListWidget
from chess_project.desktop.widgets.player_bar import PlayerBar
from chess_project.desktop.widgets.utils import captured_pieces, legal_moves_for_fen, replay_position
from chess_project.desktop.workers.engine_worker import EngineWorker
from chess_project.desktop.workers.lan_worker import LanClientWorker, LanServerWorker
from chess_project.engine.analysis import CLASSIFICATION_VI
from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    engine_label,
    normalize_engine_name,
)
from chess_project.engine.constants import BLACK, START_FEN, WHITE
from chess_project.engine.openings import find_opening, is_book_move
from chess_project.i18n import t
from chess_project.services.bots import BOTS_BY_LEVEL, bot_search_limits, bot_strength
from chess_project.services.bot_timing import (
    BotMoveGate,
    TimingContext,
    compute_delay_ms,
    estimate_evaluation_swing,
)
from chess_project.services.game_service import GameError, GameSession


class PlayPage(QWidget):
    """Interactive game page using GameService as the single source of truth."""

    gameFinished = pyqtSignal(dict)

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

        self.session: GameSession | None = None
        self._session_id: int | None = None
        self._view_ply: int | None = None
        self._review: dict[str, Any] | None = None
        self._hint_step = 0
        self._hint_data: dict[str, Any] | None = None
        self._bot_thinking = False
        self._bot_started_at: float | None = None
        self._bot_gate: BotMoveGate | None = None
        self._bot_pending_result: dict[str, Any] | None = None
        self._bot_request_seq = 0
        self._bot_worker: EngineWorker | None = None
        self._hint_worker: EngineWorker | None = None
        self._eval_worker: EngineWorker | None = None
        self._review_worker: EngineWorker | None = None
        self._lan_server: LanServerWorker | None = None
        self._lan_client: LanClientWorker | None = None
        self._lan_mode: str | None = None
        self._lan_color = "white"
        self._start_fen = START_FEN
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(100)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._auto_play_timer = QTimer(self)
        self._auto_play_timer.setInterval(850)
        self._auto_play_timer.timeout.connect(self._auto_step)
        self._bot_delay_timer = QTimer(self)
        self._bot_delay_timer.setSingleShot(True)
        self._bot_delay_timer.timeout.connect(self._emit_pending_bot_move)
        self._eval_delay = QTimer(self)
        self._eval_delay.setSingleShot(True)
        self._eval_delay.setInterval(180)
        self._eval_delay.timeout.connect(self._start_eval)
        self._reaction_pending: str | None = None
        self._focused = False

        self._build_ui()
        self.board.soundCue.connect(self.sound.play)
        self.refresh_engines()
        self._start_quick_game()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.focus_bar = QFrame()
        self.focus_bar.setObjectName("CardFlat")
        focus_layout = QHBoxLayout(self.focus_bar)
        focus_layout.setContentsMargins(12, 8, 12, 8)
        self.focus_label = QLabel("Chế độ tập trung · Nhấn Z để thoát")
        self.focus_label.setObjectName("Accent")
        exit_focus = QPushButton("Thoát tập trung")
        exit_focus.clicked.connect(self.toggle_focus_mode)
        focus_layout.addWidget(self.focus_label)
        focus_layout.addStretch(1)
        focus_layout.addWidget(exit_focus)
        self.focus_bar.setVisible(False)
        root.addWidget(self.focus_bar)

        self.body = QWidget()
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(16, 12, 16, 14)
        body_layout.setSpacing(14)
        root.addWidget(self.body, 1)

        self.board_column = QWidget()
        board_col = QVBoxLayout(self.board_column)
        board_col.setContentsMargins(0, 0, 0, 0)
        board_col.setSpacing(8)

        self.top_player = PlayerBar()
        board_col.addWidget(self.top_player)

        board_row = QHBoxLayout()
        board_row.setSpacing(10)
        self.eval_bar = EvalBar()
        board_row.addWidget(self.eval_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        self.board = BoardWidget()
        self.board.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.board.setMinimumSize(430, 430)
        board_row.addWidget(self.board, 1)
        board_col.addLayout(board_row, 1)

        self.bottom_player = PlayerBar()
        board_col.addWidget(self.bottom_player)

        controls = QFrame()
        controls.setObjectName("CardFlat")
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(8, 7, 8, 7)
        controls_layout.setSpacing(6)
        self.new_game_btn = QPushButton("Ván mới")
        self.new_game_btn.setObjectName("Primary")
        self.hint_btn = QPushButton("Gợi ý (H)")
        self.takeback_btn = QPushButton("Hoàn nước")
        self.draw_btn = QPushButton("Xin hòa")
        self.resign_btn = QPushButton("Xin thua")
        self.resign_btn.setObjectName("Danger")
        self.flip_btn = QPushButton("Lật bàn (X)")
        self.focus_btn = QPushButton("Tập trung (Z)")
        for button in (
            self.new_game_btn,
            self.hint_btn,
            self.takeback_btn,
            self.draw_btn,
            self.resign_btn,
            self.flip_btn,
            self.focus_btn,
        ):
            controls_layout.addWidget(button)
        board_col.addWidget(controls)

        self.hint_label = QLabel("Nhấn Gợi ý hoặc H: lần đầu đánh dấu quân, lần hai hiện mũi tên và giải thích.")
        self.hint_label.setObjectName("Faint")
        self.hint_label.setWordWrap(True)
        board_col.addWidget(self.hint_label)

        self.mode_label = QLabel("")
        self.mode_label.setObjectName("Faint")
        self.mode_label.setWordWrap(True)
        board_col.addWidget(self.mode_label)

        body_layout.addWidget(self.board_column, 1)

        self.side_panel = QFrame()
        self.side_panel.setObjectName("Panel")
        self.side_panel.setMinimumWidth(350)
        self.side_panel.setMaximumWidth(440)
        side_layout = QVBoxLayout(self.side_panel)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(8)

        header = QHBoxLayout()
        header_title = QLabel("VÁN ĐẤU")
        header_title.setObjectName("SectionTitle")
        header.addWidget(header_title)
        header.addStretch(1)
        self.live_engine_label = QLabel("Bộ máy: Mô hình gốc")
        self.live_engine_label.setObjectName("EngineBadge")
        header.addWidget(self.live_engine_label)
        self.eval_label = QLabel("Đánh giá: 0.00")
        self.eval_label.setObjectName("Faint")
        header.addWidget(self.eval_label)
        side_layout.addLayout(header)

        self.engine_selector = EngineSelector(
            self.context.engines,
            selected=self.context.default_engine,
            compact=True,
        )
        self.engine_selector.setToolTip(
            "Chỉ đổi được giữa ván trong chế độ luyện tập hoặc phân tích, không đổi trong ván xếp hạng."
        )
        side_layout.addWidget(self.engine_selector)

        self.status_label = QLabel("Chọn Ván mới để bắt đầu.")
        self.status_label.setObjectName("Accent")
        self.status_label.setWordWrap(True)
        side_layout.addWidget(self.status_label)

        self.move_list = MoveListWidget()
        side_layout.addWidget(self.move_list, 1)

        self.coach_box = QFrame()
        self.coach_box.setObjectName("CoachBox")
        coach_layout = QVBoxLayout(self.coach_box)
        coach_layout.setContentsMargins(10, 9, 10, 9)
        coach_layout.setSpacing(4)
        coach_title = QLabel("HUẤN LUYỆN VIÊN")
        coach_title.setObjectName("SectionTitle")
        self.coach_label = QLabel("Chơi một nước để nhận nhận xét ngắn gọn.")
        self.coach_label.setWordWrap(True)
        self.coach_label.setObjectName("Muted")
        coach_layout.addWidget(coach_title)
        coach_layout.addWidget(self.coach_label)
        side_layout.addWidget(self.coach_box)

        self.review_summary = QLabel("")
        self.review_summary.setObjectName("Mono")
        self.review_summary.setWordWrap(True)
        self.review_summary.setVisible(False)
        side_layout.addWidget(self.review_summary)
        self.eval_graph = EvalGraph()
        self.eval_graph.setVisible(False)
        side_layout.addWidget(self.eval_graph)

        body_layout.addWidget(self.side_panel)

        # Signal wiring
        self.new_game_btn.clicked.connect(self.open_new_game_dialog)
        self.hint_btn.clicked.connect(self.handle_hint_key)
        self.takeback_btn.clicked.connect(self.takeback)
        self.draw_btn.clicked.connect(self.offer_draw)
        self.resign_btn.clicked.connect(self.resign)
        self.flip_btn.clicked.connect(self.flip_board)
        self.focus_btn.clicked.connect(self.toggle_focus_mode)
        self.engine_selector.engineChanged.connect(self._on_engine_selected)
        self.board.moveRequested.connect(self._on_move_requested)
        self.board.premoveRequested.connect(self._on_premove_requested)
        self.board.squareClicked.connect(self._on_square_clicked)
        self.move_list.plySelected.connect(self._show_ply)
        self.move_list.firstRequested.connect(lambda: self._show_ply(0))
        self.move_list.previousRequested.connect(self._previous_ply)
        self.move_list.nextRequested.connect(self._next_ply)
        self.move_list.lastRequested.connect(lambda: self._show_ply(self._last_ply()))
        self.move_list.playPauseRequested.connect(self._toggle_auto_play)
        self.move_list.bestRequested.connect(self._show_best_move)
        self.move_list.followUpRequested.connect(self._show_follow_up)
        self.move_list.nextReviewRequested.connect(self._next_review_moment)
        self.move_list.momentSelected.connect(self._show_ply)

    # ------------------------------------------------------------------
    # Preferences and engine selection
    # ------------------------------------------------------------------
    def refresh_engines(self) -> None:
        engines = self.context.refresh_engines()
        self.engine_selector.set_engines(engines, selected=self.context.default_engine)
        self._apply_engine_selector_state()

    def apply_settings(self) -> None:
        settings = self.context.settings
        self.board.set_board_theme(settings.board_theme)
        self.board.set_piece_set(settings.piece_set)
        self.board.set_coordinates(settings.show_coordinates)
        self.board.set_animation_mode(settings.animation_mode if settings.animation else "off")
        self.board.set_particles_enabled(settings.particles)
        self.board.set_auto_promote(settings.auto_promote)
        self.move_list.set_piece_set(settings.piece_set)
        self.sound.set_enabled(settings.sound)
        if self.session is not None:
            self._sync_board_state(animate=False)

    def _apply_engine_selector_state(self) -> None:
        session = self.session
        can_switch = session is None or (not session.rated and session.mode in {"practice", "analysis"})
        self.engine_selector.setEnabled(can_switch)
        if session is not None and session.mode in {"bot", "practice"} and not can_switch:
            self.engine_selector.select(session.engine_used)

    def _on_engine_selected(self, engine: str) -> None:
        if self.session is None:
            return
        session = self.session
        if self._session_id is None:
            if session.mode in {"analysis", "practice"}:
                session.engine_used = engine
                session.bot_engine = engine
                self.live_engine_label.setText(f"Bộ máy: {self.context.engine_label(engine)}")
                self.move_list.set_engine(self.context.engine_label(engine))
                if session.history_uci:
                    self.start_review(engine)
            else:
                self.engine_selector.select(session.engine_used)
            return
        if session.rated:
            self.notifications.error("Không thể đổi engine trong ván đấu xếp hạng.")
            self.engine_selector.select(session.engine_used)
            return
        if session.mode not in {"practice", "analysis"}:
            if session.mode in {"bot"}:
                self.notifications.info(
                    "Đổi engine giữa ván chỉ áp dụng ở chế độ luyện tập; hãy tạo ván luyện tập mới."
                )
            self.engine_selector.select(session.engine_used)
            return
        try:
            data = self.context.games.set_engine(
                self._session_id,
                engine,
                config_path=self.context.config_path,
                binary=self.context.selected_stockfish_binary(),
            )
        except GameError as exc:
            self.notifications.error(str(exc))
            self.engine_selector.select(session.engine_used)
            return
        self.session = self.context.games.get_session(self._session_id)
        self.live_engine_label.setText(f"Bộ máy: {self.context.engine_label(data.get('engine_used'))}")
        self.move_list.set_engine(self.context.engine_label(data.get("engine_used")))
        self.notifications.success(
            f"Đã chuyển engine sang {self.context.engine_label(data.get('engine_used'))}."
        )
        self._evaluate_current()

    # ------------------------------------------------------------------
    # Game lifecycle
    # ------------------------------------------------------------------
    def _start_quick_game(self) -> None:
        self._begin_new_game(
            {
                "mode": "bot",
                "bot_level": 3,
                "engine": self.context.default_engine,
                "opponent_name": "Bot",
                "time_control": "rapid",
                "initial_seconds": 600,
                "increment_seconds": 5,
                "color": "white",
                "variant": "standard",
                "rated": False,
            }
        )

    def open_new_game_dialog(self) -> None:
        dialog = NewGameDialog(self.context, self)
        if dialog.exec() != NewGameDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        self._persist_new_game_choices(values)
        self._begin_new_game(values)

    def _persist_new_game_choices(self, values: dict[str, Any]) -> None:
        settings = self.context.settings
        engine = str(values.get("engine") or "").strip().lower()
        if engine == "auto":
            settings.analysis_engine = "auto"
        elif normalize_engine_name(engine) == STOCKFISH_ENGINE:
            settings.analysis_engine = STOCKFISH_ENGINE
        elif engine == ORIGINAL_MODEL:
            settings.analysis_engine = ORIGINAL_MODEL
        try:
            settings.bot_level = max(1, min(8, int(values.get("bot_level") or settings.bot_level or 3)))
        except (TypeError, ValueError):
            pass
        binary = str(values.get("engine_binary") or "").strip()
        if binary:
            settings.stockfish_binary = binary
        version = str(values.get("stockfish_version") or "").strip()
        if version:
            settings.stockfish_version = version
        if values.get("strength_customized", True):
            apply_strength_to_settings(settings, values.get("strength"))
        self.context.save_preferences()

    def _begin_new_game(self, values: dict[str, Any]) -> None:
        self._stop_workers()
        self._stop_lan()
        mode = str(values.get("mode") or "bot")
        user_id = int(self.context.user["id"]) if self.context.user else None
        user_name = str(self.context.user.get("display_name") or self.context.user.get("username")) if self.context.user else "Khách"
        if mode in {"lan_host", "lan_join"}:
            self._begin_lan_game(values, user_name)
            return
        service_mode = mode if mode in {"bot", "practice", "local"} else "bot"
        engine = str(values.get("engine") or self.context.default_engine)
        if mode == "local":
            engine = ORIGINAL_MODEL
        strength_choice = values.get("strength")
        strength_customized = bool(values.get("strength_customized", True))
        if not strength_customized:
            strength_choice = None
        elif strength_choice is None and mode not in {"bot", "practice"}:
            strength_choice = self.context.strength_defaults()
        try:
            session = self.context.games.create_game(
                mode=service_mode,
                variant=str(values.get("variant") or "standard"),
                time_control=str(values.get("time_control") or "rapid"),
                bot_level=int(values.get("bot_level") or 3),
                user_id=user_id,
                user_name=user_name,
                opponent_name=str(values.get("opponent_name") or "Bạn bè"),
                color=str(values.get("color") or "white"),
                rated=bool(values.get("rated")) and mode == "bot",
                initial_seconds=int(values.get("initial_seconds") or 600),
                increment_seconds=int(values.get("increment_seconds") or 0),
                engine=engine,
                engine_binary=str(values.get("engine_binary") or self.context.selected_stockfish_binary() or ""),
                strength=strength_choice,
                config_path=self.context.config_path,
                start_fen=str(values.get("start_fen") or START_FEN),
            )
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.session = session
        if session.fallback_message:
            self.notifications.info(str(session.fallback_message))
        self._session_id = int(session.id or 0)
        self._start_fen = str(values.get("start_fen") or START_FEN)
        self._review = None
        self._view_ply = None
        self._hint_step = 0
        self._hint_data = None
        self._bot_thinking = False
        self._reset_review_ui()
        self.engine_selector.select(session.engine_used)
        self._apply_engine_selector_state()
        self.live_engine_label.setText(f"Bộ máy: {self.context.engine_label(session.engine_used)}")
        self.board.clear_annotations()
        self.board.clear_hint()
        self.board.clear_classifications()
        self.board.set_orientation(session.human_color if mode in {"bot", "practice"} else "white")
        self.board.set_human_color(session.human_color)
        self.board.set_premove_enabled(mode in {"bot", "practice"})
        self.board.set_interactive(True)
        self.eval_bar.set_score(0, None, animate=False)
        self.eval_label.setText("Đánh giá: 0.00")
        self.hint_label.setText("Nhấn Gợi ý hoặc H để xem gợi ý hai bước.")
        self.coach_label.setText("Ván mới bắt đầu. Chúc bạn chơi tốt!")
        self._update_mode_label()
        self._sync_board_state(animate=False)
        self._refresh_players()
        self._refresh_move_list()
        self._set_clocks_active()
        self._clock_timer.start()
        self._evaluate_current()
        self.status_label.setText("Lượt của bạn." if self._is_human_turn() else "Đang chờ đối thủ...")
        if self._should_bot_move():
            self._request_bot_move()

    def start_practice_drill(self, drill: dict[str, Any]) -> None:
        """Start an endgame practice game from a LearningService drill."""
        self._begin_new_game(
            {
                "mode": "practice",
                "bot_level": int(drill.get("bot_level") or 2),
                "engine": self.context.default_engine,
                "opponent_name": str(drill.get("title") or "Luyện tàn cuộc"),
                "time_control": "rapid",
                "initial_seconds": 900,
                "increment_seconds": 0,
                "color": "white",
                "variant": "standard",
                "rated": False,
                "start_fen": str(drill.get("fen") or START_FEN),
            }
        )
        self.notifications.info(
            f"Bắt đầu luyện tàn cuộc: {drill.get('title')}. {drill.get('tip') or ''}"
        )

    def load_saved_game(self, game_id: int, *, auto_review: bool = True) -> bool:
        """Load a saved game from SQLite into the board for review or replay."""
        import json

        from chess_project.engine.board import Board

        row = self.context.db.fetch_one("SELECT * FROM games WHERE id = ?", (game_id,))
        if row is None:
            self.notifications.error("Không tìm thấy ván đã lưu.")
            return False
        self._stop_workers()
        self._stop_lan()
        start_fen = str(row["start_fen"] or START_FEN)
        try:
            board = Board(start_fen)
            moves_uci = [str(item) for item in json.loads(row["moves_uci"] or "[]")]
            moves_san: list[str] = []
            for uci in moves_uci:
                move = board.parse_uci(uci)
                moves_san.append(board.move_to_san(move))
                board.make_move(move)
        except Exception as exc:
            self.notifications.error(f"Không tải được ván: {exc}")
            return False
        session = GameSession(
            id=game_id,
            board=board,
            mode="analysis",
            variant=str(row["variant"] or "standard"),
            time_control=str(row["time_control"] or "rapid"),
            initial_seconds=int(row["initial_seconds"] or 600),
            increment_seconds=int(row["increment_seconds"] or 0),
            white_name=str(row["white_name"] or "Trắng"),
            black_name=str(row["black_name"] or "Đen"),
            white_elo=int(row["white_elo"] or 1200),
            black_elo=int(row["black_elo"] or 1200),
            engine_used=str(row["engine_used"] or ORIGINAL_MODEL),
            bot_engine=str(row["engine_used"] or ORIGINAL_MODEL),
            history_uci=moves_uci,
            history_san=moves_san,
            white_time_ms=int(row["white_time_ms"] or 0),
            black_time_ms=int(row["black_time_ms"] or 0),
            result=str(row["result"] or "*"),
            result_reason=str(row["result_reason"] or ""),
            finished=True,
            hint_enabled=True,
            human_color="white",
            rated=False,
        )
        self.session = session
        self._session_id = None
        self._start_fen = start_fen
        self._view_ply = None
        self._hint_step = 0
        self._hint_data = None
        self._bot_thinking = False
        self._reset_review_ui()
        self._clock_timer.stop()
        self._auto_play_timer.stop()
        self.board.clear_annotations()
        self.board.clear_hint()
        self.board.clear_classifications()
        self.board.set_orientation("white")
        self.board.set_human_color("white")
        self.board.set_premove_enabled(False)
        self.board.set_interactive(False)
        self.engine_selector.select(session.engine_used)
        self._apply_engine_selector_state()
        self.live_engine_label.setText(f"Bộ máy: {self.context.engine_label(session.engine_used)}")
        self._update_mode_label()
        self._sync_board_state(animate=False)
        self._refresh_move_list()
        self._refresh_players()
        self.status_label.setText(
            f"Đang xem lại ván đã lưu · {RESULT_LABELS.get(session.result, session.result)}"
        )
        self._evaluate_current()
        if auto_review and moves_uci:
            self.start_review(session.engine_used)
        return True

    def _update_mode_label(self) -> None:
        session = self.session
        if session is None:
            self.mode_label.setText("")
            return
        mode_names = {
            "bot": "Chơi với máy",
            "practice": "Luyện tập (có thể đổi engine)",
            "local": "Hai người cùng máy",
            "online": "Trực tuyến",
            "analysis": "Phân tích",
        }
        variant_names = {
            "standard": "Cờ tiêu chuẩn",
            "chess960": "Chess960",
            "solo": "Solo",
            "king-of-the-hill": "King of the Hill",
        }
        rated = " · Xếp hạng" if session.rated else " · Không xếp hạng"
        lan = ""
        if self._lan_mode == "host":
            lan = " · Phòng LAN (máy chủ)"
        elif self._lan_mode == "client":
            lan = " · Phòng LAN (máy khách)"
        self.mode_label.setText(
            f"{mode_names.get(session.mode, session.mode)} · {variant_names.get(session.variant, session.variant)}"
            f" · {session.initial_seconds // 60}+{session.increment_seconds}{rated}{lan}"
        )

    def _sync_board_state(self, *, animate: bool = True, view_ply: int | None = None) -> None:
        session = self.session
        if session is None:
            return
        if view_ply is None:
            fen = session.fen
            legal = session.to_dict().get("legal_moves", [])
            last_move = self._last_move_dict()
            ply_index = len(session.history_uci) - 1
        else:
            board, last_move = replay_position(self._start_fen, session.history_uci, view_ply)
            fen = board.fen()
            legal = []
            if view_ply == len(session.history_uci) - 1:
                legal = session.to_dict().get("legal_moves", [])
            ply_index = view_ply
        in_check = False
        try:
            in_check = session.board.in_check()
        except Exception:
            in_check = False
        if view_ply is not None:
            from chess_project.engine.board import Board

            in_check = Board(fen).in_check()
        self.board.set_position(
            fen,
            legal_moves=legal,
            last_move=last_move,
            in_check=in_check,
            checkmate=bool(
                view_ply is None
                and session.finished
                and session.result_reason == "checkmate"
            ),
            premove=session.premove if view_ply is None else None,
            animate=animate and view_ply is None,
        )
        self._view_ply = None if view_ply is None else ply_index
        self._refresh_captured_for_view(fen)
        self._refresh_players()

    def _last_move_dict(self) -> dict[str, str] | None:
        session = self.session
        if session is None or not session.history_uci:
            return None
        uci = session.history_uci[-1]
        san = session.history_san[-1] if session.history_san else ""
        return {"from": uci[:2], "to": uci[2:4], "uci": uci, "san": san}

    def _refresh_captured_for_view(self, fen: str) -> None:
        from chess_project.engine.board import Board

        try:
            board = Board(fen)
        except ValueError:
            board = self.session.board if self.session else Board(START_FEN)
        captured = captured_pieces(board)
        piece_set = self.context.settings.piece_set
        # White captured black pieces, black captured white pieces.
        white_captured = [piece.lower() for piece in captured["white"]]
        black_captured = [piece.upper() for piece in captured["black"]]
        if self.board.orientation == "white":
            self.top_player.set_captured(black_captured, piece_set)
            self.bottom_player.set_captured(white_captured, piece_set)
        else:
            self.top_player.set_captured(white_captured, piece_set)
            self.bottom_player.set_captured(black_captured, piece_set)

    def _refresh_players(self) -> None:
        session = self.session
        if session is None:
            return
        orientation = self.board.orientation
        is_bot_game = session.mode in {"bot", "practice"}
        white = {
            "name": session.white_name,
            "elo": session.white_elo,
            "color": "white",
            "is_bot": is_bot_game and session.human_color != "white",
        }
        black = {
            "name": session.black_name,
            "elo": session.black_elo,
            "color": "black",
            "is_bot": is_bot_game and session.human_color != "black",
        }
        top, bottom = (black, white) if orientation == "white" else (white, black)
        self.top_player.set_player(
            top["name"], top["elo"], top["color"], is_bot=top["is_bot"]
        )
        self.bottom_player.set_player(
            bottom["name"], bottom["elo"], bottom["color"], is_bot=bottom["is_bot"]
        )
        now = time.time()
        white_ms = session.remaining_ms(WHITE, now)
        black_ms = session.remaining_ms(BLACK, now)
        turn = session.turn
        self.top_player.set_clock(
            white_ms if top["color"] == "white" else black_ms,
            not session.finished and turn == top["color"],
        )
        self.bottom_player.set_clock(
            white_ms if bottom["color"] == "white" else black_ms,
            not session.finished and turn == bottom["color"],
        )
        self.top_player.set_thinking(bool(top["is_bot"] and self._bot_thinking))
        self.bottom_player.set_thinking(bool(bottom["is_bot"] and self._bot_thinking))

    def _refresh_move_list(self) -> None:
        session = self.session
        if session is None:
            return
        opening = find_opening(session.history_uci)
        moves: list[dict[str, Any]] = []
        for index, san in enumerate(session.history_san):
            classification = None
            if self._review and index < len(self._review.get("moves", [])):
                classification = self._review["moves"][index].get("classification")
            moves.append(
                {
                    "ply": index + 1,
                    "san": san,
                    "uci": session.history_uci[index] if index < len(session.history_uci) else "",
                    "classification": classification,
                }
            )
        active = (self._view_ply + 1) if self._view_ply is not None else len(moves)
        self.move_list.set_moves(
            moves,
            active_ply=active,
            engine_label=self.context.engine_label(session.engine_used),
            opening=opening.name if opening else None,
        )

    def _set_clocks_active(self) -> None:
        self._refresh_players()

    # ------------------------------------------------------------------
    # Moves, premove, hints
    # ------------------------------------------------------------------
    def _is_human_turn(self) -> bool:
        session = self.session
        if session is None or session.finished:
            return False
        if session.mode in {"bot", "practice"}:
            return session.turn == session.human_color
        if session.mode == "local":
            return True
        if self._lan_mode:
            return session.turn == self._lan_color
        return True

    def _should_bot_move(self) -> bool:
        session = self.session
        if session is None or session.finished:
            return False
        if session.mode not in {"bot", "practice"}:
            return False
        return session.turn != session.human_color

    def _on_move_requested(self, uci: str) -> None:
        session = self.session
        if session is None or self._session_id is None or session.finished:
            return
        if self._view_ply is not None:
            self._show_ply(len(session.history_uci) - 1)
        if self._lan_mode == "client":
            self._lan_send_move(uci)
            return
        if self._lan_mode == "host":
            self._lan_send_move(uci)
            return
        try:
            data = self.context.games.make_move(self._session_id, uci)
        except GameError as exc:
            self.notifications.error(str(exc))
            self._sync_board_state(animate=False)
            return
        self.session = self.context.games.get_session(self._session_id)
        self._after_move(data, uci)

    def _after_move(self, data: dict[str, Any], uci: str) -> None:
        session = self.session
        if session is None:
            return
        self._hint_step = 0
        self._hint_data = None
        self.board.clear_hint()
        self._view_ply = None
        self._sync_board_state(animate=True)
        self._refresh_move_list()
        self._evaluate_current()
        self._check_pending_premove()
        if session.finished:
            self._finish_game()
            return
        self.status_label.setText("Lượt của bạn." if self._is_human_turn() else "Đang chờ đối thủ...")
        if self._should_bot_move():
            self._request_bot_move()
        if session.pending_draw_offer is not None and not self._should_bot_move():
            self._ask_draw_response()

    def _play_move_sound(self, uci: str) -> None:
        session = self.session
        if session is None:
            return
        last_san = session.history_san[-1] if session.history_san else ""
        if session.finished:
            self.sound.play("end")
        elif "+" in last_san or "#" in last_san:
            self.sound.play("check")
        elif last_san.startswith("O-O"):
            self.sound.play("castle")
        elif self._was_capture(uci):
            self.sound.play("capture")
        else:
            self.sound.play("move")

    def _was_capture(self, uci: str) -> bool:
        session = self.session
        if session is None or len(session.board.history) < 2:
            return False
        try:
            return session.board.history[-1].captured_piece >= 0
        except Exception:
            return False

    def _on_premove_requested(self, uci: str) -> None:
        session = self.session
        if session is None or self._session_id is None:
            return
        if session.mode not in {"bot", "practice"}:
            self.notifications.info("Premove chỉ khả dụng khi chơi với máy.")
            return
        if len(uci) < 4:
            return
        try:
            self.context.games.set_premove(self._session_id, uci)
        except GameError:
            return
        self.board.set_premove(uci)
        self.notifications.info(f"Đã đặt premove {uci[:2]}→{uci[2:4]}. Nước sẽ tự đi khi đến lượt.")

    def _check_pending_premove(self) -> None:
        session = self.session
        if session is None or self._session_id is None or not session.premove:
            return
        premove = session.premove
        if session.finished or session.turn != session.human_color:
            return
        self.context.games.set_premove(self._session_id, None)
        try:
            move = session.board.parse_uci(premove)
        except ValueError:
            self.board.set_premove(None)
            return
        self.board.set_premove(None)
        try:
            data = self.context.games.make_move(self._session_id, session.board.uci_for_move(move))
        except GameError:
            return
        self.session = self.context.games.get_session(self._session_id)
        self._after_move(data, premove)

    def request_hint(self) -> None:
        session = self.session
        if session is None or session.finished:
            self.notifications.info("Chưa có ván đang chơi.")
            return
        if not session.hint_enabled:
            self.notifications.error("Gợi ý bị khóa trong ván đấu với người.")
            self.hint_label.setText("Gợi ý bị khóa trong ván đấu với người.")
            return
        if self._view_ply is not None:
            self._show_ply(len(session.history_uci) - 1)
        if self._hint_worker is not None and self._hint_worker.isRunning():
            return
        self.hint_label.setText("Đang tính gợi ý bằng engine...")
        task = {
            "mode": "hint",
            "engine": session.engine_used,
            "binary": session.engine_binary,
            "strength": session.strength,
            "fen": session.fen,
            "chess960": session.board.chess960,
            "depth": 4,
            "movetime_ms": 400,
            "multipv": 3,
        }
        worker = EngineWorker(task, config_path=self.context.config_path, parent=self)
        self._hint_worker = worker
        worker.finishedResult.connect(self._on_hint_result)
        worker.failed.connect(self._on_hint_failed)
        worker.start()

    def _on_hint_result(self, result: dict[str, Any]) -> None:
        self._hint_worker = None
        session = self.session
        if session is None or session.finished:
            return
        self._hint_data = result
        self._hint_step = 1
        from_square = str(result.get("from") or "")
        if not from_square and result.get("best_uci"):
            from_square = str(result["best_uci"])[:2]
        self.board.set_hint_piece(from_square)
        engine = self.context.engine_label(result.get("engine"))
        self.hint_label.setText(
            f"Gợi ý bước 1/2 ({engine}): hãy chú ý quân ở ô {from_square}. "
            "Nhấn Gợi ý lần nữa để xem ô đích, mũi tên và giải thích."
        )
        self.notifications.info(f"Gợi ý bởi {engine}: đã đánh dấu quân cần đi.")
        if result.get("fallback_message"):
            self.notifications.info(str(result["fallback_message"]))

    def _on_hint_failed(self, message: str) -> None:
        self._hint_worker = None
        self.hint_label.setText("Không thể tính gợi ý.")
        self.notifications.error(message)

    def request_hint_second_step(self) -> None:
        if self._hint_step == 1 and self._hint_data:
            data = self._hint_data
            self._hint_step = 2
            from_square = str(data.get("from") or "")
            to_square = str(data.get("to") or "")
            if (not from_square or not to_square) and data.get("best_uci"):
                from_square = str(data["best_uci"])[:2]
                to_square = str(data["best_uci"])[2:4]
            self.board.set_hint_piece(None)
            self.board.set_hint(
                {
                    "from": from_square,
                    "to": to_square,
                }
            )
            engine = self.context.engine_label(data.get("engine"))
            explanation = str(data.get("explanation") or "Hãy cải thiện vị trí quân.")
            top_moves = data.get("top_moves") or []
            lines = [f"{engine}: {explanation}"]
            for index, item in enumerate(top_moves[:3]):
                lines.append(
                    f"{index + 1}. {item.get('san') or item.get('uci')} ({item.get('score_text') or ''})"
                )
            self.hint_label.setText("\n".join(lines))
            self.coach_label.setText(explanation)
            self.notifications.success(
                f"Gợi ý ({engine}): {data.get('san') or data.get('best_uci')} · {from_square}→{to_square}"
            )
            return
        self.request_hint()

    def handle_hint_key(self) -> None:
        if self._hint_step == 1:
            self.request_hint_second_step()
        else:
            self.request_hint()

    # ------------------------------------------------------------------
    # Bot, LAN, clocks
    # ------------------------------------------------------------------
    def _cancel_pending_bot_move(self) -> None:
        self._bot_delay_timer.stop()
        self._bot_gate = None
        self._bot_pending_result = None
        self._bot_started_at = None
        self._bot_thinking = False
        self._bot_request_seq += 1
        if hasattr(self, "top_player"):
            self.top_player.set_thinking(False)
            self.bottom_player.set_thinking(False)

    def _cancel_bot_move(self) -> None:
        self._cancel_pending_bot_move()
        worker = self._bot_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(1200)
            if worker.isRunning():
                worker.terminate()
                worker.wait(300)
        self._bot_worker = None

    def _compute_bot_delay(self, context: TimingContext, profile: Any) -> int:
        if os.environ.get("NEON_CHESS_BOT_DELAY_ZERO") == "1":
            return 0
        return compute_delay_ms(
            context,
            personality=getattr(profile, "personality", "balanced"),
            speed=self.context.settings.bot_speed,
            seed=self.context.settings.bot_seed,
        )

    def _request_bot_move(self) -> None:
        session = self.session
        if session is None or self._bot_thinking or self._session_id is None:
            return
        if not self._should_bot_move():
            return
        self._bot_thinking = True
        self._bot_started_at = time.monotonic()
        self._bot_gate = None
        self._bot_pending_result = None
        self._bot_delay_timer.stop()
        self._bot_request_seq += 1
        request_id = self._bot_request_seq
        self.status_label.setText(f"{t('bot.thinking')}...")
        self._refresh_players()
        profile = BOTS_BY_LEVEL.get(session.bot_level or 3, BOTS_BY_LEVEL[3])
        effective_strength = bot_strength(profile, session.strength or None)
        depth, movetime_ms = bot_search_limits(profile, effective_strength)
        task = {
            "mode": "best_move",
            "engine": session.bot_engine or session.engine_used,
            "binary": session.engine_binary,
            "fen": session.fen,
            "chess960": session.board.chess960,
            "level": profile.level,
            "elo": profile.elo,
            "depth": depth,
            "movetime_ms": movetime_ms,
            "strength": effective_strength.to_dict(),
            "threads": effective_strength.threads,
            "hash_mb": effective_strength.hash_mb,
        }
        worker = EngineWorker(task, config_path=self.context.config_path, parent=self)
        self._bot_worker = worker
        worker.finishedResult.connect(lambda result, rid=request_id: self._on_bot_result(result, rid))
        worker.failed.connect(lambda message, rid=request_id: self._on_bot_failed(message, rid))
        worker.start()

    def _on_bot_result(self, result: dict[str, Any], request_id: int | None = None) -> None:
        if request_id is not None and request_id != self._bot_request_seq:
            return
        self._bot_worker = None
        session = self.session
        if (
            session is None
            or self._session_id is None
            or session.finished
            or not self._should_bot_move()
        ):
            self._cancel_pending_bot_move()
            return
        if result.get("fallback_message"):
            self.notifications.info(str(result["fallback_message"]))
        move_uci = str(result.get("best_move") or "")
        if not move_uci:
            self._cancel_pending_bot_move()
            self.status_label.setText(t("game.bot_error"))
            self.notifications.error(t("game.bot_no_move"))
            return
        now = time.monotonic()
        started_at = self._bot_started_at if self._bot_started_at is not None else now
        elapsed_ms = max(0, int((now - started_at) * 1000))
        bot_color = BLACK if session.turn == "black" else WHITE
        remaining_ms = session.remaining_ms(bot_color, time.time())
        profile = BOTS_BY_LEVEL.get(session.bot_level or 3, BOTS_BY_LEVEL[3])
        context = TimingContext.from_board(
            session.board,
            move_uci,
            time_control=session.time_control,
            remaining_ms=remaining_ms,
            initial_ms=max(1, session.initial_seconds) * 1000,
            increment_ms=session.increment_seconds * 1000,
            history_uci=list(session.history_uci),
            evaluation_swing_cp=estimate_evaluation_swing(result.get("lines") or []),
            is_book_move=is_book_move(list(session.history_uci) + [move_uci]),
        )
        delay_ms = self._compute_bot_delay(context, profile)
        gate = BotMoveGate(delay_ms, move_uci)
        self._bot_gate = gate
        self._bot_pending_result = result
        immediate = gate.engine_finished(now, elapsed_ms=elapsed_ms)
        if immediate:
            self._apply_bot_move(immediate, result)
            return
        ready_at = gate.pending.ready_at or now
        wait_ms = max(1, int((ready_at - now) * 1000) + 2)
        self._bot_delay_timer.start(wait_ms)

    def _emit_pending_bot_move(self) -> None:
        gate = self._bot_gate
        result = self._bot_pending_result
        session = self.session
        if gate is None or result is None or session is None or self._session_id is None:
            self._cancel_pending_bot_move()
            return
        now = time.monotonic()
        move_uci = gate.poll(now)
        if move_uci is None:
            ready_at = gate.pending.ready_at or now
            wait_ms = max(1, int((ready_at - now) * 1000) + 2)
            self._bot_delay_timer.start(wait_ms)
            return
        self._apply_bot_move(move_uci, result)

    def _apply_bot_move(self, move_uci: str, result: dict[str, Any]) -> None:
        session = self.session
        self._bot_delay_timer.stop()
        self._bot_gate = None
        self._bot_pending_result = None
        self._bot_started_at = None
        self._bot_thinking = False
        self._refresh_players()
        if session is None or self._session_id is None or session.finished or not self._should_bot_move():
            return
        try:
            data = self.context.games.make_move(self._session_id, move_uci, by_bot=True)
        except GameError as exc:
            self.status_label.setText(t("game.bot_error"))
            self.notifications.error(str(exc))
            return
        self.session = self.context.games.get_session(self._session_id)
        self.live_engine_label.setText(
            f"Bộ máy: {self.context.engine_label(result.get('engine') or self.session.engine_used)}"
        )
        self._after_move(data, move_uci)

    def _on_bot_failed(self, message: str, request_id: int | None = None) -> None:
        if request_id is not None and request_id != self._bot_request_seq:
            return
        self._cancel_pending_bot_move()
        self._bot_worker = None
        self.status_label.setText(t("game.bot_error"))
        self.notifications.error(message)

    def _tick_clock(self) -> None:
        session = self.session
        if session is None or self._session_id is None:
            return
        if session.finished:
            return
        self.context.games._update_clock(session)
        self._refresh_players()
        if session.finished:
            self._finish_game()
            return
        if session.pending_draw_offer is not None and not self._should_bot_move():
            self._ask_draw_response()
        if not self._bot_thinking and self._should_bot_move():
            self._request_bot_move()

    def takeback(self) -> None:
        session = self.session
        if session is None or self._session_id is None:
            return
        if session.mode not in {"bot", "practice", "local"}:
            self.notifications.error("Chỉ được hoàn nước khi chơi với máy hoặc cùng máy.")
            return
        if session.finished:
            self.notifications.info("Ván đấu đã kết thúc.")
            return
        self._cancel_bot_move()
        try:
            self.context.games.takeback(self._session_id, 2)
        except GameError as exc:
            self.notifications.error(str(exc))
            return
        self.session = self.context.games.get_session(self._session_id)
        self._view_ply = None
        self._hint_step = 0
        self.board.clear_hint()
        self._sync_board_state(animate=False)
        self._refresh_move_list()
        self._evaluate_current()
        self.notifications.success("Đã hoàn lại nước đi.")
        if self._should_bot_move():
            self._request_bot_move()

    def offer_draw(self) -> None:
        session = self.session
        if session is None or self._session_id is None:
            return
        if session.finished:
            return
        try:
            data = self.context.games.offer_draw(self._session_id)
        except GameError as exc:
            self.notifications.error(str(exc))
            return
        self.session = self.context.games.get_session(self._session_id)
        if self.session.finished:
            self._finish_game()
            return
        if session.mode in {"bot", "practice"}:
            self.notifications.info("Máy chưa đồng ý hòa; hãy tiếp tục chơi.")
        elif self._lan_mode:
            self._lan_send_payload({"type": "draw_offer"})
            self.notifications.info("Đã gửi đề nghị hòa tới đối thủ.")
        else:
            self.notifications.info("Đã gửi đề nghị hòa.")
            self._ask_draw_response()

    def _ask_draw_response(self) -> None:
        session = self.session
        if session is None or self._session_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Đề nghị hòa",
            "Đối thủ đề nghị hòa. Bạn có đồng ý không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        accept = answer == QMessageBox.StandardButton.Yes
        try:
            self.context.games.respond_draw(self._session_id, accept)
        except GameError:
            return
        self.session = self.context.games.get_session(self._session_id)
        if self._lan_mode:
            self._lan_send_payload({"type": "draw_accept" if accept else "ping"})
        if self.session.finished:
            self._finish_game()
        else:
            self.notifications.info("Đã từ chối đề nghị hòa.")

    def resign(self) -> None:
        session = self.session
        if session is None or self._session_id is None or session.finished:
            return
        answer = QMessageBox.question(
            self,
            "Xin thua",
            "Bạn có chắc muốn xin thua ván này?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        color = self._human_color_for_resign()
        try:
            self.context.games.resign(self._session_id, color)
        except GameError as exc:
            self.notifications.error(str(exc))
            return
        self.session = self.context.games.get_session(self._session_id)
        if self._lan_mode:
            self._lan_send_payload({"type": "resign"})
        self._finish_game()

    def _human_color_for_resign(self) -> str | None:
        session = self.session
        if session is None:
            return None
        if session.mode in {"bot", "practice"}:
            return session.human_color
        if self._lan_mode:
            return self._lan_color
        if session.mode == "local":
            return session.turn
        return session.turn

    def _finish_game(self) -> None:
        session = self.session
        if session is None:
            return
        self._cancel_bot_move()
        self._clock_timer.stop()
        self._auto_play_timer.stop()
        self.move_list.set_playing(False)
        self.board.set_interactive(False)
        self._refresh_players()
        self.status_label.setText(
            f"{RESULT_LABELS.get(session.result, session.result)} · {REASON_LABELS.get(session.result_reason, session.result_reason)}"
        )
        if session.result_reason != "checkmate":
            self.sound.play("end")
        self.gameFinished.emit(session.to_dict())
        dialog = GameOverDialog(
            result=session.result,
            reason=session.result_reason,
            white_name=session.white_name,
            black_name=session.black_name,
            engine_label=self.context.engine_label(session.engine_used),
            parent=self,
        )
        if dialog.exec() == GameOverDialog.DialogCode.Accepted and dialog.review_requested:
            self.start_review()
        self.context.refresh_user()

    def _evaluate_current(self) -> None:
        self._eval_delay.start()

    def _start_eval(self) -> None:
        session = self.session
        if session is None or session.finished:
            return
        if self._eval_worker is not None and self._eval_worker.isRunning():
            return
        task = {
            "mode": "analyse",
            "engine": session.engine_used,
            "binary": session.engine_binary,
            "strength": session.strength,
            "fen": session.fen,
            "chess960": session.board.chess960,
            "depth": 7,
            "movetime_ms": 220,
            "multipv": 1,
        }
        worker = EngineWorker(task, config_path=self.context.config_path, parent=self)
        self._eval_worker = worker
        worker.finishedResult.connect(self._on_eval_result)
        worker.start()

    def _on_eval_result(self, result: dict[str, Any]) -> None:
        self._eval_worker = None
        self.eval_bar.set_score(result.get("score_cp"), result.get("mate_in"))
        self.eval_label.setText(f"Đánh giá: {result.get('score_text') or '0.00'}")
        engine = self.context.engine_label(result.get("engine"))
        self.live_engine_label.setText(f"Bộ máy: {engine}")
        if result.get("fallback_message"):
            self.notifications.info(str(result["fallback_message"]))

    # ------------------------------------------------------------------
    # Review
    # ------------------------------------------------------------------
    def start_review(self, engine: str | None = None) -> None:
        session = self.session
        if session is None or not session.history_uci:
            self.notifications.info("Ván đấu chưa có nước đi để xem lại.")
            return
        if self._review_worker is not None and self._review_worker.isRunning():
            return
        chosen = engine or session.engine_used or self.context.default_engine
        self.review_summary.setVisible(True)
        self.review_summary.setText(
            f"Đang xem lại bằng {self.context.engine_label(chosen)}... Quá trình có thể mất vài giây."
        )
        self.coach_label.setText("Bộ máy đang phân tích từng nước đi.")
        task = {
            "mode": "review",
            "engine": chosen,
            "binary": session.engine_binary,
            "strength": session.strength,
            "start_fen": self._start_fen,
            "moves_uci": list(session.history_uci),
            "depth": 4,
            "movetime_ms": 140,
        }
        worker = EngineWorker(task, config_path=self.context.config_path, parent=self)
        self._review_worker = worker
        worker.finishedResult.connect(self._on_review_result)
        worker.failed.connect(self._on_review_failed)
        worker.start()

    def _on_review_result(self, result: dict[str, Any]) -> None:
        self._review_worker = None
        self._review = result
        session = self.session
        if session is None:
            return
        engine = self.context.engine_label(result.get("engine"))
        self.move_list.set_engine(engine)
        self.move_list.set_review_mode(True)
        self.move_list.set_moves(
            [
                {
                    "ply": index + 1,
                    "san": session.history_san[index] if index < len(session.history_san) else str(move.get("san") or ""),
                    "uci": move.get("uci") or "",
                    "classification": move.get("classification"),
                }
                for index, move in enumerate(result.get("moves", []))
            ],
            active_ply=len(session.history_san),
            engine_label=engine,
            opening=result.get("opening_name"),
        )
        white_acc = float(result.get("white_accuracy") or 0)
        black_acc = float(result.get("black_accuracy") or 0)
        self.review_summary.setText(
            f"Xem lại bởi {engine}\nTrắng {white_acc:.1f}% · Đen {black_acc:.1f}%\n{result.get('summary') or ''}"
        )
        self.eval_graph.set_graph(result.get("eval_graph") or [])
        self.eval_graph.setVisible(True)
        moments: list[dict[str, Any]] = []
        for move in result.get("moves", []):
            if move.get("classification") in {"Brilliant", "Great", "Inaccuracy", "Mistake", "Miss", "Blunder"}:
                label = f"{move.get('move_number')}{'.' if move.get('color') == 'white' else '...'} {move.get('san')} · {move.get('classification_vi') or CLASSIFICATION_VI.get(str(move.get('classification')), '')}"
                moments.append(
                    {
                        "ply": int(move.get("ply", 0)) + 1,
                        "label": label,
                        "classification": move.get("classification"),
                        "explanation": move.get("explanation"),
                    }
                )
        self.move_list.set_moments(moments[:8])
        self.coach_label.setText(str(result.get("summary") or "Đã xem lại ván đấu."))
        self.notifications.success(f"Xem lại hoàn tất bằng {engine}.")
        self._show_ply(len(session.history_uci) - 1)
        if result.get("fallback_message"):
            self.notifications.info(str(result["fallback_message"]))
        if self.context.user is not None and self.context.user.get("id") is not None and session.id:
            try:
                self.context.analysis.save_review_moves(
                    int(self.context.user["id"]), int(session.id), result.get("moves", [])
                )
            except Exception:
                pass
        if session.id is not None:
            try:
                self.context.db.execute(
                    "UPDATE game_history SET accuracy = ? WHERE game_id = ? AND user_id = ?",
                    (white_acc if session.white_id is not None else black_acc, int(session.id), session.white_id or session.black_id),
                )
            except Exception:
                pass

    def _on_review_failed(self, message: str) -> None:
        self._review_worker = None
        self.review_summary.setText("Không thể xem lại ván đấu.")
        self.notifications.error(message)

    def _reset_review_ui(self) -> None:
        self._review = None
        self.review_summary.setVisible(False)
        self.review_summary.setText("")
        self.eval_graph.setVisible(False)
        self.eval_graph.set_graph([])
        self.move_list.set_review_mode(False)
        self.move_list.set_moments([])
        self.board.clear_classifications()

    # ------------------------------------------------------------------
    # Navigation and display
    # ------------------------------------------------------------------
    def _last_ply(self) -> int:
        session = self.session
        return len(session.history_san) - 1 if session else -1

    def _show_ply(self, ply: int) -> None:
        session = self.session
        if session is None:
            return
        ply = max(-1, min(len(session.history_san) - 1, int(ply)))
        if ply >= len(session.history_san) - 1:
            self._view_ply = None
            self._sync_board_state(animate=False)
            self.move_list.set_active_ply(len(session.history_san))
        else:
            self._view_ply = ply
            self._sync_board_state(animate=False, view_ply=ply)
            self.move_list.set_active_ply(ply + 1)
        self.eval_graph.set_active_ply(ply + 1 if ply >= 0 else 0)
        self._apply_review_badges()

    def _apply_review_badges(self) -> None:
        session = self.session
        self.board.clear_classifications()
        if session is None or self._view_ply is None:
            return
        if self._review and self._view_ply < len(self._review.get("moves", [])):
            move = self._review["moves"][self._view_ply]
            classification = move.get("classification")
            if classification:
                self.board.set_classification(str(move.get("uci") or "")[2:4], str(classification))

    def _previous_ply(self) -> None:
        session = self.session
        if session is None:
            return
        current = self._view_ply if self._view_ply is not None else len(session.history_san) - 1
        self._show_ply(current - 1)

    def _next_ply(self) -> None:
        session = self.session
        if session is None:
            return
        current = self._view_ply if self._view_ply is not None else len(session.history_san) - 1
        self._show_ply(current + 1)

    def _toggle_auto_play(self) -> None:
        if self._auto_play_timer.isActive():
            self._auto_play_timer.stop()
            self.move_list.set_playing(False)
            return
        self._auto_play_timer.start()
        self.move_list.set_playing(True)

    def _auto_step(self) -> None:
        session = self.session
        if session is None:
            self._auto_play_timer.stop()
            self.move_list.set_playing(False)
            return
        current = self._view_ply if self._view_ply is not None else len(session.history_san) - 1
        if current >= len(session.history_san) - 1:
            self._auto_play_timer.stop()
            self.move_list.set_playing(False)
            return
        self._show_ply(current + 1)

    def _show_best_move(self) -> None:
        session = self.session
        if session is None or not self._review:
            return
        index = self._view_ply if self._view_ply is not None else max(0, len(session.history_uci) - 1)
        moves = self._review.get("moves", [])
        if not moves:
            return
        index = max(0, min(len(moves) - 1, index))
        move = moves[index]
        best_uci = str(move.get("best_uci") or "")
        if not best_uci:
            return
        self.board.set_hint({"from": best_uci[:2], "to": best_uci[2:4]})
        self.hint_label.setText(
            f"Nước tốt nhất ({self.context.engine_label(self._review.get('engine'))}): "
            f"{move.get('best_san') or best_uci}. {move.get('explanation') or ''}"
        )
        self.coach_label.setText(
            f"Thay vì {move.get('san')}, engine đề xuất {move.get('best_san') or best_uci}."
        )

    def _show_follow_up(self) -> None:
        session = self.session
        if session is None or not self._review:
            return
        index = self._view_ply if self._view_ply is not None else max(0, len(session.history_uci) - 1)
        moves = self._review.get("moves", [])
        if not moves:
            return
        index = max(0, min(len(moves) - 1, index))
        move = moves[index]
        pv = [str(item) for item in (move.get("pv") or []) if item]
        if not pv:
            self.notifications.info("Bộ máy không có biến tiếp theo cho nước này.")
            return
        board, _last = replay_position(self._start_fen, session.history_uci[:index], index - 1)
        san_list: list[str] = []
        for uci in pv[:5]:
            try:
                parsed = board.parse_uci(uci)
            except ValueError:
                break
            san_list.append(board.move_to_san(parsed))
            board.make_move(parsed)
        self.coach_label.setText("Biến tiếp theo: " + " ".join(san_list))
        self.hint_label.setText("Biến tiếp theo: " + " ".join(san_list))
        self.board.set_hint({"from": pv[0][:2], "to": pv[0][2:4]})

    def _next_review_moment(self) -> None:
        session = self.session
        if session is None or not self._review:
            return
        current = self._view_ply if self._view_ply is not None else 0
        candidates = [
            int(move.get("ply", 0))
            for move in self._review.get("moves", [])
            if move.get("classification") in {"Brilliant", "Great", "Inaccuracy", "Mistake", "Miss", "Blunder"}
            and int(move.get("ply", 0)) > current
        ]
        if not candidates:
            self.notifications.info("Không còn khoảnh khắc nào tiếp theo.")
            return
        self._show_ply(candidates[0])

    def flip_board(self) -> None:
        self.board.flip()
        self._refresh_players()
        self._sync_board_state(animate=False)

    def toggle_focus_mode(self) -> None:
        self._focused = not self._focused
        self.focus_bar.setVisible(self._focused)
        self.side_panel.setVisible(not self._focused)
        self.focus_label.setText("Chế độ tập trung · Nhấn Z để thoát")
        self.hint_label.setVisible(not self._focused)
        self.mode_label.setVisible(not self._focused)

    def play_slam_effect(self) -> None:
        self.board.slam()
        self.sound.play("click")

    def attach_reaction(self, symbol: str) -> None:
        self._reaction_pending = symbol
        self.notifications.info(f"Chọn một ô trên bàn cờ để gắn cảm xúc {symbol}.")

    def _on_square_clicked(self, square: str) -> None:
        if self._reaction_pending:
            self.board.set_reaction(self._reaction_pending, square)
            self._reaction_pending = None

    # ------------------------------------------------------------------
    # LAN support
    # ------------------------------------------------------------------
    def _begin_lan_game(self, values: dict[str, Any], user_name: str) -> None:
        if values["mode"] == "lan_host":
            self._start_lan_host(values, user_name)
        else:
            self._start_lan_client(values, user_name)

    def _start_lan_host(self, values: dict[str, Any], user_name: str) -> None:
        self._stop_lan()
        port = int(values.get("lan_port") or 8765)
        server = LanServerWorker(port=port, parent=self)
        self._lan_server = server
        self._lan_mode = "host"
        self._lan_color = "white"
        server.started.connect(lambda actual: self._on_lan_host_started(actual, values, user_name))
        server.update.connect(self._on_lan_update)
        server.failed.connect(self._on_lan_failed)
        server.start()
        self.status_label.setText("Đang mở phòng LAN...")

    def _on_lan_host_started(self, port: int, values: dict[str, Any], user_name: str) -> None:
        self._lan_host_port = port
        client = LanClientWorker("127.0.0.1", port, parent=self)
        self._lan_client = client
        client.welcome.connect(self._on_lan_welcome)
        client.message.connect(self._on_lan_message)
        client.failed.connect(self._on_lan_failed)
        client.start()
        self.status_label.setText(
            f"Phòng LAN đang mở ở cổng {port}. Hãy cho máy khách nhập IP LAN của bạn và cổng này."
        )
        self.notifications.success(f"Phòng LAN đã sẵn sàng trên cổng {port}.")

    def _start_lan_client(self, values: dict[str, Any], user_name: str) -> None:
        self._stop_lan()
        host = str(values.get("lan_host") or "127.0.0.1")
        port = int(values.get("lan_port") or 8765)
        client = LanClientWorker(host, port, parent=self)
        self._lan_client = client
        self._lan_mode = "client"
        client.welcome.connect(self._on_lan_welcome)
        client.message.connect(self._on_lan_message)
        client.failed.connect(self._on_lan_failed)
        client.start()
        self.status_label.setText("Đang kết nối phòng LAN...")

    def _on_lan_welcome(self, payload: dict[str, Any]) -> None:
        color = str(payload.get("color") or "white")
        self._lan_color = color
        user_name = str(self.context.user.get("display_name") or self.context.user.get("username")) if self.context.user else "Khách"
        user_id = int(self.context.user["id"]) if self.context.user else None
        try:
            session = self.context.games.create_game(
                mode="online",
                variant="standard",
                time_control="rapid",
                user_id=user_id,
                user_name=user_name,
                opponent_name="Đối thủ LAN",
                color=color,
                initial_seconds=600,
                increment_seconds=5,
                engine=ORIGINAL_MODEL,
                config_path=self.context.config_path,
            )
        except Exception as exc:
            self._on_lan_failed(str(exc))
            return
        session.hint_enabled = False
        session.human_color = color
        session.white_name = user_name if color == "white" else "Đối thủ LAN"
        session.black_name = "Đối thủ LAN" if color == "white" else user_name
        self.session = session
        self._session_id = int(session.id or 0)
        self._start_fen = session.board.fen()
        self._lan_mode = "host" if self._lan_server is not None else "client"
        self._lan_color = color
        self.board.set_orientation(color)
        self.board.set_human_color(color)
        self.board.set_premove_enabled(False)
        self._apply_lan_state(payload)
        self._update_mode_label()
        self._clock_timer.start()
        self.status_label.setText(
            "Đã kết nối LAN. " + ("Bạn cầm quân Trắng." if color == "white" else "Bạn cầm quân Đen.")
        )
        self.notifications.success("Kết nối LAN thành công.")

    def _on_lan_message(self, payload: dict[str, Any]) -> None:
        kind = payload.get("type")
        if kind == "state":
            self._apply_lan_state(payload)
        elif kind == "game_over":
            self._handle_lan_game_over(payload)
        elif kind == "draw_offer":
            answer = QMessageBox.question(
                self,
                "Đề nghị hòa",
                "Đối thủ LAN đề nghị hòa. Bạn có đồng ý không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._lan_send_payload({"type": "draw_accept"})
        elif kind == "error":
            self.notifications.error(str(payload.get("message") or "Lỗi LAN."))

    def _apply_lan_state(self, payload: dict[str, Any]) -> None:
        session = self.session
        if session is None:
            return
        fen = str(payload.get("fen") or session.fen)
        moves = [str(move) for move in payload.get("moves") or []]
        if len(moves) > len(session.history_uci):
            session.board = session.board.__class__(fen)
            session.history_uci = moves
            session.history_san = []
            temp_board = session.board.__class__(START_FEN)
            for uci in moves:
                try:
                    move = temp_board.parse_uci(uci)
                except ValueError:
                    break
                session.history_san.append(temp_board.move_to_san(move))
                temp_board.make_move(move)
            session.last_move_at = time.time()
        self._view_ply = None
        self._sync_board_state(animate=True)
        self._refresh_move_list()
        self.status_label.setText(
            "Lượt của bạn." if session.turn == self._lan_color else "Lượt của đối thủ LAN."
        )

    def _handle_lan_game_over(self, payload: dict[str, Any]) -> None:
        session = self.session
        if session is None:
            return
        session.finished = True
        session.result = str(payload.get("result") or "*")
        session.result_reason = str(payload.get("reason") or "agreement")
        self._finish_game()

    def _on_lan_update(self, payload: dict[str, Any]) -> None:
        session = self.session
        if session is None:
            return
        if payload.get("type") == "state":
            self._apply_lan_state(payload)

    def _lan_send_move(self, uci: str) -> None:
        if self._lan_client is not None:
            self._lan_client.send_move(uci)

    def _lan_send_payload(self, payload: dict[str, Any]) -> None:
        if self._lan_client is not None:
            self._lan_client.send(payload)

    def _on_lan_failed(self, message: str) -> None:
        self.status_label.setText("Không thể chạy phòng LAN.")
        self.notifications.error(message)

    def _stop_lan(self) -> None:
        if self._lan_client is not None:
            self._lan_client.stop()
            self._lan_client = None
        if self._lan_server is not None:
            self._lan_server.stop()
            self._lan_server = None
        self._lan_mode = None

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    def _stop_workers(self) -> None:
        self._cancel_bot_move()
        for worker in (self._hint_worker, self._eval_worker, self._review_worker):
            if worker is not None and worker.isRunning():
                worker.cancel()
                worker.wait(1200)
                if worker.isRunning():
                    worker.terminate()
                    worker.wait(300)
        self._hint_worker = None
        self._eval_worker = None
        self._review_worker = None

    def shutdown(self) -> None:
        self._clock_timer.stop()
        self._auto_play_timer.stop()
        self._eval_delay.stop()
        self._stop_workers()
        self._stop_lan()


__all__ = ["PlayPage"]
