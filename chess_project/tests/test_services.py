"""Service-layer tests: accounts, games, puzzles, learning, analysis, community."""

from __future__ import annotations

import pytest

from chess_project.engine import Board
from chess_project.services.accounts import AccountError, AccountService
from chess_project.services.analysis_service import AnalysisService
from chess_project.services.community import AchievementService, CommunityService
from chess_project.services.database import Database
from chess_project.services.game_service import GameError, GameService
from chess_project.services.learning import LearningService
from chess_project.services.lan import LanClient, LanServer
from chess_project.services.puzzles import PuzzleError, PuzzleService, VisionService
from chess_project.services.rate_limit import RateLimiter
from chess_project.services.spectate import SpectateService


def make_services() -> tuple[Database, AccountService, GameService]:
    db = Database()
    accounts = AccountService(db)
    return db, accounts, GameService(db, accounts)


def test_accounts_hash_passwords_sessions_and_engine_ratings() -> None:
    db, accounts, _games = make_services()
    user = accounts.register("alice", "alice@example.com", "StrongPass123", "Alice")
    assert user["username"] == "alice"
    row = db.fetch_one("SELECT password_hash FROM users WHERE id = ?", (user["id"],))
    assert row is not None and row["password_hash"] != "StrongPass123"
    assert row["password_hash"].startswith("$argon2")
    assert accounts.authenticate("alice", "wrong") is None
    assert accounts.authenticate("alice", "StrongPass123") is not None
    token = accounts.create_session(user["id"])
    assert accounts.user_from_token(token)["id"] == user["id"]
    accounts.logout(token)
    assert accounts.user_from_token(token) is None
    with pytest.raises(AccountError):
        accounts.register("alice", "other@example.com", "StrongPass123")
    accounts.update_elo(user["id"], "rapid", 12, opponent_engine="stockfish")
    updated = accounts.get_user(user["id"])
    assert updated["engine_ratings"]["stockfish"] == 1212
    assert updated["engine_stats"]["stockfish"]["win"] == 1


def test_rate_limiter() -> None:
    db, _accounts, _games = make_services()
    limiter = RateLimiter(db)
    allowed = [limiter.check("login:1.2.3.4", 2, 60)[0] for _ in range(3)]
    assert allowed == [True, True, False]


def test_bot_game_flow_engine_switch_and_hint_rules() -> None:
    db, accounts, games = make_services()
    user = accounts.register("bob", "bob@example.com", "StrongPass123")
    session = games.create_game(mode="bot", bot_level=1, user_id=user["id"], engine="original")
    assert session.engine_used == "original"
    games.make_move(session.id, "e2e4")
    with pytest.raises(GameError):
        games.make_move(session.id, "e7e5")  # not the human's turn
    state = games.bot_move(session.id)
    assert len(state["history_uci"]) == 2
    hint = games.get_hint(session.id, depth=2)
    assert hint["engine"] == "original"
    assert hint["best_uci"] is not None
    with pytest.raises(GameError):
        games.set_engine(session.id, "stockfish")  # not practice/analysis mode
    games.takeback(session.id, 2)
    assert session.history_uci == []


def test_human_games_lock_hints_and_rated_games_lock_engine() -> None:
    db, accounts, games = make_services()
    user = accounts.register("carol", "carol@example.com", "StrongPass123")
    human = games.create_game(mode="friend", user_id=user["id"])
    with pytest.raises(GameError):
        games.get_hint(human.id)
    practice = games.create_game(mode="practice", bot_level=1, user_id=user["id"], engine="original")
    practice.rated = True
    with pytest.raises(GameError):
        games.set_engine(practice.id, "stockfish")


def test_engine_can_switch_midgame_in_practice_and_records_engine() -> None:
    from chess_project.engine.base import select_engine

    db, accounts, games = make_services()
    user = accounts.register("carolyn", "carolyn@example.com", "StrongPass123")
    practice = games.create_game(mode="practice", bot_level=1, user_id=user["id"], engine="original")
    state = games.set_engine(practice.id, "original")
    assert state["engine_used"] == "original"
    assert state["engine_switches"] == 0
    stockfish_ready, _message, _binary = select_engine("stockfish")
    if stockfish_ready == "stockfish":
        state = games.set_engine(practice.id, "stockfish")
        assert state["engine_used"] == "stockfish"
        assert state["engine_switches"] == 1
    else:
        with pytest.raises(GameError):
            games.set_engine(practice.id, "stockfish")


def test_draw_and_resign() -> None:
    db, accounts, games = make_services()
    user = accounts.register("dave", "dave@example.com", "StrongPass123")
    session = games.create_game(mode="friend", user_id=user["id"])
    games.offer_draw(session.id)
    assert session.pending_draw_offer is not None
    state = games.respond_draw(session.id, True)
    assert state["finished"] and state["result"] == "1/2-1/2"
    second = games.create_game(mode="friend", user_id=user["id"])
    state = games.resign(second.id, "white")
    assert state["result"] == "0-1" and state["result_reason"] == "resignation"


def test_puzzles_are_engine_verified_and_submittable() -> None:
    db = Database()
    service = PuzzleService(db)
    puzzles = service.list_puzzles()
    assert len(puzzles) >= 8
    for item in puzzles:
        assert item["verified"] is True
        board = Board(item["fen"])
        assert board.legal_moves()
    target = service.get_puzzle("pz-back-rank", include_solution=True)
    result = service.submit_attempt("pz-back-rank", target["solution_uci"])
    assert result["solved"] is True
    wrong = service.submit_attempt("pz-back-rank", "a1a2")
    assert wrong["solved"] is False
    with pytest.raises(PuzzleError):
        service.get_puzzle("missing")
    daily = service.daily_puzzle()
    assert daily["verified"] is True
    rush = service.rush_session(None, difficulty=1, seconds=60, count=3)
    assert len(rush["puzzles"]) == 3


