"""Analysis board: free play, variations, MultiPV lines, editor and PGN tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.config import apply_strength_to_settings
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.app.sound import SoundManager
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.dialogs import PgnImportDialog, PositionEditorDialog
from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.desktop.widgets.eval_bar import EvalBar
from chess_project.desktop.widgets.move_list import MoveListWidget
from chess_project.desktop.widgets.stockfish_controls import (
    StockfishStrengthWidget,
    StockfishVersionWidget,
)
from chess_project.desktop.widgets.utils import legal_moves_for_fen, replay_position
from chess_project.desktop.workers.engine_worker import EngineWorker
from chess_project.engine.base import STOCKFISH_ENGINE
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.engine.openings import find_opening
from chess_project.engine.pgn import export_pgn, game_from_uci_moves
from chess_project.engine.stockfish.adapter import StockfishStrength


class AnalysisPage(QWidget):
    """Free analysis board with engine lines, variations and import/export."""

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

        self.start_fen = START_FEN
        self.moves_uci: list[str] = []
        self.moves_san: list[str] = []
        self.board_state = Board(START_FEN)
        self._view_ply: int | None = None
        self._worker: EngineWorker | None = None
        self._syncing_controls = True
        self._stockfish_binary = context.selected_stockfish_binary() or ""
        self._strength = StockfishStrength.from_dict(context.strength_defaults())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self._start_analysis)
        self._build_ui()
        self.board.soundCue.connect(self.sound.play)
        self._syncing_controls = False
        self._refresh_all()
        self._start_analysis()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)

        toolbar = QFrame()
        toolbar.setObjectName("CardFlat")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(8, 7, 8, 7)
        bar.setSpacing(6)
        self.editor_btn = QPushButton("Chỉnh thế cờ")
        self.import_btn = QPushButton("Nhập PGN")
        self.export_pgn_btn = QPushButton("Xuất PGN")
        self.export_fen_btn = QPushButton("Xuất FEN")
        self.flip_btn = QPushButton("Lật bàn")
        self.reset_btn = QPushButton("Về thế ban đầu")
        self.back_btn = QPushButton("◀")
        self.forward_btn = QPushButton("▶")
        for button in (
            self.editor_btn,
            self.import_btn,
            self.export_pgn_btn,
            self.export_fen_btn,
            self.flip_btn,
            self.reset_btn,
        ):
            bar.addWidget(button)
        bar.addStretch(1)
        bar.addWidget(self.back_btn)
        bar.addWidget(self.forward_btn)
        left.addWidget(toolbar)

        board_row = QHBoxLayout()
        board_row.setSpacing(10)
        self.eval_bar = EvalBar()
        board_row.addWidget(self.eval_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        self.board = BoardWidget()
        self.board.setMinimumSize(460, 460)
        board_row.addWidget(self.board, 1)
        left.addLayout(board_row, 1)

        fen_row = QHBoxLayout()
        self.fen_edit = QLineEdit()
        self.fen_edit.setPlaceholderText("Dán FEN để tải thế cờ...")
        load_fen_btn = QPushButton("Tải FEN")
        load_fen_btn.clicked.connect(self._load_fen_from_edit)
        fen_row.addWidget(QLabel("FEN"))
        fen_row.addWidget(self.fen_edit, 1)
        fen_row.addWidget(load_fen_btn)
        left.addLayout(fen_row)

        self.variation_label = QLabel("Biến hiện tại: ván chính")
        self.variation_label.setObjectName("Faint")
        self.variation_label.setWordWrap(True)
        left.addWidget(self.variation_label)
        root.addLayout(left, 3)

        side = QFrame()
        side.setObjectName("Panel")
        side.setMinimumWidth(390)
        side.setMaximumWidth(470)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 12, 12)
        side_layout.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("PHÂN TÍCH")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.engine_badge = QLabel("Bộ máy: Mô hình gốc")
        self.engine_badge.setObjectName("EngineBadge")
        header.addWidget(self.engine_badge)
        side_layout.addLayout(header)

        self.engine_selector = EngineSelector(
            self.context.engines,
            selected=self.context.default_engine,
        )
        side_layout.addWidget(self.engine_selector)

        self.version_widget = StockfishVersionWidget()
        self.version_widget.set_binaries(
            self.context.stockfish_binaries,
            selected_path=self._stockfish_binary,
        )
        side_layout.addWidget(self.version_widget)

        self.strength_widget = StockfishStrengthWidget()
        defaults = self.context.strength_defaults()
        self.strength_widget.set_bounds(
            elo_min=int(defaults.get("elo_min") or 1320),
            elo_max=int(defaults.get("elo_max") or 3190),
            skill_min=int(defaults.get("skill_min") if defaults.get("skill_min") is not None else 0),
            skill_max=int(defaults.get("skill_max") if defaults.get("skill_max") is not None else 20),
        )
        self.strength_widget.set_values(defaults)
        side_layout.addWidget(self.strength_widget)
        self._update_stockfish_controls()

        self.engine_summary = QLabel("Đang chờ engine...")
        self.engine_summary.setObjectName("Accent")
        self.engine_summary.setWordWrap(True)
        side_layout.addWidget(self.engine_summary)

        self.lines_frame = QFrame()
        self.lines_frame.setObjectName("CardFlat")
        self.lines_layout = QVBoxLayout(self.lines_frame)
        self.lines_layout.setContentsMargins(10, 10, 10, 10)
        self.lines_layout.setSpacing(6)
        self.lines_title = QLabel("TOP 3 NƯỚC ĐI")
        self.lines_title.setObjectName("SectionTitle")
        self.lines_layout.addWidget(self.lines_title)
        self.line_labels: list[QLabel] = []
        for _index in range(3):
            label = QLabel("—")
            label.setObjectName("Mono")
            label.setWordWrap(True)
            self.lines_layout.addWidget(label)
            self.line_labels.append(label)
        side_layout.addWidget(self.lines_frame)

        self.tabs = QTabWidget()
        self.move_list = MoveListWidget()
        self.move_list.setMinimumHeight(220)
        self.tabs.addTab(self.move_list, "Nước đi")
        self.tabs.addTab(self._build_database_tab(), "Cơ sở dữ liệu")
        self.tabs.addTab(self._build_explorer_tab(), "Khai cuộc")
        side_layout.addWidget(self.tabs, 1)

        self.coach_label = QLabel("Chọn một nước hoặc đi quân để phân tích. Nhập PGN/FEN để làm việc với ván của bạn.")
        self.coach_label.setObjectName("Muted")
        self.coach_label.setWordWrap(True)
        side_layout.addWidget(self.coach_label)
        root.addWidget(side, 2)

        self.board.moveRequested.connect(self._on_move)
        self.board.premoveRequested.connect(self._on_move)
        self.move_list.plySelected.connect(self._show_ply)
        self.move_list.firstRequested.connect(lambda: self._show_ply(0))
        self.move_list.previousRequested.connect(self._previous)
        self.move_list.nextRequested.connect(self._next)
        self.move_list.lastRequested.connect(lambda: self._show_ply(len(self.moves_san) - 1))
        self.engine_selector.engineChanged.connect(self._on_engine_changed)
        self.version_widget.versionChanged.connect(self._on_stockfish_version_changed)
        self.strength_widget.strengthChanged.connect(self._on_strength_changed)
        self.editor_btn.clicked.connect(self._open_editor)
        self.import_btn.clicked.connect(self._import_pgn)
        self.export_pgn_btn.clicked.connect(self._export_pgn)
        self.export_fen_btn.clicked.connect(self._export_fen)
        self.flip_btn.clicked.connect(self._flip)
        self.reset_btn.clicked.connect(self._reset)
        self.back_btn.clicked.connect(self._previous)
        self.forward_btn.clicked.connect(self._next)

    def _build_database_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Tìm theo tên kỳ thủ, giải đấu, khai cuộc...")
        search_btn = QPushButton("Tìm")
        search_btn.clicked.connect(self._search_database)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(search_btn)
        layout.addLayout(search_row)
        import_btn = QPushButton("Nhập PGN vào cơ sở dữ liệu")
        import_btn.clicked.connect(self._import_to_database)
        layout.addWidget(import_btn)
        self.db_table = QTableWidget(0, 5)
        self.db_table.setHorizontalHeaderLabels(["Trắng", "Đen", "Kết quả", "Giải", "Khai cuộc"])
        self.db_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.db_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.db_table.horizontalHeader().setStretchLastSection(True)
        self.db_table.cellDoubleClicked.connect(self._open_db_game)
        layout.addWidget(self.db_table, 1)
        self.db_count_label = QLabel("Chưa có ván trong cơ sở dữ liệu.")
        self.db_count_label.setObjectName("Faint")
        layout.addWidget(self.db_count_label)
        return widget

    def _build_explorer_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.explorer_label = QLabel("Khai cuộc: chưa xác định")
        self.explorer_label.setWordWrap(True)
        layout.addWidget(self.explorer_label)
        self.explorer_list = QVBoxLayout()
        self.explorer_list.setSpacing(4)
        layout.addLayout(self.explorer_list)
        layout.addStretch(1)
        return widget

    # ------------------------------------------------------------------
    # State and rendering
    # ------------------------------------------------------------------
    def _rebuild_board(self) -> None:
        try:
            self.board_state = Board(self.start_fen)
        except ValueError:
            self.start_fen = START_FEN
            self.board_state = Board(START_FEN)
        self.moves_uci = []
        self.moves_san = []

    def _position_at(self, ply: int) -> Board:
        board = Board(self.start_fen)
        for uci in self.moves_uci[: ply + 1]:
            try:
                board.make_move(board.parse_uci(uci))
            except ValueError:
                break
        return board

    def _refresh_all(self, *, animate: bool = True) -> None:
        board = self._position_at(len(self.moves_uci) - 1 if self._view_ply is None else self._view_ply)
        legal = legal_moves_for_fen(board.fen())
        last_move = None
        if self.moves_uci:
            index = len(self.moves_uci) - 1 if self._view_ply is None else self._view_ply
            if 0 <= index < len(self.moves_uci):
                uci = self.moves_uci[index]
                last_move = {"from": uci[:2], "to": uci[2:4], "uci": uci, "san": self.moves_san[index] if index < len(self.moves_san) else ""}
        self.board.set_position(
            board.fen(),
            legal_moves=legal,
            last_move=last_move,
            in_check=board.in_check(),
            checkmate=board.is_checkmate(),
            animate=animate,
        )
        self.board.set_interactive(True)
        self.fen_edit.setText(board.fen())
        opening = find_opening(self.moves_uci[: len(self.moves_uci) if self._view_ply is None else self._view_ply + 1])
        self.move_list.set_moves(
            [
                {"ply": index + 1, "san": san, "uci": self.moves_uci[index] if index < len(self.moves_uci) else ""}
                for index, san in enumerate(self.moves_san)
            ],
            active_ply=(len(self.moves_san) if self._view_ply is None else self._view_ply + 1),
            engine_label=self.context.engine_label(self.engine_selector.current_engine()),
            opening=opening.name if opening else None,
        )
        self.variation_label.setText(
            f"Ván chính · {len(self.moves_san)} nước" + (" · đang xem lại" if self._view_ply is not None else "")
        )
        self._refresh_explorer()

    def _refresh_board_style(self) -> None:
        settings = self.context.settings
        self.board.set_board_theme(settings.board_theme)
        self.board.set_piece_set(settings.piece_set)
        self.board.set_coordinates(settings.show_coordinates)
        self.board.set_animation_mode(settings.animation_mode if settings.animation else "off")
        self.board.set_particles_enabled(settings.particles)
        self.board.set_auto_promote(settings.auto_promote)
        self.move_list.set_piece_set(settings.piece_set)
        self.sound.set_enabled(settings.sound)

    def _on_move(self, uci: str) -> None:
        if self._view_ply is not None:
            # Playing from an earlier position starts a new variation.
            self.moves_uci = self.moves_uci[: self._view_ply + 1]
            self.moves_san = self.moves_san[: self._view_ply + 1]
            self._view_ply = None
            self.variation_label.setText("Biến mới từ vị trí đã chọn")
        board = self._position_at(len(self.moves_uci) - 1)
        try:
            move = board.parse_uci(uci)
        except ValueError as exc:
            self.notifications.error(f"Nước đi không hợp lệ: {exc}")
            return
        san = board.move_to_san(move)
        canonical = board.uci_for_move(move)
        board.make_move(move)
        self.moves_uci.append(canonical)
        self.moves_san.append(san)
        self._refresh_all(animate=True)
        self._timer.start()

    def _show_ply(self, ply: int) -> None:
        ply = max(0, min(len(self.moves_san) - 1, int(ply)))
        if not self.moves_san:
            return
        if ply >= len(self.moves_san) - 1:
            self._view_ply = None
        else:
            self._view_ply = ply
        self._refresh_all(animate=False)
        self._timer.start()

    def _previous(self) -> None:
        current = len(self.moves_san) - 1 if self._view_ply is None else self._view_ply
        self._show_ply(current - 1)

    def _next(self) -> None:
        current = len(self.moves_san) - 1 if self._view_ply is None else self._view_ply
        self._show_ply(current + 1)

    def _flip(self) -> None:
        self.board.flip()
        self._refresh_all(animate=False)

    def _reset(self) -> None:
        self.start_fen = START_FEN
        self._rebuild_board()
        self._view_ply = None
        self._refresh_all(animate=False)
        self._start_analysis()

    def _load_fen_from_edit(self) -> None:
        self.load_fen(self.fen_edit.text().strip())

    def load_fen(self, fen: str, *, notify: bool = True) -> bool:
        try:
            board = Board(fen)
        except ValueError as exc:
            if notify:
                self.notifications.error(f"FEN không hợp lệ: {exc}")
            return False
        self.start_fen = board.fen()
        self._rebuild_board()
        self._view_ply = None
        self._refresh_all(animate=False)
        self._start_analysis()
        if notify:
            self.notifications.success("Đã tải thế cờ từ FEN.")
        return True

    def load_moves(self, start_fen: str, moves_uci: list[str], *, opening: str | None = None) -> None:
        self.start_fen = start_fen or START_FEN
        self._rebuild_board()
        board = Board(self.start_fen)
        for uci in moves_uci:
            try:
                move = board.parse_uci(uci)
            except ValueError:
                break
            self.moves_san.append(board.move_to_san(move))
            self.moves_uci.append(board.uci_for_move(move))
            board.make_move(move)
        self._view_ply = None
        self._refresh_all(animate=False)
        if opening:
            self.move_list.set_opening(opening)
        self._start_analysis()

    # ------------------------------------------------------------------
    # Engine analysis
    # ------------------------------------------------------------------
    def _on_engine_changed(self, _engine: str) -> None:
        self._update_stockfish_controls()
        if self._syncing_controls:
            return
        self._start_analysis()

    def _update_stockfish_controls(self) -> None:
        show = self.engine_selector.current_engine() == STOCKFISH_ENGINE
        self.version_widget.setVisible(show)
        self.strength_widget.setVisible(show)

    def _on_stockfish_version_changed(self, path: str) -> None:
        if self._syncing_controls:
            return
        self._stockfish_binary = path or ""
        info = self.context.stockfish_binary_info(self._stockfish_binary) or {}
        self._syncing_controls = True
        try:
            self.strength_widget.set_bounds(
                elo_min=int(info.get("elo_min") or 1320),
                elo_max=int(info.get("elo_max") or 3190),
                skill_min=int(info.get("skill_min") if info.get("skill_min") is not None else 0),
                skill_max=int(info.get("skill_max") if info.get("skill_max") is not None else 20),
            )
            self.strength_widget.set_values(self.strength_widget.values())
            self._strength = StockfishStrength.from_dict(self.strength_widget.values())
        finally:
            self._syncing_controls = False
        self.context.settings.stockfish_binary = self._stockfish_binary
        self.context.settings.stockfish_version = self.version_widget.current_name()
        self.context.save_preferences()
        self._start_analysis()

    def _on_strength_changed(self, values: dict[str, Any]) -> None:
        if self._syncing_controls:
            return
        self._strength = StockfishStrength.from_dict(values)
        apply_strength_to_settings(self.context.settings, values)
        self.context.save_preferences()
        self._start_analysis()

    def _current_fen(self) -> str:
        return self._position_at(len(self.moves_uci) - 1 if self._view_ply is None else self._view_ply).fen()

    def _start_analysis(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(600)
            if self._worker.isRunning():
                self._worker.terminate()
                self._worker.wait(300)
            self._worker = None
        fen = self._current_fen()
        engine = self.engine_selector.current_engine()
        self.engine_summary.setText(f"Đang phân tích bằng {self.context.engine_label(engine)}...")
        task = {
            "mode": "analyse",
            "engine": engine,
            "binary": self._stockfish_binary if engine == STOCKFISH_ENGINE else None,
            "strength": self._strength.to_dict() if engine == STOCKFISH_ENGINE else None,
            "fen": fen,
            "depth": 9,
            "movetime_ms": 420,
            "multipv": 3,
        }
        worker = EngineWorker(task, config_path=self.context.config_path, parent=self)
        self._worker = worker
        worker.finishedResult.connect(self._on_analysis_result)
        worker.failed.connect(self._on_analysis_failed)
        worker.start()

    def _on_analysis_result(self, result: dict[str, Any]) -> None:
        self._worker = None
        engine = self.context.engine_label(result.get("engine"))
        self.engine_badge.setText(f"Bộ máy: {engine}")
        self.move_list.set_engine(engine)
        score = result.get("score_text") or "0.00"
        depth = result.get("depth") or 0
        nodes = result.get("nodes") or 0
        self.engine_summary.setText(f"{engine} · Đánh giá {score} · Độ sâu {depth} · {nodes:,} nút")
        self.eval_bar.set_score(result.get("score_cp"), result.get("mate_in"))
        lines = result.get("lines") or []
        for index, label in enumerate(self.line_labels):
            if index < len(lines):
                line = lines[index]
                pv = " ".join(str(item) for item in (line.get("pv") or [])[:6])
                label.setText(
                    f"{index + 1}. {line.get('san') or line.get('uci')}  {line.get('score_text') or ''}\n   {pv}"
                )
            else:
                label.setText("—")
        if result.get("fallback_message"):
            self.notifications.info(str(result["fallback_message"]))
        self.coach_label.setText(
            f"Bộ máy {engine} đã phân tích thế cờ. Chọn một dòng hoặc đi quân để tạo biến mới."
        )

    def _on_analysis_failed(self, message: str) -> None:
        self._worker = None
        self.engine_summary.setText("Không thể phân tích thế cờ.")
        self.notifications.error(message)

    # ------------------------------------------------------------------
    # Position editor, PGN, database, explorer
    # ------------------------------------------------------------------
    def _open_editor(self) -> None:
        dialog = PositionEditorDialog(self._current_fen(), self)
        if dialog.exec() != PositionEditorDialog.DialogCode.Accepted:
            return
        self.load_fen(dialog.fen())

    def _import_pgn(self) -> None:
        dialog = PgnImportDialog(self)
        if dialog.exec() != PgnImportDialog.DialogCode.Accepted:
            return
        text = dialog.pgn_text()
        if not text:
            self.notifications.error("Nội dung PGN đang trống.")
            return
        try:
            games = self.context.analysis.import_pgn(text)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        if not games:
            self.notifications.error("Không đọc được ván nào từ PGN.")
            return
        game = games[0]
        self.load_moves(str(game.get("start_fen") or START_FEN), list(game.get("moves_uci") or []), opening=str(game.get("opening") or "") or None)
        self._search_database()
        self.notifications.success(f"Đã nhập {len(games)} ván và tải ván đầu tiên lên bàn phân tích.")

    def _import_to_database(self) -> None:
        dialog = PgnImportDialog(self)
        if dialog.exec() != PgnImportDialog.DialogCode.Accepted:
            return
        text = dialog.pgn_text()
        if not text:
            self.notifications.error("Nội dung PGN đang trống.")
            return
        try:
            games = self.context.analysis.import_pgn(text)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.notifications.success(f"Đã lưu {len(games)} ván vào cơ sở dữ liệu.")
        self._search_database()

    def _export_pgn(self) -> None:
        pgn = self._build_pgn()
        path, _ = QFileDialog.getSaveFileName(self, "Xuất PGN", "neon-chess.pgn", "PGN (*.pgn)")
        if not path:
            return
        try:
            Path(path).write_text(pgn, encoding="utf-8")
        except OSError as exc:
            self.notifications.error(f"Không ghi được tệp: {exc}")
            return
        self.notifications.success(f"Đã xuất PGN tới {path}.")

    def _export_fen(self) -> None:
        fen = self._current_fen()
        from PyQt6.QtWidgets import QApplication

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(fen)
        self.fen_edit.setText(fen)
        self.fen_edit.selectAll()
        self.notifications.success("Đã sao chép FEN vào bộ nhớ tạm.")

    def _build_pgn(self) -> str:
        game = game_from_uci_moves(
            self.moves_uci,
            white="Người phân tích",
            black="Phân tích",
            result="*",
            start_fen=self.start_fen,
        )
        return export_pgn(game)

    def _search_database(self) -> None:
        query = self.search_edit.text().strip()
        try:
            rows = self.context.analysis.search_database(query, limit=100)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self.db_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            values = [
                row.get("white") or "",
                row.get("black") or "",
                row.get("result") or "",
                row.get("event") or "",
                row.get("opening") or "",
            ]
            for col, value in enumerate(values):
                self.db_table.setItem(row_index, col, QTableWidgetItem(str(value)))
            self.db_table.item(row_index, 0).setData(Qt.ItemDataRole.UserRole, row)
        self.db_count_label.setText(
            f"Tìm thấy {len(rows)} ván." if rows else "Chưa có ván phù hợp. Hãy nhập PGN vào cơ sở dữ liệu."
        )

    def _open_db_game(self, row_index: int, _column: int) -> None:
        item = self.db_table.item(row_index, 0)
        if item is None:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(row, dict):
            return
        self.load_moves(
            str(row.get("start_fen") or START_FEN),
            list(row.get("moves_uci") or []),
            opening=str(row.get("opening") or "") or None,
        )
        self.notifications.info("Đã tải ván từ cơ sở dữ liệu.")

    def _refresh_explorer(self) -> None:
        moves = self.moves_uci[: len(self.moves_uci) if self._view_ply is None else self._view_ply + 1]
        try:
            data = self.context.analysis.opening_explorer(moves)
        except Exception:
            return
        opening = data.get("opening")
        if opening:
            self.explorer_label.setText(f"{opening['eco']} · {opening['name']}\n{opening['description']}")
        else:
            self.explorer_label.setText("Khai cuộc: chưa có trong danh mục gốc.")
        while self.explorer_list.count():
            item = self.explorer_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        continuations = data.get("continuations") or []
        if not continuations:
            empty = QLabel(
                "Chưa có dữ liệu tần suất. Nhập PGN vào cơ sở dữ liệu để xem các nước tiếp theo thực tế."
            )
            empty.setWordWrap(True)
            empty.setObjectName("Faint")
            self.explorer_list.addWidget(empty)
            return
        for item in continuations[:10]:
            label = QLabel(
                f"{item.get('san') or item.get('uci')} · {item.get('games')} ván · {item.get('percent')}%"
            )
            label.setObjectName("Mono")
            self.explorer_list.addWidget(label)

    def refresh(self) -> None:
        self._search_database()
        self._refresh_all(animate=False)

    def apply_settings(self) -> None:
        self._refresh_board_style()
        self._syncing_controls = True
        try:
            self.engine_selector.set_engines(
                self.context.engines,
                selected=self.context.default_engine,
            )
            self._stockfish_binary = self.context.selected_stockfish_binary() or ""
            self.version_widget.set_binaries(
                self.context.stockfish_binaries,
                selected_path=self._stockfish_binary,
            )
            defaults = self.context.strength_defaults()
            self.strength_widget.set_bounds(
                elo_min=int(defaults.get("elo_min") or 1320),
                elo_max=int(defaults.get("elo_max") or 3190),
                skill_min=int(defaults.get("skill_min") if defaults.get("skill_min") is not None else 0),
                skill_max=int(defaults.get("skill_max") if defaults.get("skill_max") is not None else 20),
            )
            self.strength_widget.set_values(defaults)
            self._strength = StockfishStrength.from_dict(defaults)
            self._update_stockfish_controls()
        finally:
            self._syncing_controls = False

    def shutdown(self) -> None:
        self._timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(800)
            if self._worker.isRunning():
                self._worker.terminate()
                self._worker.wait(300)
        self._worker = None


__all__ = ["AnalysisPage"]
