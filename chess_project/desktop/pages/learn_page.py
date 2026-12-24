"""Learn page: lessons, glossary, endgame drills and personalized study plan."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from chess_project.desktop.app.context import AppContext
from chess_project.desktop.app.notifications import NotificationBus
from chess_project.desktop.widgets.board_widget import BoardWidget
from chess_project.desktop.widgets.utils import legal_moves_for_fen
from chess_project.engine.board import Board


CATEGORY_LABELS = {
    "rules": "Luật cơ bản",
    "openings": "Khai cuộc",
    "tactics": "Chiến thuật",
    "endgames": "Tàn cuộc",
    "strategy": "Chiến lược",
}


class LearnPage(QWidget):
    """Interactive lessons and training tools using LearningService."""

    drillRequested = pyqtSignal(dict)

    def __init__(
        self,
        context: AppContext,
        notifications: NotificationBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.notifications = notifications
        self._lessons: list[dict[str, Any]] = []
        self._current_lesson: dict[str, Any] | None = None
        self._quiz_answered = False
        self._quiz_correct = False
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Học cờ vua")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Bài học gốc, thuật ngữ, tàn cuộc và kế hoạch học dựa trên dữ liệu thực của bạn.")
        subtitle.setObjectName("PageSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("BadgeAccent")
        header.addWidget(self.progress_label)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_lessons_tab(), "Bài học")
        self.tabs.addTab(self._build_glossary_tab(), "Thuật ngữ")
        self.tabs.addTab(self._build_endgame_tab(), "Luyện tàn cuộc")
        self.tabs.addTab(self._build_plan_tab(), "Kế hoạch học")
        root.addWidget(self.tabs, 1)

    def _build_lessons_tab(self) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(14)

        left = QFrame()
        left.setObjectName("Panel")
        left.setMaximumWidth(360)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)
        filter_row = QHBoxLayout()
        self.category_combo = QComboBox()
        self.category_combo.addItem("Tất cả chủ đề", None)
        for key, label in (
            ("rules", "Luật cơ bản"),
            ("openings", "Khai cuộc"),
            ("tactics", "Chiến thuật"),
            ("endgames", "Tàn cuộc"),
            ("strategy", "Chiến lược"),
        ):
            self.category_combo.addItem(label, key)
        self.category_combo.currentIndexChanged.connect(self._reload_lessons)
        filter_row.addWidget(self.category_combo, 1)
        left_layout.addLayout(filter_row)
        self.lesson_scroll = QScrollArea()
        self.lesson_scroll.setWidgetResizable(True)
        self.lesson_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lesson_host = QWidget()
        self.lesson_list = QVBoxLayout(self.lesson_host)
        self.lesson_list.setContentsMargins(0, 0, 4, 0)
        self.lesson_list.setSpacing(6)
        self.lesson_list.addStretch(1)
        self.lesson_scroll.setWidget(self.lesson_host)
        left_layout.addWidget(self.lesson_scroll, 1)
        layout.addWidget(left, 1)

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_host = QWidget()
        right = QVBoxLayout(right_host)
        right.setContentsMargins(4, 4, 10, 10)
        right.setSpacing(10)

        self.lesson_title = QLabel("Chọn một bài học")
        self.lesson_title.setObjectName("PageTitle")
        self.lesson_title.setWordWrap(True)
        right.addWidget(self.lesson_title)
        self.lesson_meta = QLabel("")
        self.lesson_meta.setObjectName("Faint")
        right.addWidget(self.lesson_meta)
        self.lesson_summary = QLabel("")
        self.lesson_summary.setObjectName("Muted")
        self.lesson_summary.setWordWrap(True)
        right.addWidget(self.lesson_summary)

        self.lesson_board = BoardWidget()
        self.lesson_board.setMinimumHeight(300)
        self.lesson_board.setMaximumHeight(360)
        self.lesson_board.set_interactive(False)
        right.addWidget(self.lesson_board)

        self.sections_host = QWidget()
        self.sections_layout = QVBoxLayout(self.sections_host)
        self.sections_layout.setContentsMargins(0, 0, 0, 0)
        self.sections_layout.setSpacing(8)
        right.addWidget(self.sections_host)

        self.quiz_box = QFrame()
        self.quiz_box.setObjectName("CoachBox")
        quiz_layout = QVBoxLayout(self.quiz_box)
        quiz_layout.setContentsMargins(12, 10, 12, 10)
        quiz_layout.setSpacing(8)
        quiz_title = QLabel("KIỂM TRA NHANH")
        quiz_title.setObjectName("SectionTitle")
        quiz_layout.addWidget(quiz_title)
        self.quiz_question = QLabel("")
        self.quiz_question.setWordWrap(True)
        self.quiz_question.setObjectName("CardTitle")
        quiz_layout.addWidget(self.quiz_question)
        self.quiz_options_host = QWidget()
        self.quiz_options = QVBoxLayout(self.quiz_options_host)
        self.quiz_options.setContentsMargins(0, 0, 0, 0)
        self.quiz_options.setSpacing(6)
        quiz_layout.addWidget(self.quiz_options_host)
        self.quiz_feedback = QLabel("")
        self.quiz_feedback.setWordWrap(True)
        self.quiz_feedback.setObjectName("Accent")
        quiz_layout.addWidget(self.quiz_feedback)
        right.addWidget(self.quiz_box)
        right.addStretch(1)
        right_scroll.setWidget(right_host)
        layout.addWidget(right_scroll, 2)
        return widget

    def _build_glossary_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        search_row = QHBoxLayout()
        self.glossary_search = QLineEdit()
        self.glossary_search.setPlaceholderText("Tìm thuật ngữ, ví dụ: ghim, đòn đôi, chiếu hết...")
        self.glossary_search.textChanged.connect(self._refresh_glossary)
        search_row.addWidget(self.glossary_search, 1)
        layout.addLayout(search_row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.glossary_host = QWidget()
        self.glossary_layout = QVBoxLayout(self.glossary_host)
        self.glossary_layout.setContentsMargins(0, 0, 6, 0)
        self.glossary_layout.setSpacing(8)
        self.glossary_layout.addStretch(1)
        scroll.setWidget(self.glossary_host)
        layout.addWidget(scroll, 1)
        return widget

    def _build_endgame_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        intro = QLabel(
            "Chọn một thế tàn cuộc và luyện với máy. Ván luyện tập sẽ mở ở trang Chơi với đúng thế cờ và cấp độ bot."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.drills_host = QWidget()
        self.drills_layout = QVBoxLayout(self.drills_host)
        self.drills_layout.setContentsMargins(0, 0, 0, 0)
        self.drills_layout.setSpacing(8)
        layout.addWidget(self.drills_host)
        layout.addStretch(1)
        return widget

    def _build_plan_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.plan_box = QFrame()
        self.plan_box.setObjectName("Panel")
        self.plan_layout = QVBoxLayout(self.plan_box)
        self.plan_layout.setContentsMargins(16, 16, 16, 16)
        self.plan_layout.setSpacing(8)
        layout.addWidget(self.plan_box)
        layout.addStretch(1)
        return widget

    # ------------------------------------------------------------------
    # Data and lessons
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._reload_lessons()
        self._refresh_glossary()
        self._refresh_drills()
        self._refresh_plan()
        self._refresh_progress()

    def _refresh_progress(self) -> None:
        if self.context.user is None:
            self.progress_label.setText("Khách · chưa lưu tiến độ")
            return
        try:
            progress = self.context.learning.progress(int(self.context.user["id"]))
        except Exception:
            self.progress_label.setText("")
            return
        self.progress_label.setText(f"Tiến độ: {progress['completed']}/{progress['total']} bài ({progress['percent']}%)")

    def _reload_lessons(self) -> None:
        category = self.category_combo.currentData()
        self._lessons = self.context.learning.list_lessons(category=category)
        while self.lesson_list.count() > 1:
            item = self.lesson_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        progress_map: dict[str, dict[str, Any]] = {}
        if self.context.user is not None:
            try:
                progress = self.context.learning.progress(int(self.context.user["id"]))
                progress_map = {item["lesson_id"]: item for item in progress.get("lessons", [])}
            except Exception:
                progress_map = {}
        for lesson in self._lessons:
            done = bool(progress_map.get(lesson["id"], {}).get("completed"))
            marker = "✓ " if done else ""
            category_label = CATEGORY_LABELS.get(str(lesson["category"]), str(lesson["category"]))
            button = QPushButton(
                f"{marker}{lesson['title']}\n{category_label} · cấp {lesson['level']} · {lesson['minutes']} phút"
            )
            button.setObjectName("LessonCard")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, lesson_id=str(lesson["id"]): self._open_lesson(lesson_id))
            self.lesson_list.insertWidget(self.lesson_list.count() - 1, button)
        if self._lessons and self._current_lesson is None:
            self._open_lesson(str(self._lessons[0]["id"]))
        elif self._lessons:
            existing_ids = {lesson["id"] for lesson in self._lessons}
            if self._current_lesson and self._current_lesson.get("id") not in existing_ids:
                self._open_lesson(str(self._lessons[0]["id"]))

    def _open_lesson(self, lesson_id: str) -> None:
        try:
            lesson = self.context.learning.get_lesson(lesson_id)
        except Exception as exc:
            self.notifications.error(str(exc))
            return
        self._current_lesson = lesson
        self._quiz_answered = False
        self._quiz_correct = False
        self.lesson_title.setText(str(lesson.get("title") or "Bài học"))
        category_label = CATEGORY_LABELS.get(str(lesson.get("category")), str(lesson.get("category") or ""))
        self.lesson_meta.setText(
            f"Chủ đề: {category_label} · Cấp {lesson.get('level')} · {lesson.get('minutes')} phút"
        )
        self.lesson_summary.setText(str(lesson.get("summary") or ""))
        fen = str(lesson.get("practice_fen") or "8/8/8/8/8/8/8/8 w - - 0 1")
        try:
            board = Board(fen)
            self.lesson_board.set_position(
                fen,
                legal_moves=legal_moves_for_fen(fen),
                in_check=board.in_check(),
                animate=False,
            )
        except ValueError:
            self.lesson_board.set_position("8/8/8/8/8/8/8/8 w - - 0 1", legal_moves=[], animate=False)
        self._render_sections(lesson.get("sections") or [])
        self._render_quiz(lesson.get("quiz") or {})

    def _render_sections(self, sections: list[dict[str, Any]]) -> None:
        while self.sections_layout.count():
            item = self.sections_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for section in sections:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(4)
            heading = QLabel(str(section.get("heading") or ""))
            heading.setObjectName("CardTitle")
            text = QLabel(str(section.get("text") or ""))
            text.setWordWrap(True)
            text.setObjectName("Muted")
            card_layout.addWidget(heading)
            card_layout.addWidget(text)
            self.sections_layout.addWidget(card)

    def _render_quiz(self, quiz: dict[str, Any]) -> None:
        while self.quiz_options.count():
            item = self.quiz_options.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.quiz_question.setText(str(quiz.get("question") or "Chưa có câu hỏi cho bài này."))
        self.quiz_feedback.setText("")
        for option in quiz.get("options") or []:
            button = QPushButton(str(option))
            button.setObjectName("ChoiceCard")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, answer=str(option): self._answer_quiz(answer))
            self.quiz_options.addWidget(button)
        self.quiz_box.setVisible(bool(quiz))

    def _answer_quiz(self, answer: str) -> None:
        lesson = self._current_lesson
        if lesson is None:
            return
        quiz = lesson.get("quiz") or {}
        correct_answer = str(quiz.get("answer") or "")
        correct = answer == correct_answer
        self._quiz_answered = True
        self._quiz_correct = correct
        if correct:
            self.quiz_feedback.setText(f"Chính xác! Đáp án là {correct_answer}.")
            self.notifications.success("Đã trả lời đúng câu hỏi cuối bài.")
        else:
            self.quiz_feedback.setText(f"Chưa đúng. Đáp án đúng là: {correct_answer}.")
            self.notifications.info("Hãy đọc lại phần lý thuyết và thử lại.")
        if self.context.user is not None:
            try:
                score = 100 if correct else 40
                self.context.learning.complete_lesson(int(self.context.user["id"]), str(lesson["id"]), score)
                self._refresh_progress()
                self._refresh_plan()
                self._reload_lessons()
            except Exception as exc:
                self.notifications.error(str(exc))
        else:
            self.notifications.info("Đăng nhập để lưu tiến độ bài học.")

    def _refresh_glossary(self) -> None:
        query = self.glossary_search.text().strip()
        try:
            items = self.context.learning.glossary(query)
        except Exception as exc:
            self.notifications.error(str(exc))
            items = []
        while self.glossary_layout.count() > 1:
            item = self.glossary_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not items:
            empty = QLabel("Không tìm thấy thuật ngữ phù hợp.")
            empty.setObjectName("Faint")
            self.glossary_layout.insertWidget(0, empty)
            return
        for entry in items:
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 9, 12, 9)
            card_layout.setSpacing(3)
            term = QLabel(str(entry.get("term") or ""))
            term.setObjectName("CardTitle")
            definition = QLabel(str(entry.get("definition") or ""))
            definition.setWordWrap(True)
            definition.setObjectName("Muted")
            card_layout.addWidget(term)
            card_layout.addWidget(definition)
            self.glossary_layout.insertWidget(self.glossary_layout.count() - 1, card)

    def _refresh_drills(self) -> None:
        while self.drills_layout.count():
            item = self.drills_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for drill in self.context.learning.endgame_drills():
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(10)
            info = QVBoxLayout()
            title = QLabel(str(drill.get("title") or "Tàn cuộc"))
            title.setObjectName("CardTitle")
            goal = QLabel(str(drill.get("goal") or ""))
            goal.setWordWrap(True)
            goal.setObjectName("Muted")
            tip = QLabel(str(drill.get("tip") or ""))
            tip.setWordWrap(True)
            tip.setObjectName("Faint")
            info.addWidget(title)
            info.addWidget(goal)
            info.addWidget(tip)
            card_layout.addLayout(info, 1)
            start = QPushButton("Luyện ngay")
            start.setObjectName("Primary")
            start.clicked.connect(lambda _checked=False, data=dict(drill): self.drillRequested.emit(data))
            card_layout.addWidget(start, 0, Qt.AlignmentFlag.AlignVCenter)
            self.drills_layout.addWidget(card)

    def _refresh_plan(self) -> None:
        while self.plan_layout.count():
            item = self.plan_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if self.context.user is None:
            title = QLabel("Kế hoạch học cá nhân hóa")
            title.setObjectName("PageTitle")
            body = QLabel(
                "Đăng nhập để hệ thống tổng hợp kết quả câu đố, bài học và ván đấu gần đây thành kế hoạch học phù hợp."
            )
            body.setWordWrap(True)
            body.setObjectName("Muted")
            self.plan_layout.addWidget(title)
            self.plan_layout.addWidget(body)
            return
        try:
            plan = self.context.learning.study_plan(int(self.context.user["id"]))
        except Exception as exc:
            self.plan_layout.addWidget(QLabel(f"Không tạo được kế hoạch: {exc}"))
            return
        title = QLabel("Kế hoạch học cá nhân hóa")
        title.setObjectName("PageTitle")
        self.plan_layout.addWidget(title)
        record = plan.get("recent_record") or {}
        record_label = QLabel(
            f"10 ván gần đây: {record.get('wins', 0)} thắng · {record.get('losses', 0)} thua · {record.get('games', 0)} ván"
        )
        record_label.setObjectName("Mono")
        self.plan_layout.addWidget(record_label)
        weak = plan.get("weak_themes") or []
        if weak:
            weak_label = QLabel(
                "Chủ đề cần luyện: "
                + ", ".join(f"{item['theme']} ({item['rate']}%)" for item in weak[:5])
            )
            weak_label.setWordWrap(True)
            weak_label.setObjectName("Muted")
            self.plan_layout.addWidget(weak_label)
        for index, task in enumerate(plan.get("tasks") or []):
            card = QFrame()
            card.setObjectName("CardFlat")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(3)
            heading = QLabel(f"{index + 1}. {task.get('title')}")
            heading.setObjectName("CardTitle")
            detail = QLabel(str(task.get("detail") or ""))
            detail.setWordWrap(True)
            detail.setObjectName("Muted")
            card_layout.addWidget(heading)
            card_layout.addWidget(detail)
            self.plan_layout.addWidget(card)
        progress = plan.get("lesson_progress") or {}
        footer = QLabel(
            f"Bài học đã hoàn thành: {progress.get('completed', 0)}/{progress.get('total', 0)} ({progress.get('percent', 0)}%)."
        )
        footer.setObjectName("Faint")
        self.plan_layout.addWidget(footer)

    def shutdown(self) -> None:
        return None

    def apply_settings(self) -> None:
        settings = self.context.settings
        self.lesson_board.set_board_theme(settings.board_theme)
        self.lesson_board.set_piece_set(settings.piece_set)
        self.lesson_board.set_coordinates(settings.show_coordinates)
        self.lesson_board.set_animation_mode(settings.animation_mode if settings.animation else "off")
        self.lesson_board.set_particles_enabled(settings.particles)
        self.lesson_board.set_auto_promote(settings.auto_promote)


__all__ = ["LearnPage"]
