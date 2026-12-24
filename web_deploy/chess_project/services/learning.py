"""Lessons, progress, personalized study plan and endgame practice."""

from __future__ import annotations

from typing import Any

from chess_project.data.lessons import GLOSSARY, LESSONS
from chess_project.services.database import Database

ENDGAME_DRILLS: list[dict[str, Any]] = [
    {
        "id": "endgame-kq",
        "title": "Vua + Hậu đối Vua",
        "fen": "7k/8/8/8/8/8/8/4K2Q w - - 0 1",
        "bot_level": 1,
        "goal": "Chiếu hết Vua Đen trong vòng 20 nước.",
        "tip": "Dùng Hậu cắt không gian của Vua Đen, đưa Vua Trắng lên hỗ trợ rồi chiếu hết ở mép bàn.",
    },
    {
        "id": "endgame-kr",
        "title": "Vua + Xe đối Vua",
        "fen": "7k/8/8/8/8/8/8/4K2R w - - 0 1",
        "bot_level": 2,
        "goal": "Chiếu hết Vua Đen trong vòng 30 nước.",
        "tip": "Cắt Vua Đen bằng Xe, đưa Vua tiến lên đối diện, sau đó dùng Xe chiếu hết ở hàng cuối.",
    },
    {
        "id": "endgame-pawn",
        "title": "Vua + Tốt đối Vua",
        "fen": "4k3/8/4K3/8/8/8/4P3/8 w - - 0 1",
        "bot_level": 2,
        "goal": "Phong cấp tốt hoặc chiếu hết.",
        "tip": "Giữ quy tắc đối diện: đưa Vua lên trước tốt, chiếm ô then chốt trước khi đẩy tốt.",
    },
    {
        "id": "endgame-bishop",
        "title": "Vua + Tượng + Tốt",
        "fen": "4k3/8/8/8/8/8/4P3/4KB2 w - - 0 1",
        "bot_level": 2,
        "goal": "Đưa tốt phong cấp an toàn.",
        "tip": "Dùng Tượng kiểm soát ô phong cấp và che chắn Vua đối phương.",
    },
]


