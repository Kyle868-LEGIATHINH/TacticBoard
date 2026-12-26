"""Move classification and game analysis.

Classification criteria (centipawn loss is measured from the mover's view):
* Book: move follows a known opening line from openings.py.
* Brilliant: best move, no loss, a genuine material sacrifice that is not
  already a trivial winning position (pre-move eval below +600 cp) and leaves
  the mover at least equal.
* Great: best move that is clearly the only good choice (second-best move is
  at least 150 cp worse) or saves/converts a critical position.
* Best: matches the engine's top choice (within 5 cp of best).
* Excellent: loses at most 20 cp.
* Good: loses at most 50 cp.
* Inaccuracy: loses 51-149 cp.
* Mistake: loses 150-299 cp.
* Miss: a forced mate or winning tactical opportunity existed, and the move
  misses it while losing at least 100 cp.
* Blunder: loses at least 300 cp, or turns a non-losing position into a lost one.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .board import Board
from .constants import BLACK, WHITE, piece_color, piece_type, square_name
from .evaluation import MATE_SCORE, MATE_THRESHOLD, PIECE_VALUES
from .move import move_flags, move_from, move_promo, move_to, MOVE_CAPTURE
from .openings import is_book_move
from .search import Searcher, SearchResult, format_score
from .base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    EngineAnalysis,
    create_engine,
    engine_label,
    select_engine,
)


CLASSIFICATION_ORDER = (
    "Brilliant",
    "Great",
    "Best",
    "Excellent",
    "Good",
    "Book",
    "Inaccuracy",
    "Mistake",
    "Miss",
    "Blunder",
)

CLASSIFICATION_VI = {
    "Brilliant": "Tuyệt tác",
    "Great": "Xuất sắc",
    "Best": "Tốt nhất",
    "Excellent": "Rất tốt",
    "Good": "Tốt",
    "Book": "Sách khai cuộc",
    "Inaccuracy": "Chưa chính xác",
    "Mistake": "Sai lầm",
    "Miss": "Bỏ lỡ",
    "Blunder": "Sai nghiêm trọng",
}


@dataclass(slots=True)
class MoveReport:
    ply: int
    move_number: int
    color: str
    uci: str
    san: str
    classification: str
    classification_vi: str
    loss_cp: int
    eval_before: int
    eval_after: int
    best_uci: str
    best_san: str
    best_eval: int
    accuracy: float
    explanation: str
    pv: list[str] = field(default_factory=list)
    top_moves: list[dict[str, object]] = field(default_factory=list)
    engine: str = ORIGINAL_MODEL


@dataclass(slots=True)
class GameAnalysis:
    moves: list[MoveReport]
    white_accuracy: float
    black_accuracy: float
    eval_graph: list[dict[str, object]]
    opening_name: str | None
    summary: str
    engine: str = ORIGINAL_MODEL
    engine_message: str | None = None


def centipawn_accuracy(loss_cp: int) -> float:
    """Lichess-style win-probability curve, returned as 0-100 accuracy."""
    loss = max(0, loss_cp)
    value = 103.1668 * math.exp(-0.04354 * loss) - 3.1669
    return round(max(0.0, min(100.0, value)), 2)


def _mover_perspective(score_white: int, color: int) -> int:
    return score_white if color == WHITE else -score_white


def _is_sacrifice(board: Board, move: int) -> bool:
    """True when the moved piece can be captured by a lower-valued enemy piece."""
    from_square = move_from(move)
    to_square = move_to(move)
    moved = board.squares[from_square]
    if moved < 0:
        return False
    mover = piece_color(moved)
    moving_type = piece_type(moved)
    if moving_type == 5:
        return False
    board.make_move(move)
    attackers = board.attackers_to(to_square, mover ^ 1)
    if not attackers:
        board.unmake_move()
        return False
    enemy_value = PIECE_VALUES[moving_type]
    # If the square is defended by a pawn, it is not a pure sacrifice unless
    # the enemy can win material on balance.
    lowest_attacker = 6
    bits = attackers
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        attacker_type = piece_type(board.squares[square])
        lowest_attacker = min(lowest_attacker, attacker_type)
    defended = bool(board.attackers_to(to_square, mover))
    board.unmake_move()
    if defended:
        return enemy_value - PIECE_VALUES[lowest_attacker] >= 200
    return PIECE_VALUES[lowest_attacker] < enemy_value


def _move_features(board: Board, move: int) -> dict[str, bool]:
    from_square = move_from(move)
    to_square = move_to(move)
    piece = board.squares[from_square]
    board.make_move(move)
    features = {
        "capture": bool(move_flags(move) & MOVE_CAPTURE),
        "check": board.in_check(),
        "promotion": bool(move_promo(move)),
        "castle": bool(move_flags(move) & (1 << 17)),
        "threat": False,
        "defense": False,
        "sacrifice": False,
    }
    if piece >= 0:
        enemy_color = piece_color(piece) ^ 1
        attackers = board.attackers_to(to_square, enemy_color)
        features["sacrifice"] = bool(attackers)
    # A threat is a move that attacks an enemy piece worth at least as much.
    enemy_color = board.turn
    own_color = enemy_color ^ 1
    enemy_valuable = 0
    for ptype in range(1, 6):
        enemy_valuable |= board.bitboards[enemy_color * 6 + ptype]
    attacked = 0
    for ptype in (1, 2, 3, 4):
        own_pieces = board.bitboards[own_color * 6 + ptype]
        bits = own_pieces
        while bits:
            least = bits & -bits
            square = least.bit_length() - 1
            bits ^= least
            from .attacks import sliding_attacks
            attacked |= sliding_attacks(ptype, square, board.occupancy)
    if attacked & enemy_valuable:
        features["threat"] = True
    # Defense: does the move defend a friendly piece that was attacked?
    own_pieces = board.color_occ[own_color]
    defended = 0
    for ptype in (1, 2, 3, 4, 5):
        bits = board.bitboards[own_color * 6 + ptype]
        while bits:
            least = bits & -bits
            square = least.bit_length() - 1
            bits ^= least
            from .attacks import sliding_attacks
            defended |= sliding_attacks(ptype, square, board.occupancy)
    if defended & own_pieces & ~(1 << to_square):
        features["defense"] = True
    board.unmake_move()
    return features


def _classification(
    board: Board,
    move: int,
    loss_cp: int,
    best_score: int,
    second_score: int,
    eval_after_mover: int,
    is_book: bool,
    is_best: bool,
    features: dict[str, bool],
    sacrifice: bool,
) -> str:
    if is_book:
        return "Book"
    best_mate = best_score > MATE_THRESHOLD
    missed_mate = best_mate and not is_best and loss_cp >= 100
    missed_tactic = (not is_best) and loss_cp >= 150 and best_score >= 150
    if missed_mate or missed_tactic:
        return "Miss"
    if loss_cp >= 300:
        return "Blunder"
    if loss_cp >= 150:
        return "Mistake"
    if loss_cp >= 51:
        return "Inaccuracy"
    if is_best and sacrifice and features.get("sacrifice") and best_score <= 600 and eval_after_mover >= -50:
        return "Brilliant"
    only_move_gap = best_score - second_score if second_score > -MATE_SCORE else 0
    if is_best and (only_move_gap >= 150 or (features.get("check") and loss_cp <= 5 and only_move_gap >= 80)):
        return "Great"
    if is_best:
        return "Best"
    if loss_cp <= 20:
        return "Excellent"
    if loss_cp <= 50:
        return "Good"
    return "Inaccuracy"


def _explanation(
    classification: str,
    features: dict[str, bool],
    best_san: str,
    best_score: int,
    loss_cp: int,
    mate_in: int | None,
) -> str:
    if classification == "Book":
        return "Nước đi theo sách khai cuộc, phát triển quân và kiểm soát trung tâm."
    if classification == "Brilliant":
        return "Hy sinh quân hợp lý để giành thế trận thắng hoặc bù lại bằng thế công mạnh."
    if classification == "Great":
        return "Nước đi then chốt, gần như là lựa chọn duy nhất giữ được thế trận."
    if classification == "Miss":
        if mate_in is not None:
            return f"Bỏ lỡ cơ hội chiếu hết; {best_san} thắng ngay."
        return f"Bỏ lỡ đòn chiến thuật mạnh; nước tốt nhất là {best_san}."
    if classification == "Blunder":
        return f"Sai nghiêm trọng, mất khoảng {loss_cp / 100:.1f} tốt; nên đi {best_san}."
    if classification == "Mistake":
        return f"Sai lầm, mất khoảng {loss_cp / 100:.1f} tốt; {best_san} tốt hơn."
    if classification == "Inaccuracy":
        return f"Chưa chính xác, mất khoảng {loss_cp / 100:.1f} tốt; cân nhắc {best_san}."
    reasons: list[str] = []
    if features.get("capture"):
        reasons.append("ăn quân")
    if features.get("check"):
        reasons.append("chiếu vua")
    if features.get("promotion"):
        reasons.append("phong cấp")
    if features.get("castle"):
        reasons.append("nhập thành an toàn")
    if features.get("threat"):
        reasons.append("tạo đe dọa")
    if features.get("defense"):
        reasons.append("bảo vệ quân")
    if not reasons:
        reasons.append("cải thiện vị trí quân")
    return "Nước đi " + ", ".join(reasons) + f"; đánh giá {format_score(best_score)}."


def analyze_position(
    board: Board,
    depth: int = 2,
    movetime_ms: int | None = 180,
    multi_pv: int = 3,
    searcher: Searcher | None = None,
) -> SearchResult:
    engine = searcher or Searcher()
    return engine.search(board, depth=depth, movetime_ms=movetime_ms, multi_pv=multi_pv)


def _engine_line_to_result(
    board: Board,
    analysis: EngineAnalysis,
    *,
    depth: int,
    movetime_ms: int | None,
) -> tuple[int | None, int, list[tuple[int, int, list[int]]], str]:
    """Convert an external engine analysis into built-in SearchResult shapes.

    Both Stockfish and the built-in searcher report scores from the side to
    move's perspective, which is also the perspective SearchResult expects.
    """
    legal = board.legal_moves()
    by_uci = {board.uci_for_move(move): move for move in legal}
    best_move = by_uci.get(analysis.best_move or "")
    if best_move is None and legal:
        best_move = legal[0]

    def side_score(score_cp: int | None, mate_in: int | None) -> int:
        if mate_in is not None:
            mate = MATE_SCORE - abs(mate_in) * 2
            return mate if mate_in > 0 else -mate
        return int(score_cp or 0)

    mover_score = side_score(analysis.score_cp, analysis.mate_in)
    lines: list[tuple[int, int, list[int]]] = []
    for line in analysis.lines:
        mover_line_score = side_score(line.score_cp, line.mate_in)
        pv_moves: list[int] = []
        temp = board.copy()
        for uci in line.pv:
            try:
                pv_move = temp.parse_uci(uci)
            except ValueError:
                break
            pv_moves.append(pv_move)
            temp.make_move(pv_move)
        first_move = pv_moves[0] if pv_moves else best_move
        if first_move is not None:
            lines.append((first_move, mover_line_score, pv_moves))
    if not lines and best_move is not None:
        lines.append((best_move, mover_score, [best_move]))
    return best_move, mover_score, lines, analysis.engine


def _search_result_from_analysis(
    board: Board,
    analysis: EngineAnalysis,
    *,
    depth: int,
    movetime_ms: int | None,
) -> SearchResult:
    best_move, mover_score, lines, _engine = _engine_line_to_result(
        board, analysis, depth=depth, movetime_ms=movetime_ms
    )
    pv = lines[0][2] if lines else ([] if best_move is None else [best_move])
    return SearchResult(
        best_move=best_move,
        score=mover_score,
        depth=analysis.depth or depth,
        nodes=analysis.nodes,
        time_ms=analysis.time_ms,
        pv=pv,
        multipv=lines,
        mate_in=analysis.mate_in,
    )


def analyze_with_engine(
    board: Board,
    *,
    preference: str = "stockfish",
    depth: int = 3,
    movetime_ms: int | None = 300,
    multi_pv: int = 3,
    config_path: str | None = None,
    binary: str | None = None,
    strength: Any = None,
) -> tuple[SearchResult, EngineAnalysis]:
    """Analyze with Stockfish when selected/available, otherwise built-in."""
    resolved, message, resolved_binary = select_engine(
        preference,
        config_path=config_path,
        binary=binary,
    )
    engine = create_engine(
        resolved,
        config_path=config_path,
        binary=resolved_binary if resolved == STOCKFISH_ENGINE else None,
        strength=strength if resolved == STOCKFISH_ENGINE else None,
    )
    try:
        analysis = engine.analyse(
            board,
            depth=depth,
            movetime_ms=movetime_ms,
            multipv=multi_pv,
        )
    finally:
        engine.close()
    if analysis.engine == STOCKFISH_ENGINE:
        result = _search_result_from_analysis(board, analysis, depth=depth, movetime_ms=movetime_ms)
        return result, analysis
    analysis.error = message
    result = _search_result_from_analysis(board, analysis, depth=depth, movetime_ms=movetime_ms)
    return result, analysis


def analyze_move(
    board: Board,
    move: int,
    depth: int = 2,
    movetime_ms: int | None = 150,
    history_uci: list[str] | None = None,
    searcher: Searcher | None = None,
    engine_preference: str = "stockfish",
    config_path: str | None = None,
    binary: str | None = None,
    strength: Any = None,
) -> MoveReport:
    working = board.copy()
    mover = working.turn
    san = working.move_to_san(move)
    engine = searcher or Searcher()
    before, before_analysis = analyze_with_engine(
        working,
        preference=engine_preference,
        depth=depth,
        movetime_ms=movetime_ms,
        multi_pv=2,
        config_path=config_path,
        binary=binary,
        strength=strength,
    )
    engine_name = before_analysis.engine
    before_white = before.score if mover == WHITE else -before.score
    if not before.multipv:
        before.multipv = [(move, before.score, before.pv)]
    best_move = before.multipv[0][0]
    best_score = before.multipv[0][1]
    second_score = before.multipv[1][1] if len(before.multipv) > 1 else -MATE_SCORE
    best_san = working.move_to_san(best_move) if best_move else san
    features = _move_features(working, move)
    sacrifice = _is_sacrifice(working, move)

    working.make_move(move)
    after_result, after_analysis = analyze_with_engine(
        working,
        preference=engine_preference,
        depth=depth,
        movetime_ms=movetime_ms,
        multi_pv=1,
        config_path=config_path,
        binary=binary,
        strength=strength,
    )
    engine_name = after_analysis.engine
    after_white = after_result.score if working.turn == WHITE else -after_result.score
    after_mover = _mover_perspective(after_white, mover)
    working.unmake_move()

    # Loss is measured against the best move found before playing.
    loss = max(0, best_score - after_mover)
    if best_score > MATE_THRESHOLD:
        loss = max(loss, 300)
    is_best = move == best_move or loss <= 5
    sequence = list(history_uci or [])
    sequence.append(working.uci_for_move(move))
    book = is_book_move(sequence)
    if book:
        loss = 0
        is_best = True
    classification = _classification(
        working,
        move,
        loss,
        best_score,
        second_score,
        after_mover,
        book,
        is_best,
        features,
        sacrifice,
    )
    mate_in = None
    if best_score > MATE_THRESHOLD:
        mate_in = (MATE_SCORE - best_score + 1) // 2
    explanation = _explanation(classification, features, best_san, best_score, loss, mate_in)
    top_moves = []
    for candidate, candidate_score, candidate_pv in before.multipv[:3]:
        candidate_san = working.move_to_san(candidate)
        top_moves.append(
            {
                "uci": working.uci_for_move(candidate),
                "san": candidate_san,
                "score": candidate_score,
                "score_text": format_score(candidate_score),
                "pv": [working.uci_for_move(m) if m in working.legal_moves() else "" for m in candidate_pv[:5]],
            }
        )
    return MoveReport(
        ply=len(history_uci or []),
        move_number=working.fullmove_number,
        color="white" if mover == WHITE else "black",
        uci=working.uci_for_move(move),
        san=san,
        classification=classification,
        classification_vi=CLASSIFICATION_VI[classification],
        loss_cp=loss,
        eval_before=before_white,
        eval_after=after_white,
        best_uci=working.uci_for_move(best_move),
        best_san=best_san,
        best_eval=best_score,
        accuracy=100.0 if book else centipawn_accuracy(loss),
        explanation=explanation,
        pv=[working.uci_for_move(m) for m in before.pv[:5] if m in working.legal_moves()],
        top_moves=top_moves,
        engine=engine_name,
    )


def _terminal_search_result(board: Board) -> SearchResult | None:
    """Return an immediate SearchResult for game-over positions without searching."""
    outcome = board.outcome(claim_draw=False)
    if outcome is None:
        return None
    side, _reason = outcome
    if side == "draw":
        return SearchResult(best_move=None, score=0, depth=0, nodes=0, time_ms=0, pv=[], multipv=[], mate_in=0)
    # The side to move has been checkmated.
    return SearchResult(
        best_move=None,
        score=-MATE_SCORE,
        depth=0,
        nodes=0,
        time_ms=0,
        pv=[],
        multipv=[],
        mate_in=0,
    )


def _evaluate_position_with_handle(
    board: Board,
    engine: Any | None,
    searcher: Searcher,
    *,
    engine_name: str,
    depth: int,
    movetime_ms: int | None,
    multi_pv: int,
) -> tuple[SearchResult, str]:
    """Evaluate one position reusing an open Stockfish process or built-in Searcher."""
    terminal = _terminal_search_result(board)
    if terminal is not None:
        return terminal, engine_name
    if engine is not None and engine_name == STOCKFISH_ENGINE:
        analysis = engine.analyse(
            board,
            depth=depth,
            movetime_ms=movetime_ms,
            multipv=multi_pv,
        )
        result = _search_result_from_analysis(board, analysis, depth=depth, movetime_ms=movetime_ms)
        return result, analysis.engine
    result = searcher.search(board, depth=depth, movetime_ms=movetime_ms, multi_pv=multi_pv)
    return result, ORIGINAL_MODEL


def analyze_game(
    start_fen: str,
    moves_uci: list[str],
    depth: int = 2,
    movetime_ms: int | None = 120,
    searcher: Searcher | None = None,
    engine_preference: str = "stockfish",
    config_path: str | None = None,
    binary: str | None = None,
    strength: Any = None,
) -> GameAnalysis:
    """Analyze a full game reusing one engine process and evaluating each unique position once."""
    board = Board(start_fen)
    local_searcher = searcher or Searcher()
    resolved, engine_message, resolved_binary = select_engine(
        engine_preference,
        config_path=config_path,
        binary=binary,
    )
    engine_name = resolved
    shared_engine: Any | None = None
    if resolved == STOCKFISH_ENGINE:
        try:
            shared_engine = create_engine(
                resolved,
                config_path=config_path,
                binary=resolved_binary,
                strength=strength,
            )
            shared_engine.start()
        except Exception as exc:
            engine_message = str(exc) or engine_message
            engine_name = ORIGINAL_MODEL
            shared_engine = None

    reports: list[MoveReport] = []
    eval_graph: list[dict[str, object]] = [{"ply": 0, "eval": 0, "label": "Bắt đầu"}]
    history: list[str] = []
    opening_name: str | None = None
    from .openings import find_opening

    try:
        before_result: SearchResult | None = None
        if moves_uci:
            before_result, engine_name = _evaluate_position_with_handle(
                board,
                shared_engine,
                local_searcher,
                engine_name=engine_name,
                depth=depth,
                movetime_ms=movetime_ms,
                multi_pv=2,
            )

        for ply, uci in enumerate(moves_uci):
            try:
                move = board.parse_uci(uci)
            except ValueError:
                break
            mover = board.turn
            san = board.move_to_san(move)
            if before_result is None:
                before_result, engine_name = _evaluate_position_with_handle(
                    board,
                    shared_engine,
                    local_searcher,
                    engine_name=engine_name,
                    depth=depth,
                    movetime_ms=movetime_ms,
                    multi_pv=2,
                )
            before_white = before_result.score if mover == WHITE else -before_result.score
            multipv = before_result.multipv or [(move, before_result.score, before_result.pv)]
            best_move = multipv[0][0]
            best_score = multipv[0][1]
            second_score = multipv[1][1] if len(multipv) > 1 else -MATE_SCORE
            best_san = board.move_to_san(best_move) if best_move is not None else san
            features = _move_features(board, move)
            sacrifice = _is_sacrifice(board, move)
            move_uci = board.uci_for_move(move)
            best_uci = board.uci_for_move(best_move) if best_move is not None else move_uci
            legal_before = set(board.legal_moves())
            top_moves = []
            for candidate, candidate_score, candidate_pv in multipv[:3]:
                candidate_san = board.move_to_san(candidate)
                top_moves.append(
                    {
                        "uci": board.uci_for_move(candidate),
                        "san": candidate_san,
                        "score": candidate_score,
                        "score_text": format_score(candidate_score),
                        "pv": [board.uci_for_move(m) if m in legal_before else "" for m in candidate_pv[:5]],
                    }
                )
            pv_uci = [board.uci_for_move(m) for m in before_result.pv[:5] if m in legal_before]
            move_number = board.fullmove_number

            sequence = list(history)
            sequence.append(move_uci)
            book = is_book_move(sequence)

            # Advance board once and evaluate the resulting position once;
            # this result is reused as `before_result` for the next ply!
            board.make_move(move)
            after_result, engine_name = _evaluate_position_with_handle(
                board,
                shared_engine,
                local_searcher,
                engine_name=engine_name,
                depth=depth,
                movetime_ms=movetime_ms,
                multi_pv=2,
            )
            after_white = after_result.score if board.turn == WHITE else -after_result.score
            after_mover = _mover_perspective(after_white, mover)

            loss = max(0, best_score - after_mover)
            if best_score > MATE_THRESHOLD:
                loss = max(loss, 300)
            is_best = move == best_move or loss <= 5
            if book:
                loss = 0
                is_best = True
            classification = _classification(
                board,
                move,
                loss,
                best_score,
                second_score,
                after_mover,
                book,
                is_best,
                features,
                sacrifice,
            )
            mate_in = None
            if best_score > MATE_THRESHOLD:
                mate_in = (MATE_SCORE - best_score + 1) // 2
            explanation = _explanation(classification, features, best_san, best_score, loss, mate_in)
            report = MoveReport(
                ply=ply,
                move_number=move_number,
                color="white" if mover == WHITE else "black",
                uci=move_uci,
                san=san,
                classification=classification,
                classification_vi=CLASSIFICATION_VI[classification],
                loss_cp=loss,
                eval_before=before_white,
                eval_after=after_white,
                best_uci=best_uci,
                best_san=best_san,
                best_eval=best_score,
                accuracy=100.0 if book else centipawn_accuracy(loss),
                explanation=explanation,
                pv=pv_uci,
                top_moves=top_moves,
                engine=engine_name,
            )
            reports.append(report)
            history.append(move_uci)
            opening = find_opening(history)
            if opening is not None:
                opening_name = opening.name
            eval_graph.append(
                {
                    "ply": ply + 1,
                    "eval": max(-1000, min(1000, report.eval_after)),
                    "label": f"{report.move_number}{'.' if report.color == 'white' else '...'} {report.san}",
                }
            )
            before_result = after_result
    finally:
        if shared_engine is not None:
            try:
                shared_engine.close()
            except Exception:
                pass
    white_scores = [r.accuracy for r in reports if r.color == "white"]
    black_scores = [r.accuracy for r in reports if r.color == "black"]
    white_accuracy = round(sum(white_scores) / len(white_scores), 1) if white_scores else 0.0
    black_accuracy = round(sum(black_scores) / len(black_scores), 1) if black_scores else 0.0
    counts: dict[str, int] = {}
    for report in reports:
        counts[report.classification] = counts.get(report.classification, 0) + 1
    summary_parts = [f"Độ chính xác: Trắng {white_accuracy:.1f}%, Đen {black_accuracy:.1f}%."]
    if counts:
        summary_parts.append(
            "Phân loại: "
            + ", ".join(f"{CLASSIFICATION_VI[key]} {value}" for key, value in sorted(counts.items()))
            + "."
        )
    return GameAnalysis(
        moves=reports,
        white_accuracy=white_accuracy,
        black_accuracy=black_accuracy,
        eval_graph=eval_graph,
        opening_name=opening_name,
        summary=" ".join(summary_parts),
        engine=engine_name,
        engine_message=engine_message,
    )


def hint_explanation(board: Board, result: SearchResult) -> str:
    if not result.best_move:
        return "Không còn nước đi hợp lệ."
    move = result.best_move
    san = board.move_to_san(move)
    features = _move_features(board, move)
    pieces: list[str] = []
    if features.get("capture"):
        pieces.append("ăn quân")
    if features.get("check"):
        pieces.append("chiếu vua")
    if features.get("promotion"):
        pieces.append("phong cấp")
    if features.get("castle"):
        pieces.append("nhập thành")
    if features.get("threat"):
        pieces.append("tạo đe dọa")
    if features.get("defense"):
        pieces.append("bảo vệ quân")
    reason = ", ".join(pieces) if pieces else "cải thiện vị trí"
    score = format_score(result.score, result.mate_in)
    return f"Gợi ý: {san} ({reason}), đánh giá {score}."


def hint_from_engine(
    board: Board,
    *,
    preference: str = "stockfish",
    depth: int = 3,
    movetime_ms: int | None = 350,
    multi_pv: int = 3,
    config_path: str | None = None,
    binary: str | None = None,
    strength: Any = None,
) -> dict[str, object]:
    """Produce hint payload from Stockfish or built-in with engine attribution."""
    result, analysis = analyze_with_engine(
        board,
        preference=preference,
        depth=depth,
        movetime_ms=movetime_ms,
        multi_pv=multi_pv,
        config_path=config_path,
        binary=binary,
        strength=strength,
    )
    if result.best_move is None:
        return {
            "engine": analysis.engine,
            "best_uci": None,
            "san": None,
            "explanation": "Không còn nước đi hợp lệ.",
            "top_moves": [],
        }
    move = result.best_move
    san = board.move_to_san(move)
    features = _move_features(board, move)
    parts: list[str] = []
    if features.get("capture"):
        parts.append("ăn quân")
    if features.get("check"):
        parts.append("chiếu vua")
    if features.get("promotion"):
        parts.append("phong cấp")
    if features.get("castle"):
        parts.append("nhập thành")
    if features.get("threat"):
        parts.append("tạo đe dọa")
    if features.get("defense"):
        parts.append("bảo vệ quân")
    reason = ", ".join(parts) if parts else "cải thiện vị trí"
    resolved_label = engine_label(analysis.engine)
    top_moves: list[dict[str, object]] = []
    for index, (candidate, score, pv) in enumerate(result.multipv[:multi_pv]):
        top_moves.append(
            {
                "uci": board.uci_for_move(candidate),
                "san": board.move_to_san(candidate),
                "from": square_name(move_from(candidate)),
                "to": square_name(move_to(candidate)),
                "score": score,
                "score_text": format_score(score, Searcher._mate_distance(score)),
                "pv": [board.uci_for_move(m) for m in pv[:5] if m in board.legal_moves()],
            }
        )
    return {
        "engine": analysis.engine,
        "engine_label": resolved_label,
        "best_uci": board.uci_for_move(move),
        "from": square_name(move_from(move)),
        "to": square_name(move_to(move)),
        "san": san,
        "score_text": format_score(result.score, result.mate_in),
        "explanation": f"Gợi ý ({resolved_label}): {san} ({reason}), đánh giá {format_score(result.score, result.mate_in)}.",
        "top_moves": top_moves,
    }


__all__ = [
    "CLASSIFICATION_ORDER",
    "CLASSIFICATION_VI",
    "MoveReport",
    "GameAnalysis",
    "centipawn_accuracy",
    "analyze_position",
    "analyze_move",
    "analyze_game",
    "hint_explanation",
    "hint_from_engine",
    "analyze_with_engine",
]
