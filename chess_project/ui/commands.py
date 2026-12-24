"""Command parser shared by the terminal interface."""

from __future__ import annotations

from dataclasses import dataclass

COMMAND_HELP: dict[str, str] = {
    "help": "Hiển thị danh sách lệnh.",
    "new": "Ván mới: new bot <1-8> [white|black] [engine] [bullet|blitz|rapid|daily] | new friend | new practice <1-8> | new lan-host | new lan-join <host> <port>",
    "move": "Đi nước theo UCI, ví dụ: move e2e4.",
    "hint": "Xin gợi ý nước đi (chỉ ván với máy/luyện tập/phân tích).",
    "undo": "Hoàn lại nước đi trong ván với máy/luyện tập.",
    "draw": "Đề nghị hòa.",
    "accept": "Chấp nhận đề nghị hòa.",
    "resign": "Đầu hàng.",
    "flip": "Lật bàn cờ (phím X).",
    "focus": "Bật/tắt chế độ tập trung (phím Z).",
    "engine": "Xem hoặc đổi engine: engine stockfish | original (chỉ luyện tập/phân tích).",
    "analysis": "Mở bảng phân tích nước đi của ván hiện tại.",
    "puzzles": "Danh sách câu đố và mở câu đố: puzzles [id].",
    "lesson": "Học bài: lesson [id] | lessons.",
    "login": "Đăng nhập: login <username> <password>.",
    "register": "Đăng ký: register <username> <email> <password>.",
    "profile": "Xem hồ sơ, Elo và thành tích.",
    "settings": "Cài đặt giao diện và engine phân tích.",
    "watch": "Xem ván bot-vs-bot đang diễn ra.",
    "community": "Cộng đồng: bạn bè, câu lạc bộ, lớp học.",
    "quit": "Thoát ứng dụng.",
}


@dataclass(slots=True)
class ParsedCommand:
    name: str
    args: list[str]


def parse_command(text: str) -> ParsedCommand:
    parts = text.strip().split()
    if not parts:
        return ParsedCommand("", [])
    return ParsedCommand(parts[0].lower(), parts[1:])


def help_text() -> str:
    lines = ["Lệnh khả dụng:"]
    for name, description in COMMAND_HELP.items():
        lines.append(f"  {name:<10} {description}")
    return "\n".join(lines)


__all__ = ["ParsedCommand", "parse_command", "help_text", "COMMAND_HELP"]
