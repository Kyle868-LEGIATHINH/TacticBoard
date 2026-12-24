"""A small, original opening book of standard named chess openings."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OpeningLine:
    eco: str
    name: str
    moves_uci: tuple[str, ...]
    description: str


OPENINGS: tuple[OpeningLine, ...] = (
    OpeningLine("C50", "Khai cuộc Ý (Italian Game)", ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4"),
                "Phát triển tượng nhanh, kiểm soát trung tâm và nhắm vào f7."),
    OpeningLine("C60", "Khai cuộc Tây Ban Nha (Ruy Lopez)", ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5"),
                "Gây áp lực lên mã c6, tranh chấp trung tâm bằng c3 và d4."),
    OpeningLine("B20", "Khai cuộc Sicily (Sicilian Defence)", ("e2e4", "c7c5"),
                "Đổi cánh để tạo thế trận bất đối xứng, giàu cơ hội thắng."),
    OpeningLine("C00", "Khai cuộc Pháp (French Defence)", ("e2e4", "e7e6"),
                "Chắc chắn ở trung tâm, chuẩn bị d7d5 phản công."),
    OpeningLine("B10", "Khai cuộc Caro-Kann", ("e2e4", "c7c6"),
                "Chuẩn bị d7d5 mà không chặn tượng c8, thế trận vững chắc."),
    OpeningLine("D06", "Gambit Hậu (Queen's Gambit)", ("d2d4", "d7d5", "c2c4"),
                "Hy sinh tạm thời tốt c để giành trung tâm và mở cột."),
    OpeningLine("D02", "Hệ thống Luân Đôn (London System)", ("d2d4", "d7d5", "g1f3", "g8f6", "c1f4"),
                "Phát triển tượng lên f4 trước khi hoàn thiện cấu trúc tốt."),
    OpeningLine("E60", "Khai cuộc Ấn Độ Vua (King's Indian Defence)", ("d2d4", "g8f6", "c2c4", "g7g6"),
                "Nhường trung tâm để phản công mạnh ở cánh vua."),
    OpeningLine("A04", "Khai cuộc Réti", ("g1f3", "d7d5", "c2c4"),
                "Kiểm soát trung tâm từ xa bằng các quân nhẹ."),
    OpeningLine("C20", "Khai cuộc Nhà vua (King's Pawn)", ("e2e4", "e7e5"),
                "Chiếm trung tâm ngay từ nước đầu, mở đường cho tượng và hậu."),
    OpeningLine("A00", "Khai cuộc Nhà vua Anh (English Opening)", ("c2c4",),
                "Kiểm soát ô d5 từ cánh, linh hoạt chuyển sang nhiều hệ thống."),
    OpeningLine("B01", "Khai cuộc Scandinavia", ("e2e4", "d7d5"),
                "Thách thức trung tâm ngay lập tức, thường đổi hậu sớm."),
)

OPENING_PREFIXES: frozenset[tuple[str, ...]] = frozenset(line.moves_uci for line in OPENINGS)


def find_opening(moves_uci: list[str]) -> OpeningLine | None:
    best: OpeningLine | None = None
    for line in OPENINGS:
        if len(line.moves_uci) <= len(moves_uci) and tuple(moves_uci[: len(line.moves_uci)]) == line.moves_uci:
            if best is None or len(line.moves_uci) > len(best.moves_uci):
                best = line
    return best


def is_book_move(moves_uci: list[str]) -> bool:
    """Return True when the move sequence starts with a known opening line."""
    sequence = tuple(moves_uci)
    for prefix in OPENING_PREFIXES:
        if len(prefix) <= len(sequence) and sequence[: len(prefix)] == prefix:
            return True
    # Also accept any move that continues a shorter prefix within 12 plies.
    for line in OPENINGS:
        if len(sequence) <= len(line.moves_uci) and sequence == line.moves_uci[: len(sequence)]:
            return True
    return False


__all__ = ["OpeningLine", "OPENINGS", "find_opening", "is_book_move"]
