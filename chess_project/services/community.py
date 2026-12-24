"""Profiles, achievements, friends, clubs, classes and community feed."""

from __future__ import annotations

import secrets
from typing import Any

from .database import Database

ACHIEVEMENTS: list[dict[str, str]] = [
    {"code": "first_game", "title": "Ván đầu tiên", "description": "Hoàn thành ván cờ đầu tiên."},
    {"code": "first_win", "title": "Chiến thắng đầu tay", "description": "Thắng một ván cờ."},
    {"code": "puzzle_rookie", "title": "Người giải đố", "description": "Giải đúng 5 câu đố."},
    {"code": "lesson_starter", "title": "Học viên chăm chỉ", "description": "Hoàn thành 3 bài học."},
    {"code": "five_games", "title": "Kỳ thủ kiên trì", "description": "Chơi 5 ván cờ."},
    {"code": "club_member", "title": "Thành viên câu lạc bộ", "description": "Tham gia một câu lạc bộ."},
    {"code": "stockfish_slayer", "title": "Thử thách Stockfish", "description": "Thắng một ván đấu với Stockfish."},
]


class AchievementService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def unlock(self, user_id: int, code: str) -> bool:
        existing = self.db.fetch_one(
            "SELECT 1 FROM achievements WHERE user_id = ? AND code = ?", (user_id, code)
        )
        if existing is not None:
            return False
        self.db.execute("INSERT INTO achievements (user_id, code) VALUES (?, ?)", (user_id, code))
        return True

    def check_after_game(self, user_id: int) -> list[str]:
        unlocked: list[str] = []
        games = self.db.fetch_one("SELECT COUNT(*) AS total FROM game_history WHERE user_id = ?", (user_id,))
        total_games = int(games["total"]) if games else 0
        if total_games >= 1 and self.unlock(user_id, "first_game"):
            unlocked.append("first_game")
        if total_games >= 5 and self.unlock(user_id, "five_games"):
            unlocked.append("five_games")
        wins = self.db.fetch_one(
            "SELECT COUNT(*) AS total FROM game_history WHERE user_id = ? AND result = 'win'", (user_id,)
        )
        if wins and int(wins["total"]) >= 1 and self.unlock(user_id, "first_win"):
            unlocked.append("first_win")
        solved = self.db.fetch_one(
            "SELECT COUNT(*) AS total FROM puzzle_attempts WHERE user_id = ? AND solved = 1", (user_id,)
        )
        if solved and int(solved["total"]) >= 5 and self.unlock(user_id, "puzzle_rookie"):
            unlocked.append("puzzle_rookie")
        lessons = self.db.fetch_one(
            "SELECT COUNT(*) AS total FROM lesson_progress WHERE user_id = ? AND completed = 1", (user_id,)
        )
        if lessons and int(lessons["total"]) >= 3 and self.unlock(user_id, "lesson_starter"):
            unlocked.append("lesson_starter")
        stockfish_win = self.db.fetch_one(
            """
            SELECT COUNT(*) AS total FROM game_history gh
            JOIN games g ON g.id = gh.game_id
            WHERE gh.user_id = ? AND gh.result = 'win' AND g.engine_used = 'stockfish'
            """,
            (user_id,),
        )
        if stockfish_win and int(stockfish_win["total"]) >= 1 and self.unlock(user_id, "stockfish_slayer"):
            unlocked.append("stockfish_slayer")
        return unlocked

    def for_user(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT code, unlocked_at FROM achievements WHERE user_id = ?", (user_id,))
        unlocked = {row["code"]: row["unlocked_at"] for row in rows}
        return [
            {
                **achievement,
                "unlocked": achievement["code"] in unlocked,
                "unlocked_at": unlocked.get(achievement["code"]),
            }
            for achievement in ACHIEVEMENTS
        ]


class CommunityService:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- Friends ----
    def send_friend_request(self, user_id: int, friend_id: int) -> dict[str, Any]:
        if user_id == friend_id:
            raise ValueError("Không thể tự kết bạn với chính mình.")
        target = self.db.fetch_one("SELECT id FROM users WHERE id = ?", (friend_id,))
        if target is None:
            raise ValueError("Không tìm thấy người dùng.")
        existing = self.db.fetch_one(
            "SELECT status FROM friendships WHERE (user_id = ? AND friend_id = ?) OR (user_id = ? AND friend_id = ?)",
            (user_id, friend_id, friend_id, user_id),
        )
        if existing is not None:
            return {"status": existing["status"], "message": "Lời mời hoặc tình bạn đã tồn tại."}
        self.db.execute(
            "INSERT INTO friendships (user_id, friend_id, status) VALUES (?, ?, 'pending')",
            (user_id, friend_id),
        )
        return {"status": "pending", "message": "Đã gửi lời mời kết bạn."}

    def respond_friend_request(self, user_id: int, requester_id: int, accept: bool) -> dict[str, Any]:
        row = self.db.fetch_one(
            "SELECT * FROM friendships WHERE user_id = ? AND friend_id = ? AND status = 'pending'",
            (requester_id, user_id),
        )
        if row is None:
            raise ValueError("Không tìm thấy lời mời kết bạn.")
        if accept:
            self.db.execute(
                "UPDATE friendships SET status = 'accepted' WHERE user_id = ? AND friend_id = ?",
                (requester_id, user_id),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO friendships (user_id, friend_id, status) VALUES (?, ?, 'accepted')",
                (user_id, requester_id),
            )
        else:
            self.db.execute(
                "DELETE FROM friendships WHERE user_id = ? AND friend_id = ?",
                (requester_id, user_id),
            )
        return {"accepted": accept}

    def friends(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT u.id, u.username, u.display_name, u.elo, u.elo_original, u.elo_stockfish
            FROM friendships f JOIN users u ON u.id = f.friend_id
            WHERE f.user_id = ? AND f.status = 'accepted'
            ORDER BY u.username
            """,
            (user_id,),
        )
        return [dict(row) for row in rows]

    def pending_requests(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT u.id, u.username, u.display_name
            FROM friendships f JOIN users u ON u.id = f.user_id
            WHERE f.friend_id = ? AND f.status = 'pending'
            """,
            (user_id,),
        )
        return [dict(row) for row in rows]

    def remove_friend(self, user_id: int, friend_id: int) -> None:
        self.db.execute(
            "DELETE FROM friendships WHERE (user_id = ? AND friend_id = ?) OR (user_id = ? AND friend_id = ?)",
            (user_id, friend_id, friend_id, user_id),
        )

    # ---- Clubs ----
    def create_club(self, owner_id: int, name: str, description: str) -> dict[str, Any]:
        name = name.strip()[:60]
        if len(name) < 3:
            raise ValueError("Tên câu lạc bộ phải có ít nhất 3 ký tự.")
        club_id = self.db.execute(
            "INSERT INTO clubs (name, description, owner_id) VALUES (?, ?, ?)",
            (name, description.strip()[:300], owner_id),
        )
        self.db.execute(
            "INSERT OR IGNORE INTO club_members (club_id, user_id, role) VALUES (?, ?, 'owner')",
            (club_id, owner_id),
        )
        AchievementService(self.db).unlock(owner_id, "club_member")
        return self.get_club(club_id)

    def list_clubs(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT c.*, COUNT(cm.user_id) AS members
            FROM clubs c LEFT JOIN club_members cm ON cm.club_id = c.id
            GROUP BY c.id ORDER BY members DESC, c.name
            """
        )
        return [self._club_dict(row) for row in rows]

    def get_club(self, club_id: int) -> dict[str, Any]:
        row = self.db.fetch_one(
            """
            SELECT c.*, COUNT(cm.user_id) AS members
            FROM clubs c LEFT JOIN club_members cm ON cm.club_id = c.id
            WHERE c.id = ? GROUP BY c.id
            """,
            (club_id,),
        )
        if row is None:
            raise ValueError("Không tìm thấy câu lạc bộ.")
        data = self._club_dict(row)
        members = self.db.fetch_all(
            """
            SELECT u.id, u.username, u.display_name, cm.role
            FROM club_members cm JOIN users u ON u.id = cm.user_id
            WHERE cm.club_id = ? ORDER BY cm.joined_at
            """,
            (club_id,),
        )
        data["member_list"] = [dict(member) for member in members]
        return data

    def join_club(self, club_id: int, user_id: int) -> dict[str, Any]:
        club = self.get_club(club_id)
        self.db.execute(
            "INSERT OR IGNORE INTO club_members (club_id, user_id, role) VALUES (?, ?, 'member')",
            (club_id, user_id),
        )
        AchievementService(self.db).unlock(user_id, "club_member")
        return {"club": club["name"], "joined": True}

    def leave_club(self, club_id: int, user_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT owner_id FROM clubs WHERE id = ?", (club_id,))
        if row is None:
            raise ValueError("Không tìm thấy câu lạc bộ.")
        if row["owner_id"] == user_id:
            raise ValueError("Chủ câu lạc bộ không thể rời đi; hãy xóa câu lạc bộ nếu muốn.")
        self.db.execute("DELETE FROM club_members WHERE club_id = ? AND user_id = ?", (club_id, user_id))
        return {"left": True}

    @staticmethod
    def _club_dict(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "owner_id": row["owner_id"],
            "members": int(row["members"]),
            "created_at": row["created_at"],
        }

    # ---- Classes ----
    def create_class(self, teacher_id: int, name: str, description: str) -> dict[str, Any]:
        name = name.strip()[:80]
        if len(name) < 3:
            raise ValueError("Tên lớp phải có ít nhất 3 ký tự.")
        join_code = secrets.token_hex(3).upper()
        class_id = self.db.execute(
            "INSERT INTO classes (name, description, teacher_id, join_code) VALUES (?, ?, ?, ?)",
            (name, description.strip()[:300], teacher_id, join_code),
        )
        self.db.execute(
            "INSERT OR IGNORE INTO class_members (class_id, user_id) VALUES (?, ?)",
            (class_id, teacher_id),
        )
        return self.get_class(class_id)

    def get_class(self, class_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM classes WHERE id = ?", (class_id,))
        if row is None:
            raise ValueError("Không tìm thấy lớp học.")
        members = self.db.fetch_all(
            "SELECT u.id, u.username, u.display_name FROM class_members cm JOIN users u ON u.id = cm.user_id WHERE cm.class_id = ?",
            (class_id,),
        )
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "teacher_id": row["teacher_id"],
            "join_code": row["join_code"],
            "created_at": row["created_at"],
            "members": [dict(member) for member in members],
        }

    def list_classes(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT c.* FROM classes c JOIN class_members cm ON cm.class_id = c.id
            WHERE cm.user_id = ? ORDER BY c.created_at DESC
            """,
            (user_id,),
        )
        return [self.get_class(row["id"]) for row in rows]

    def join_class(self, user_id: int, join_code: str) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT id FROM classes WHERE join_code = ?", (join_code.strip().upper(),))
        if row is None:
            raise ValueError("Mã lớp không hợp lệ.")
        self.db.execute(
            "INSERT OR IGNORE INTO class_members (class_id, user_id) VALUES (?, ?)",
            (row["id"], user_id),
        )
        return self.get_class(row["id"])

    def community_overview(self, user_id: int | None = None) -> dict[str, Any]:
        users = self.db.fetch_all(
            "SELECT id, username, display_name, elo, elo_original, elo_stockfish FROM users ORDER BY elo DESC LIMIT 20"
        )
        return {
            "leaderboard": [dict(row) for row in users],
            "clubs": self.list_clubs(),
            "classes": self.list_classes(user_id) if user_id else [],
            "friends": self.friends(user_id) if user_id else [],
            "pending_requests": self.pending_requests(user_id) if user_id else [],
        }


__all__ = ["AchievementService", "CommunityService", "ACHIEVEMENTS"]