def test_vision_exercises() -> None:
    vision = VisionService(seed=42)
    for generator in (vision.coordinate_question, vision.color_question, vision.knight_move_question):
        question = generator()
        assert question["answer"] in question["options"]
        assert vision.check_answer(question, question["answer"]) is True


def test_learning_progress_and_study_plan() -> None:
    db, accounts, _games = make_services()
    user = accounts.register("erin", "erin@example.com", "StrongPass123")
    learning = LearningService(db)
    assert len(learning.list_lessons()) >= 10
    lesson = learning.get_lesson("basics-board")
    assert lesson["quiz"]["answer"] in lesson["quiz"]["options"]
    learning.complete_lesson(user["id"], "basics-board", 100)
    progress = learning.progress(user["id"])
    assert progress["completed"] == 1
    plan = learning.study_plan(user["id"])
    assert plan["tasks"]
    assert learning.endgame_drills()


def test_analysis_import_search_explorer_and_trends() -> None:
    db, accounts, games = make_services()
    user = accounts.register("frank", "frank@example.com", "StrongPass123")
    service = AnalysisService(db)
    pgn = '[Event "Cup"]\n[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 1-0\n'
    imported = service.import_pgn(pgn)
    assert imported[0]["moves_uci"] == ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]
    found = service.search_database("Cup")
    assert len(found) == 1
    explorer = service.opening_explorer(["e2e4", "e7e5"])
    assert explorer["continuations"][0]["uci"] == "g1f3"
    analysis = service.review_game(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        ["e2e4", "e7e5", "g1f3"],
        engine_preference="original",
        depth=2,
        movetime_ms=60,
    )
    assert analysis["engine"] == "original"
    assert len(analysis["moves"]) == 3
    service.save_review_moves(user["id"], 1, analysis["moves"])
    trends = service.trends(user["id"])
    assert "by_engine" in trends


def test_community_clubs_classes_and_achievements() -> None:
    db, accounts, games = make_services()
    alice = accounts.register("gina", "gina@example.com", "StrongPass123")
    bob = accounts.register("hugo", "hugo@example.com", "StrongPass123")
    community = CommunityService(db)
    community.send_friend_request(alice["id"], bob["id"])
    community.respond_friend_request(bob["id"], alice["id"], True)
    assert community.friends(alice["id"])[0]["username"] == "hugo"
    club = community.create_club(alice["id"], "Neon Club", "Câu lạc bộ thử nghiệm")
    community.join_club(club["id"], bob["id"])
    assert community.get_club(club["id"])["members"] == 2
    classroom = community.create_class(alice["id"], "Lớp Khai cuộc", "Học khai cuộc")
    joined = community.join_class(bob["id"], classroom["join_code"])
    assert len(joined["members"]) == 2
    session = games.create_game(mode="friend", user_id=alice["id"])
    games.resign(session.id, "black")
    unlocked = AchievementService(db).for_user(alice["id"])
    assert any(item["code"] == "first_win" and item["unlocked"] for item in unlocked)


def test_spectate_live_and_vote_chess() -> None:
    db, accounts, _games = make_services()
    user = accounts.register("ivan", "ivan@example.com", "StrongPass123")
    spectate = SpectateService(db)
    live = spectate.start_live_bot_game(1, 2, moves_per_tick=2)
    assert len(live["moves_san"]) == 2
    advanced = spectate.advance_live_game(live["id"], 2)
    assert len(advanced["moves_san"]) == 4
    vote = spectate.create_vote_game("Cộng đồng chọn nước", user["id"])
    spectate.cast_vote(vote["id"], user["id"], "e2e4")
    resolved = spectate.resolve_vote(vote["id"])
    assert resolved["moves_uci"] == ["e2e4"]
    assert spectate.list_tournaments()


def test_lan_server_validates_moves_and_broadcasts_state() -> None:
    server = LanServer("127.0.0.1", 0)
    try:
        port = server.start()
    except OSError as exc:
        pytest.skip(f"Không thể mở socket LAN trong môi trường kiểm thử: {exc}")
    white = LanClient()
    black = LanClient()
    try:
        welcome_white = white.connect("127.0.0.1", port)
        welcome_black = black.connect("127.0.0.1", port)
        assert welcome_white["color"] == "white"
        assert welcome_black["color"] == "black"
        # Black cannot move on White's turn.
        black.move("e7e5")
        error = black.receive(timeout=2.0)
        assert error is not None and error["type"] == "error"
        # White plays a legal move and both clients receive the new state.
        white.move("e2e4")
        white_state = white.receive(timeout=2.0)
        black_state = black.receive(timeout=2.0)
        assert white_state is not None and white_state["type"] == "state"
        assert black_state is not None and black_state["type"] == "state"
        assert black_state["moves"] == ["e2e4"]
        assert black_state["fen"].split()[1] == "b"
        # Illegal move is rejected without changing the board.
        black.move("e7e4")
        rejected = black.receive(timeout=2.0)
        assert rejected is not None and rejected["type"] == "error"
        assert server.history_uci == ["e2e4"]
    finally:
        white.close()
        black.close()
        server.stop()
