"""Textual terminal application with dark neon theme and command bar."""

from __future__ import annotations

import asyncio
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Static

from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    available_engines,
    create_engine,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import BLACK, WHITE, parse_square, piece_color, square_name
from chess_project.engine.move import move_from, move_to
from chess_project.services.accounts import AccountError, AccountService
from chess_project.services.analysis_service import AnalysisError, AnalysisService
from chess_project.services.bots import BOTS_BY_LEVEL
from chess_project.services.community import CommunityService
from chess_project.services.database import Database
from chess_project.services.game_service import GameError, GameService, GameSession
from chess_project.services.lan import LanClient, LanError, LanServer
from chess_project.services.learning import LearningService
from chess_project.services.puzzles import PuzzleError, PuzzleService, VisionService
from chess_project.services.spectate import SpectateService
from chess_project.ui.commands import help_text, parse_command
from chess_project.ui.terminal import THEMES, board_lines, format_clock, move_list_text


class BoardWidget(Static):
    """Clickable board widget translating cell coordinates to a square."""

    class SquareClicked(Message):
        def __init__(self, square: int, button: int = 1) -> None:
            super().__init__()
            self.square = square
            self.button = button

    def on_click(self, event: Any) -> None:
        event.stop()
        content = event.get_content_offset(self)
        if content is None:
            return
        file_index = max(0, (content.x - 3) // 3)
        rank_row = content.y
        if not (0 <= file_index < 8 and 0 <= rank_row < 8):
            return
        flipped = bool(getattr(self.app, "flipped", False))
        file_pos = 7 - file_index if flipped else file_index
        rank_pos = rank_row if flipped else 7 - rank_row
        self.post_message(self.SquareClicked(rank_pos * 8 + file_pos, event.button))


class NewGameScreen(ModalScreen[str | None]):
    """New game dialog with an explicit engine selector."""

    CSS = """
    NewGameScreen {
        align: center middle;
    }
    #new-game-dialog {
        width: 64;
        height: auto;
        border: double $accent;
        background: $surface;
        padding: 1 2;
    }
    #new-game-dialog Static {
        margin-bottom: 1;
    }
    #new-game-dialog Button {
        margin: 0 1 1 0;
    }
    """

    def __init__(self, current_engine: str) -> None:
        super().__init__()
        self.current_engine = current_engine

    def compose(self) -> ComposeResult:
        engines = available_engines()
        with Vertical(id="new-game-dialog"):
            yield Static("VÁN MỚI · Chọn engine đối thủ", id="new-game-title")
            for item in engines:
                label = item["label_vi"]
                if not item["available"]:
                    label += " (không khả dụng)"
                marker = "●" if item["id"] == self.current_engine else "○"
                yield Button(
                    f"{marker} {label}",
                    id=f"engine-{item['id']}",
                    disabled=not item["available"],
                )
            for item in engines:
                if item["message"]:
                    yield Static(item["message"], id=f"engine-msg-{item['id']}")
            yield Button("Hủy", id="new-game-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if button_id.startswith("engine-"):
            self.dismiss(button_id.removeprefix("engine-"))
        else:
            self.dismiss(None)


class NeonChessApp(App[None]):
    """Full terminal client. All engine work goes through EngineBase."""

    TITLE = "NEON CHESS // TERMINAL"
    CSS = """
    Screen {
        background: $background;
        color: $foreground;
    }
    Header {
        background: $surface;
        color: $accent;
        text-style: bold;
    }
    Footer {
        background: $surface;
        color: $text-muted;
    }
    #main-layout {
        height: 1fr;
    }
    #board-panel {
        width: 58%;
        height: 1fr;
        border: double $accent;
        padding: 1 2;
    }
    #side-panel {
        width: 42%;
        height: 1fr;
        border: round $accent;
        padding: 1 2;
    }
    #board {
        height: 1fr;
        content-align: center middle;
        text-style: bold;
    }
    #status {
        height: auto;
        color: $accent;
        text-style: bold;
    }
    #engine-line {
        height: auto;
        color: $foreground;
    }
    #info {
        height: 1fr;
    }
    #buttons {
        height: auto;
        margin-top: 1;
    }
    Button {
        background: $surface;
        color: $accent;
        border: round $accent;
        min-width: 8;
        margin-right: 1;
    }
    Button:hover {
        background: $accent;
        color: $background;
    }
    #command {
        dock: bottom;
        background: $surface;
        color: $accent;
        border: tall $accent;
    }
    #focus-mode #side-panel {
        display: none;
    }
    """

    BINDINGS = [
        Binding("h", "hint", "Gợi ý", show=True),
        Binding("x", "flip", "Lật bàn", show=True),
        Binding("z", "focus", "Tập trung", show=True),
        Binding("f", "slam", "Slam", show=False),
        Binding("e", "reaction('e')", "Cảm xúc", show=False),
        Binding("b", "reaction('b')", "Cảm xúc", show=False),
        Binding("left", "step(-1)", "Lùi", show=False),
        Binding("right", "step(1)", "Tiến", show=False),
        Binding("ctrl+c", "quit_app", "Thoát", show=False),
    ]

    def __init__(self, db_path: str = "chess_project/data/neon_chess.db") -> None:
        super().__init__()
        self.db = Database(db_path)
        self.accounts = AccountService(self.db)
        self.games = GameService(self.db, self.accounts)
        self.analysis = AnalysisService(self.db)
        self.learning = LearningService(self.db)
        self.puzzles = PuzzleService(self.db)
        self.vision = VisionService()
        self.community = CommunityService(self.db)
        self.spectate = SpectateService(self.db)
        self.user: dict[str, Any] | None = None
        self.session: GameSession | None = None
        self.preview_board = Board()
        self.preview_ply = 0
        self.flipped = False
        self.focus_mode = False
        self.selected_square: int | None = None
        self.legal_targets: set[int] = set()
        self.promotion_pending: tuple[int, int] | None = None
        self.last_move: tuple[int, int] | None = None
        self.hint_from: int | None = None
        self.hint_to: int | None = None
        self.hint_stage = 0
        self.pending_engine = STOCKFISH_ENGINE
        self.theme_name = "neon"
        self.busy = False
        self.lan_server: LanServer | None = None
        self.lan_client: LanClient | None = None
        self._clock_task: asyncio.Task[None] | None = None
        self.last_engine_message = ""

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main-layout"):
            with Vertical(id="board-panel"):
                yield Static("", id="status")
                yield BoardWidget("", id="board")
                yield Static("", id="engine-line")
            with Vertical(id="side-panel"):
                yield Static("", id="info")
                with Horizontal(id="buttons"):
                    yield Button("Ván mới", id="btn-new")
                    yield Button("Gợi ý (H)", id="btn-hint")
                    yield Button("Hoàn nước", id="btn-undo")
                    yield Button("Phân tích", id="btn-analysis")
                    yield Button("Cài đặt", id="btn-settings")
        yield Input(placeholder="Nhập lệnh… (help để xem hướng dẫn)", id="command")
        yield Footer()

    def on_mount(self) -> None:
        self._apply_theme()
        self._show_welcome()
        self._clock_task = asyncio.create_task(self._clock_loop())

    def _apply_theme(self) -> None:
        theme = THEMES.get(self.theme_name, THEMES["neon"])
        self.screen.styles.background = theme.background
        self.screen.styles.color = theme.foreground
        try:
            self.query_one("#board-panel").styles.border = ("double", theme.accent)
            self.query_one("#side-panel").styles.border = ("round", theme.accent)
        except Exception:
            pass

    def _show_welcome(self) -> None:
        engines = available_engines()
        stockfish = next(item for item in engines if item["id"] == STOCKFISH_ENGINE)
        engine_status = "sẵn sàng" if stockfish["available"] else "không tìm thấy — dùng Mô hình gốc"
        self._set_status(f"NEON CHESS · Stockfish: {engine_status}")
        self._set_engine_line("Engine mặc định: " + ("Stockfish" if stockfish["available"] else "Mô hình gốc"))
        self._set_info(
            "Chào mừng tới Neon Chess!\n\n"
            "Lệnh nhanh:\n"
            "  new bot 3 white stockfish rapid\n"
            "  new practice 2\n"
            "  new friend\n"
            "  puzzles | lesson basics-board\n"
            "  register <user> <email> <pass>\n"
            "  help để xem tất cả.\n\n"
            "Phím: H gợi ý · X lật bàn · Z tập trung · ←/→ xem lại nước.\n"
            "Nhập nước theo UCI (ví dụ e2e4) hoặc click ô rồi click đích."
        )
        self._render_board()

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)

    def _set_engine_line(self, text: str) -> None:
        self.query_one("#engine-line", Static).update(text)

    def _set_info(self, text: str) -> None:
        self.query_one("#info", Static).update(text)

    def _active_board(self) -> Board:
        if self.session is not None and self.preview_ply == len(self.session.history_uci):
            return self.session.board
        board = self.session.board.copy() if self.session is not None else self.preview_board.copy()
        if self.session is not None:
            for _ in range(len(self.session.history_uci) - self.preview_ply):
                board.unmake_move()
        return board

    def _render_board(self) -> None:
        board = self._active_board()
        check_square = None
        if board.in_check():
            check_square = board.king_square[board.turn]
        lines = board_lines(
            board,
            flipped=self.flipped,
            selected=self.selected_square,
            targets=self.legal_targets,
            last_move=self.last_move,
            hint_from=self.hint_from,
            hint_to=self.hint_to,
            check_square=check_square,
        )
        self.query_one("#board", Static).update("\n".join(lines))
        if self.session is not None:
            session = self.session
            self._set_status(
                f"Trắng: {session.white_name} ({session.white_elo}) {format_clock(session.remaining_ms(WHITE))}   "
                f"Đen: {session.black_name} ({session.black_elo}) {format_clock(session.remaining_ms(BLACK))}"
            )
            engine_label = "Stockfish" if session.engine_used == STOCKFISH_ENGINE else "Mô hình gốc"
            bot_label = "Stockfish" if session.bot_engine == STOCKFISH_ENGINE else "Mô hình gốc"
            self._set_engine_line(
                f"Lượt: {'Trắng' if session.turn == 'white' else 'Đen'} · Phân tích/Gợi ý: {engine_label} · Bot: {bot_label}"
                + (f" · {self.last_engine_message}" if self.last_engine_message else "")
            )
            info = self._game_info(session)
            self._set_info(info)
        else:
            self._set_status("Chế độ xem trước · Dùng lệnh new để bắt đầu ván mới")

    def _game_info(self, session: GameSession) -> str:
        if session.finished:
            status = f"KẾT THÚC: {session.result} ({session.result_reason})"
        elif session.board.in_check():
            status = "Đang bị chiếu!"
        else:
            status = "Đang diễn ra"
        history = session.history_san
        if self.preview_ply < len(history):
            history = history[: self.preview_ply]
        lines = [
            f"Trạng thái: {status}",
            f"Chế độ: {session.mode} · Biến thể: {session.variant} · {session.time_control}",
            f"Engine ván: {'Stockfish' if session.engine_used == STOCKFISH_ENGINE else 'Mô hình gốc'}",
            f"Gợi ý: {'mở' if session.hint_enabled else 'khóa (ván người)'} · Đã dùng {session.hints_used}",
            f"Đề nghị hòa: {session.pending_draw_offer if session.pending_draw_offer is not None else 'không'}",
            "",
            "Nước đi:",
            move_list_text(history),
        ]
        if session.premove:
            lines.append(f"Premove: {session.premove}")
        return "\n".join(lines)

    async def _clock_loop(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            if self.session is not None and not self.session.finished:
                if self.session.mode == "bot" and self._is_bot_turn() and not self.busy:
                    self.run_worker(self._bot_turn, exclusive=True, thread=False)
                if self._check_clock_expired():
                    self._render_board()

    def _check_clock_expired(self) -> bool:
        if self.session is None or self.session.finished:
            return False
        if self.session.remaining_ms(self.session.board.turn) <= 0:
            self.session._update_clock(self.session)  # type: ignore[attr-defined]
            return True
        return False

    def _is_bot_turn(self) -> bool:
        if self.session is None:
            return False
        if self.session.mode not in {"bot", "practice"}:
            return False
        human = WHITE if self.session.human_color == "white" else BLACK
        return self.session.board.turn != human

    async def _bot_turn(self) -> None:
        if self.session is None or self.busy:
            return
        self.busy = True
        session_id = self.session.id
        engine_name = self.session.bot_engine
        board = self.session.board.copy()
        profile = BOTS_BY_LEVEL.get(self.session.bot_level or 3, BOTS_BY_LEVEL[3])
        try:
            result = await asyncio.to_thread(self._compute_bot_move, board, profile.level, profile.elo, engine_name, profile.movetime_ms)
            if self.session is not None and self.session.id == session_id and result:
                try:
                    self.games.make_move(session_id, result, by_bot=True)
                    self.last_engine_message = f"Nước của bot do {'Stockfish' if engine_name == STOCKFISH_ENGINE else 'Mô hình gốc'} tạo"
                except GameError as exc:
                    self._set_engine_line(f"Lỗi bot: {exc}")
            self._sync_after_move()
        finally:
            self.busy = False
            self._render_board()

    @staticmethod
    def _compute_bot_move(board: Board, level: int, elo: int, engine_name: str, movetime_ms: int) -> str | None:
        engine = create_engine(engine_name)
        try:
            engine.set_strength(level, elo=elo)
            return engine.best_move(board, movetime_ms=movetime_ms)
        finally:
            engine.close()

    def _sync_after_move(self) -> None:
        if self.session is None:
            return
        if self.session.history_uci:
            last_uci = self.session.history_uci[-1]
            from chess_project.engine.move import move_from_uci
            from_square, to_square, _ = move_from_uci(last_uci)
            self.last_move = (from_square, to_square)
        self.preview_ply = len(self.session.history_uci)
        self.selected_square = None
        self.legal_targets = set()
        self.hint_from = None
        self.hint_to = None
        self.hint_stage = 0

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "btn-new":
            self._open_new_game_screen()
        elif button_id == "btn-hint":
            self.run_worker(self._hint_worker, exclusive=True, thread=False)
        elif button_id == "btn-undo":
            self.run_worker(self._undo_worker, exclusive=True, thread=False)
        elif button_id == "btn-analysis":
            self.run_worker(self._analysis_worker, exclusive=True, thread=False)
        elif button_id == "btn-settings":
            self._handle_command("settings")

    def _open_new_game_screen(self) -> None:
        def apply_choice(choice: str | None) -> None:
            if choice is None:
                return
            selected, message, _binary = select_engine(choice)
            if choice == STOCKFISH_ENGINE and selected != STOCKFISH_ENGINE:
                self._set_info(message or "Stockfish không khả dụng.")
                return
            self.pending_engine = selected
            self._set_info(
                f"Đã chọn đối thủ: {self._engine_label(selected)}.\n"
                "Dùng lệnh new bot 3 white|black [stockfish|original] [bullet|blitz|rapid|daily]\n"
                "hoặc new practice 2 để bắt đầu."
            )

        self.push_screen(NewGameScreen(self.pending_engine), apply_choice)

    @staticmethod
    def _engine_label(engine_name: str) -> str:
        return "Stockfish" if engine_name == STOCKFISH_ENGINE else "Mô hình gốc"

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if text:
            self._handle_command(text)

    def on_key(self, event: Any) -> None:
        if isinstance(self.focused, Input):
            # Textual bindings fire before/independently of focused inputs in
            # some terminals; consume shortcut letters while typing commands.
            if event.key in {"h", "x", "z", "f", "e", "b"}:
                event.stop()
            return
        if event.key in {"left", "right", "up", "down"}:
            event.stop()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if isinstance(self.focused, Input) and action in {"hint", "flip", "focus", "slam", "reaction"}:
            return False
        return True

    def on_board_widget_square_clicked(self, event: BoardWidget.SquareClicked) -> None:
        if self.session is None or self.session.finished:
            return
        if self.preview_ply != len(self.session.history_uci):
            self.preview_ply = len(self.session.history_uci)
            self._render_board()
        if event.button != 1:
            self._set_info("Dùng chuột trái để chọn quân và đi; nhập lệnh move cho các thao tác khác.")
            return
        self._handle_board_click(event.square)

    def _handle_board_click(self, square: int) -> None:
        if self.session is None or self.session.finished:
            return
        board = self._active_board()
        if self.promotion_pending is not None:
            from_square, to_square = self.promotion_pending
            piece = board.squares[square]
            if 0 <= piece < 6 and piece_color(piece) == board.turn:
                self.promotion_pending = None
                self._submit_move(f"{square_name(from_square)}{square_name(to_square)}{'nbrq'[piece]}")
            return
        if self.selected_square is None:
            piece = board.squares[square]
            if piece >= 0 and piece_color(piece) == board.turn:
                self.selected_square = square
                self.legal_targets = {
                    move_to(move)
                    for move in board.legal_moves()
                    if move_from(move) == square
                }
                self._render_board()
            return
        if square == self.selected_square:
            self.selected_square = None
            self.legal_targets = set()
            self._render_board()
            return
        if square in self.legal_targets:
            from_square = self.selected_square
            promotions = [
                move for move in board.legal_moves()
                if move_from(move) == from_square and move_to(move) == square and ((move >> 12) & 7)
            ]
            if promotions:
                self.promotion_pending = (from_square, square)
                self._set_info("Phong cấp: click quân ở hàng cuối (Hậu/Mã/Tượng/Xe) hoặc nhập move kèm q/r/b/n.")
                return
            self._submit_move(f"{square_name(from_square)}{square_name(square)}")
            return
        piece = board.squares[square]
        if piece >= 0 and piece_color(piece) == board.turn:
            self.selected_square = square
            self.legal_targets = {
                move_to(move)
                for move in board.legal_moves()
                if move_from(move) == square
            }
        else:
            self.selected_square = None
            self.legal_targets = set()
        self._render_board()

    def _submit_move(self, uci: str) -> None:
        if self.session is None:
            return
        if self.lan_client is not None:
            try:
                self.lan_client.move(uci)
                self._set_info("Đã gửi nước đi qua LAN.")
            except LanError as exc:
                self._set_info(str(exc))
            return
        try:
            self.games.make_move(self.session.id, uci)
        except GameError as exc:
            self._set_info(f"Nước đi bị từ chối: {exc}")
            return
        self._sync_after_move()
        self._render_board()

    def action_hint(self) -> None:
        self.run_worker(self._hint_worker, exclusive=True, thread=False)

    def action_flip(self) -> None:
        self.flipped = not self.flipped
        self._render_board()

    def action_focus(self) -> None:
        self.focus_mode = not self.focus_mode
        layout = self.query_one("#main-layout")
        side = self.query_one("#side-panel")
        if self.focus_mode:
            side.display = False
            self._set_status("CHẾ ĐỘ TẬP TRUNG · Nhấn Z để thoát")
        else:
            side.display = True
            self._render_board()

    def action_slam(self) -> None:
        self._set_status("⚡ BOARD SLAM! ⚡")
        self.set_timer(1.0, self._render_board)

    def action_reaction(self, symbol: str) -> None:
        label = "Cảm xúc E" if symbol == "e" else "Cảm xúc B"
        self._set_engine_line(f"{label} đã được gửi lên bàn cờ.")

    def action_step(self, delta: int) -> None:
        if self.session is None:
            return
        total = len(self.session.history_uci)
        self.preview_ply = max(0, min(total, self.preview_ply + delta))
        self._render_board()

    async def action_quit_app(self) -> None:
        if self.lan_server:
            self.lan_server.stop()
        if self.lan_client:
            self.lan_client.close()
        if self._clock_task:
            self._clock_task.cancel()
        self.exit()

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def _handle_command(self, text: str) -> None:
        parsed = parse_command(text)
        command, args = parsed.name, parsed.args
        if not command:
            return
        if command == "help":
            self._set_info(help_text())
        elif command == "new":
            self._command_new(args)
        elif command == "move":
            self._command_move(args)
        elif command == "hint":
            self.run_worker(self._hint_worker, exclusive=True, thread=False)
        elif command == "undo":
            self.run_worker(self._undo_worker, exclusive=True, thread=False)
        elif command == "draw":
            self._command_draw()
        elif command == "accept":
            self._command_accept_draw()
        elif command == "resign":
            self._command_resign()
        elif command == "flip":
            self.action_flip()
        elif command == "focus":
            self.action_focus()
        elif command == "engine":
            self._command_engine(args)
        elif command == "analysis":
            self.run_worker(self._analysis_worker, exclusive=True, thread=False)
        elif command == "puzzles":
            self._command_puzzles(args)
        elif command == "puzzle-move":
            self._command_puzzle_move(args)
        elif command == "lesson":
            self._command_lesson(args)
        elif command == "lessons":
            self._show_lessons()
        elif command == "login":
            self._command_login(args)
        elif command == "register":
            self._command_register(args)
        elif command == "profile":
            self._command_profile()
        elif command == "settings":
            self._command_settings(args)
        elif command == "watch":
            self._command_watch()
        elif command == "community":
            self._command_community()
        elif command == "quit":
            self.run_worker(self.action_quit_app(), exclusive=True, thread=False)
        else:
            self._set_info(f"Không nhận diện lệnh '{command}'. Gõ help để xem hướng dẫn.")

    def _command_new(self, args: list[str]) -> None:
        if not args:
            self._set_info(
                "Cú pháp:\n"
                "new bot <1-8> [white|black] [stockfish|original] [bullet|blitz|rapid|daily]\n"
                "new practice <1-8>\nnew friend\nnew lan-host [port] | new lan-join <host> <port>\n"
                "Biến thể: thêm variant chess960|solo|king-of-the-hill."
            )
            return
        kind = args[0].lower()
        if kind in {"bot", "practice"}:
            level = 3
            color = "white"
            engine_name = self.pending_engine
            time_control = "rapid"
            variant = "standard"
            index = 1
            if index < len(args) and args[index].isdigit():
                level = max(1, min(8, int(args[index])))
                index += 1
            while index < len(args):
                token = args[index].lower()
                if token in {"white", "black"}:
                    color = token
                elif token in {STOCKFISH_ENGINE, ORIGINAL_MODEL}:
                    engine_name = token
                elif token in {"bullet", "blitz", "rapid", "daily"}:
                    time_control = token
                elif token in {"chess960", "solo", "king-of-the-hill"}:
                    variant = token
                index += 1
            self._start_game(mode=kind, level=level, color=color, engine_name=engine_name, time_control=time_control, variant=variant)
        elif kind == "friend":
            self._start_game(mode="friend", engine_name=ORIGINAL_MODEL)
        elif kind == "lan-host":
            port = int(args[1]) if len(args) > 1 and args[1].isdigit() else 8765
            try:
                self.lan_server = LanServer("0.0.0.0", port)
                actual = self.lan_server.start()
                self._set_info(f"Đang mở phòng LAN ở cổng {actual}. Trên máy khác: new lan-join <ip> {actual}")
            except OSError as exc:
                self._set_info(f"Không mở được phòng LAN: {exc}")
        elif kind == "lan-join" and len(args) >= 3:
            try:
                client = LanClient()
                welcome = client.connect(args[1], int(args[2]))
                self.lan_client = client
                self._set_info(f"Đã kết nối LAN với màu {welcome.get('color')}. Nhập move e2e4 để đi.")
            except (OSError, ValueError, LanError) as exc:
                self._set_info(f"Không kết nối được LAN: {exc}")
        else:
            self._set_info("Cú pháp new không hợp lệ. Gõ help.")

    def _start_game(
        self,
        *,
        mode: str,
        level: int = 3,
        color: str = "white",
        engine_name: str = STOCKFISH_ENGINE,
        time_control: str = "rapid",
        variant: str = "standard",
    ) -> None:
        selected, message, _binary = select_engine(engine_name)
        try:
            session = self.games.create_game(
                mode=mode,
                variant=variant,
                time_control=time_control,
                bot_level=level,
                user_id=self.user["id"] if self.user else None,
                color=color,
                engine=selected,
            )
        except GameError as exc:
            self._set_info(f"Không tạo được ván: {exc}")
            return
        self.session = session
        self.preview_board = session.board.copy()
        self.preview_ply = 0
        self.selected_square = None
        self.legal_targets = set()
        self.last_move = None
        self.hint_from = None
        self.hint_to = None
        self.last_engine_message = message or ""
        if message:
            self._set_engine_line(message)
        self._render_board()
        if session.mode in {"bot", "practice"} and session.human_color == "black" and session.board.turn == WHITE:
            self.run_worker(self._bot_turn, exclusive=True, thread=False)

    def _command_move(self, args: list[str]) -> None:
        if self.session is None:
            self._set_info("Chưa có ván đấu. Dùng new bot 3 để bắt đầu.")
            return
        if not args:
            self._set_info("Cú pháp: move e2e4")
            return
        uci = args[0].lower()
        self._submit_move(uci)
        self._render_board()

    def _command_draw(self) -> None:
        if self.session is None:
            return
        try:
            state = self.games.offer_draw(self.session.id)
            if state["finished"]:
                self._set_info("Bot chấp nhận hòa.")
            else:
                self._set_info("Đã gửi đề nghị hòa. Gõ accept để đồng ý nếu đối thủ đề nghị.")
            self._render_board()
        except GameError as exc:
            self._set_info(str(exc))

    def _command_accept_draw(self) -> None:
        if self.session is None:
            return
        try:
            self.games.respond_draw(self.session.id, True)
            self._render_board()
        except GameError as exc:
            self._set_info(str(exc))

    def _command_resign(self) -> None:
        if self.session is None:
            return
        try:
            self.games.resign(self.session.id)
            self._render_board()
        except GameError as exc:
            self._set_info(str(exc))

    def _command_engine(self, args: list[str]) -> None:
        if not args:
            engines = available_engines()
            lines = ["Engine khả dụng:"]
            for item in engines:
                status = "sẵn sàng" if item["available"] else "không khả dụng"
                lines.append(f"  {item['id']}: {item['label_vi']} ({status})")
                if item["message"]:
                    lines.append(f"    {item['message']}")
            self._set_info("\n".join(lines))
            return
        requested = args[0].lower()
        selected, message, _binary = select_engine(requested)
        if requested == STOCKFISH_ENGINE and selected != STOCKFISH_ENGINE:
            self._set_info(message or "Stockfish không khả dụng.")
            return
        self.pending_engine = selected
        if self.session is not None:
            try:
                self.games.set_engine(self.session.id, selected)
                self._set_info(f"Đã đổi engine ván hiện tại sang {'Stockfish' if selected == STOCKFISH_ENGINE else 'Mô hình gốc'}.")
            except GameError as exc:
                self._set_info(f"Không thể đổi engine: {exc}")
        else:
            self._set_info(f"Engine cho ván mới: {'Stockfish' if selected == STOCKFISH_ENGINE else 'Mô hình gốc'}.")
        self._render_board()

    def _command_puzzles(self, args: list[str]) -> None:
        if not args:
            puzzles = self.puzzles.list_puzzles()
            lines = ["Câu đố (engine đã kiểm chứng):"]
            for item in puzzles:
                lines.append(f"  {item['id']} · mức {item['difficulty']} · {item['theme']} · {item['title']}")
            lines.append("Dùng: puzzles <id> để mở câu đố.")
            self._set_info("\n".join(lines))
            return
        try:
            puzzle = self.puzzles.get_puzzle(args[0])
            self.preview_board = Board(puzzle["fen"])
            self.preview_ply = 0
            self.session = None
            self._set_info(
                f"{puzzle['title']} ({puzzle['theme']}, mức {puzzle['difficulty']})\n"
                f"{puzzle['description']}\n"
                f"FEN: {puzzle['fen']}\n"
                "Dùng lệnh: puzzle-move <uci> để trả lời."
            )
            self._render_board()
        except PuzzleError as exc:
            self._set_info(str(exc))

    def _command_puzzle_move(self, args: list[str]) -> None:
        if len(args) < 2:
            self._set_info("Cú pháp: puzzle-move <id> <uci>")
            return
        try:
            result = self.puzzles.submit_attempt(
                args[0],
                args[1],
                user_id=self.user["id"] if self.user else None,
            )
            self._set_info(
                f"{result['message']} Nước đúng: {result['correct_san']} ({result['correct_uci']}).\n"
                f"FEN sau: {result['fen_after']}"
            )
        except PuzzleError as exc:
            self._set_info(str(exc))

    def _command_lesson(self, args: list[str]) -> None:
        if not args:
            self._show_lessons()
            return
        try:
            lesson = self.learning.get_lesson(args[0])
            sections = "\n\n".join(f"{section['heading']}\n{section['text']}" for section in lesson["sections"])
            self._set_info(
                f"{lesson['title']} · {lesson['minutes']} phút\n{lesson['summary']}\n\n{sections}\n\n"
                f"Câu hỏi: {lesson['quiz']['question']}\nCác lựa chọn: {', '.join(lesson['quiz']['options'])}"
            )
        except ValueError as exc:
            self._set_info(str(exc))

    def _show_lessons(self) -> None:
        lessons = self.learning.list_lessons()
        lines = ["Bài học:"]
        for item in lessons:
            lines.append(f"  {item['id']} · [{item['category']}] {item['title']} ({item['minutes']} phút)")
        lines.append("Dùng lesson <id> để đọc.")
        self._set_info("\n".join(lines))

    def _command_login(self, args: list[str]) -> None:
        if len(args) < 2:
            self._set_info("Cú pháp: login <username> <password>")
            return
        user = self.accounts.authenticate(args[0], " ".join(args[1:]))
        if user is None:
            self._set_info("Sai tên đăng nhập hoặc mật khẩu.")
            return
        self.user = user
        self._set_info(f"Xin chào {user['display_name']}! Elo: {user['elo']} · Engine ưu tiên: {user['analysis_engine']}")

    def _command_register(self, args: list[str]) -> None:
        if len(args) < 3:
            self._set_info("Cú pháp: register <username> <email> <password>")
            return
        try:
            user = self.accounts.register(args[0], args[1], " ".join(args[2:]))
            self.user = user
            self._set_info(f"Đã tạo tài khoản {user['username']}. Elo khởi điểm 1200.")
        except AccountError as exc:
            self._set_info(str(exc))

    def _command_profile(self) -> None:
        if self.user is None:
            self._set_info("Bạn chưa đăng nhập. Dùng login hoặc register.")
            return
        user = self.accounts.get_user(self.user["id"]) or self.user
        self._set_info(
            f"Hồ sơ: {user['display_name']} (@{user['username']})\n"
            f"Elo tổng: {user['elo']}\n"
            f"Elo vs Mô hình gốc: {user['engine_ratings']['original']} · vs Stockfish: {user['engine_ratings']['stockfish']}\n"
            f"Bullet {user['ratings']['bullet']} · Blitz {user['ratings']['blitz']} · Rapid {user['ratings']['rapid']} · Daily {user['ratings']['daily']}\n"
            f"Thống kê vs Mô hình gốc: {user['engine_stats']['original']}\n"
            f"Thống kê vs Stockfish: {user['engine_stats']['stockfish']}"
        )

    def _command_settings(self, args: list[str]) -> None:
        if args and args[0] == "theme" and len(args) > 1 and args[1] in THEMES:
            self.theme_name = args[1]
            self._apply_theme()
            self._set_info(f"Đã đổi theme: {THEMES[self.theme_name].label}")
            return
        if args and args[0] == "engine" and len(args) > 1:
            selected, message, _ = select_engine(args[1])
            if args[1] == STOCKFISH_ENGINE and selected != STOCKFISH_ENGINE:
                self._set_info(message or "Stockfish không khả dụng.")
                return
            self.pending_engine = selected
            if self.user:
                self.accounts.update_profile(self.user["id"], analysis_engine=selected)
                self.user = self.accounts.get_user(self.user["id"])
            self._set_info(f"Engine phân tích mặc định: {'Stockfish' if selected == STOCKFISH_ENGINE else 'Mô hình gốc'}")
            return
        engines = available_engines()
        stockfish = next(item for item in engines if item["id"] == STOCKFISH_ENGINE)
        self._set_info(
            "Cài đặt:\n"
            f"  Theme: {self.theme_name} (settings theme neon|amber|ice|magenta)\n"
            f"  Engine phân tích: {self.pending_engine} (settings engine stockfish|original)\n"
            f"  Stockfish: {'sẵn sàng' if stockfish['available'] else stockfish['message']}\n"
            "  Gõ settings để xem lại."
        )

    def _command_watch(self) -> None:
        live = self.spectate.start_live_bot_game(2, 4, moves_per_tick=2)
        self.session = None
        self.preview_board = Board(live["fen"])
        self._set_info(
            f"Đang xem: {live['white']['name']} ({live['white']['elo']}) vs {live['black']['name']} ({live['black']['elo']})\n"
            f"Nước: {' '.join(live['moves_san'])}\nDùng lệnh watch để xem tiếp."
        )
        self._render_board()

    def _command_community(self) -> None:
        overview = self.community.community_overview(self.user["id"] if self.user else None)
        lines = ["Bảng xếp hạng:"]
        for player in overview["leaderboard"][:10]:
            lines.append(f"  {player['display_name']} ({player['username']}): {player['elo']} · vs gốc {player['elo_original']} · vs SF {player['elo_stockfish']}")
        lines.append("\nCâu lạc bộ:")
        for club in overview["clubs"][:8]:
            lines.append(f"  #{club['id']} {club['name']} · {club['members']} thành viên")
        if self.user:
            lines.append(f"\nBạn bè: {', '.join(friend['display_name'] for friend in overview['friends']) or 'chưa có'}")
        self._set_info("\n".join(lines))

    # ------------------------------------------------------------------
    # Async workers: engine always runs off the UI thread
    # ------------------------------------------------------------------
    async def _hint_worker(self) -> None:
        if self.session is None:
            self._set_info("Gợi ý chỉ khả dụng trong ván với máy, luyện tập hoặc phân tích.")
            return
        if not self.session.hint_enabled:
            self._set_info("Gợi ý bị khóa trong ván đấu với người.")
            return
        if self.session.finished:
            self._set_info("Ván đã kết thúc.")
            return
        engine_name = self.session.engine_used
        board = self.session.board.copy()
        if self.hint_stage == 0:
            self.hint_stage = 1
            # First press: find the piece to move via the selected engine.
            hint = await asyncio.to_thread(self._hint_compute, board, engine_name, 1)
            if not hint:
                self._set_info("Không nhận được gợi ý từ engine.")
                return
            self.hint_from = parse_square(hint["from"])
            self.hint_to = None
            self.selected_square = self.hint_from
            self.legal_targets = set()
            self._set_info(
                f"Gợi ý bước 1 ({hint.get('engine_label', engine_name)}): chọn quân ở {hint['from']}.\n"
                "Nhấn H lần nữa để xem ô đích và mũi tên."
            )
        else:
            self.hint_stage = 0
            hint = await asyncio.to_thread(self._hint_compute, board, engine_name, 3)
            if not hint:
                self._set_info("Không nhận được gợi ý từ engine.")
                return
            self.hint_from = parse_square(hint["from"])
            self.hint_to = parse_square(hint["to"])
            self.selected_square = self.hint_from
            self.legal_targets = {self.hint_to}
            top_lines = [f"  {item['san']} {item['score_text']}" for item in hint.get("top_moves", [])[:3]]
            self._set_info(hint["explanation"] + ("\nTop 3:\n" + "\n".join(top_lines) if top_lines else ""))
        self._render_board()

    @staticmethod
    def _hint_compute(board: Board, engine_name: str, multipv: int) -> dict[str, Any] | None:
        from chess_project.engine.analysis import hint_from_engine
        try:
            return hint_from_engine(board, preference=engine_name, depth=3, movetime_ms=350, multi_pv=multipv)
        except Exception:
            return None

    async def _undo_worker(self) -> None:
        if self.session is None:
            return
        try:
            self.games.takeback(self.session.id, 2 if self.session.mode in {"bot", "practice"} else 1)
            self._sync_after_move()
            self._set_info("Đã hoàn lại nước đi.")
        except GameError as exc:
            self._set_info(str(exc))
        self._render_board()

    async def _analysis_worker(self) -> None:
        if self.session is None:
            self._set_info("Chưa có ván để phân tích. Hãy chơi xong hoặc mở ván mới.")
            return
        board = self.session.board.copy()
        engine_name = self.session.engine_used
        self._set_info("Đang phân tích ván bằng engine…")
        result = await asyncio.to_thread(self._review_compute, self.session.board.fen(), self.session.history_uci, engine_name)
        if not result:
            self._set_info("Không phân tích được ván.")
            return
        lines = [
            f"Phân tích bằng: {result['engine_label']}",
            result.get("engine_message") or "",
            result["summary"],
            f"Khai cuộc: {result.get('opening_name') or 'chưa xác định'}",
            "",
        ]
        for report in result["moves"][:60]:
            lines.append(
                f"{report['move_number']}{'.' if report['color'] == 'white' else '...'} {report['san']} "
                f"[{report['classification_vi']}] {report['explanation']}"
            )
        self._set_info("\n".join(lines))

    @staticmethod
    def _review_compute(fen: str, moves: list[str], engine_name: str) -> dict[str, Any] | None:
        from chess_project.engine.analysis import analyze_game
        from chess_project.engine.constants import START_FEN
        try:
            analysis = analyze_game(START_FEN, moves, depth=2, movetime_ms=120, engine_preference=engine_name)
            return {
                "engine_label": "Stockfish" if analysis.engine == STOCKFISH_ENGINE else "Mô hình gốc",
                "engine_message": analysis.engine_message,
                "summary": analysis.summary,
                "opening_name": analysis.opening_name,
                "moves": [
                    {
                        "move_number": report.move_number,
                        "color": report.color,
                        "san": report.san,
                        "classification_vi": report.classification_vi,
                        "explanation": report.explanation,
                    }
                    for report in analysis.moves
                ],
            }
        except Exception:
            return None


def main() -> None:
    NeonChessApp().run()


__all__ = ["NeonChessApp", "main"]