class LearningService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_lessons(self, category: str | None = None) -> list[dict[str, Any]]:
        lessons = LESSONS
        if category:
            lessons = [lesson for lesson in lessons if lesson["category"] == category]
        return [
            {
                "id": lesson["id"],
                "category": lesson["category"],
                "title": lesson["title"],
                "level": lesson["level"],
                "minutes": lesson["minutes"],
                "summary": lesson["summary"],
            }
            for lesson in lessons
        ]

    def get_lesson(self, lesson_id: str) -> dict[str, Any]:
        for lesson in LESSONS:
            if lesson["id"] == lesson_id:
                return dict(lesson)
        raise ValueError("Không tìm thấy bài học.")

    def glossary(self, query: str = "") -> list[dict[str, str]]:
        query = query.strip().lower()
        if not query:
            return list(GLOSSARY)
        return [
            item for item in GLOSSARY
            if query in item["term"].lower() or query in item["definition"].lower()
        ]

    def complete_lesson(self, user_id: int, lesson_id: str, score: int) -> dict[str, Any]:
        lesson = self.get_lesson(lesson_id)
        self.db.execute(
            """
            INSERT INTO lesson_progress (user_id, lesson_id, completed, score, updated_at)
            VALUES (?, ?, 1, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, lesson_id) DO UPDATE SET
                completed = 1,
                score = MAX(score, excluded.score),
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, lesson_id, max(0, min(100, int(score)))),
        )
        return {"lesson_id": lesson_id, "title": lesson["title"], "score": score, "completed": True}

    def progress(self, user_id: int) -> dict[str, Any]:
        rows = self.db.fetch_all("SELECT * FROM lesson_progress WHERE user_id = ?", (user_id,))
        by_lesson = {row["lesson_id"]: dict(row) for row in rows}
        items = []
        completed = 0
        for lesson in LESSONS:
            row = by_lesson.get(lesson["id"])
            done = bool(row and row["completed"])
            if done:
                completed += 1
            items.append(
                {
                    "lesson_id": lesson["id"],
                    "title": lesson["title"],
                    "category": lesson["category"],
                    "completed": done,
                    "score": int(row["score"]) if row else 0,
                }
            )
        return {
            "total": len(LESSONS),
            "completed": completed,
            "percent": round(completed / len(LESSONS) * 100, 1) if LESSONS else 0.0,
            "lessons": items,
        }

    def study_plan(self, user_id: int) -> dict[str, Any]:
        """Build a study plan from puzzle attempts, lesson progress and recent games."""
        attempts = self.db.fetch_all(
            "SELECT p.theme, SUM(a.solved) AS solved, COUNT(*) AS total FROM puzzle_attempts a JOIN puzzles p ON p.id = a.puzzle_id WHERE a.user_id = ? GROUP BY p.theme",
            (user_id,),
        )
        weak_themes: list[dict[str, Any]] = []
        for row in attempts:
            total = int(row["total"] or 0)
            solved = int(row["solved"] or 0)
            if total:
                weak_themes.append({"theme": row["theme"], "rate": round(solved / total * 100, 1), "total": total})
        weak_themes.sort(key=lambda item: item["rate"])
        recent_games = self.db.fetch_all(
            "SELECT result, opponent, played_at FROM game_history WHERE user_id = ? ORDER BY played_at DESC LIMIT 10",
            (user_id,),
        )
        wins = sum(1 for row in recent_games if row["result"] == "win")
        losses = sum(1 for row in recent_games if row["result"] == "loss")
        progress = self.progress(user_id)
        tasks: list[dict[str, str]] = []
        if weak_themes:
            tasks.append(
                {
                    "title": f"Luyện chủ đề {weak_themes[0]['theme']}",
                    "detail": f"Tỷ lệ đúng hiện tại {weak_themes[0]['rate']}%. Làm 5 câu ở mức vừa sức.",
                }
            )
        elif attempts:
            tasks.append({"title": "Tăng độ khó câu đố", "detail": "Bạn đã làm tốt các chủ đề hiện tại; hãy thử câu đố khó hơn một bậc."})
        else:
            tasks.append({"title": "Bắt đầu với câu đố chiếu hết", "detail": "Làm 3 câu đố mức 1 để hệ thống ghi nhận điểm yếu của bạn."})
        next_lesson = next((item for item in progress["lessons"] if not item["completed"]), None)
        if next_lesson:
            tasks.append({"title": f"Học bài: {next_lesson['title']}", "detail": "Đọc kỹ phần lý thuyết và hoàn thành câu hỏi cuối bài."})
        else:
            tasks.append({"title": "Ôn tập bài học", "detail": "Bạn đã hoàn thành mọi bài; hãy chơi một ván thực hành để áp dụng."})
        if losses > wins and recent_games:
            tasks.append({"title": "Phân tích ván thua gần nhất", "detail": "Mở Analysis, xem các nước bị phân loại Sai lầm hoặc Sai nghiêm trọng."})
        else:
            tasks.append({"title": "Chơi một ván xếp hạng", "detail": "Áp dụng kiến thức vừa học trong ván 10+0 hoặc 15+10."})
        return {
            "weak_themes": weak_themes,
            "lesson_progress": progress,
            "recent_record": {"wins": wins, "losses": losses, "games": len(recent_games)},
            "tasks": tasks,
        }

    def endgame_drills(self) -> list[dict[str, Any]]:
        return [dict(drill) for drill in ENDGAME_DRILLS]

    def endgame_drill(self, drill_id: str) -> dict[str, Any]:
        for drill in ENDGAME_DRILLS:
            if drill["id"] == drill_id:
                return dict(drill)
        raise ValueError("Không tìm thấy bài luyện tàn cuộc.")


__all__ = ["LearningService", "ENDGAME_DRILLS"]
