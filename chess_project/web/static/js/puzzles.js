// Puzzles page: daily puzzle, filters by theme/difficulty, timed Rush mode,
// engine verification panel and coordinate/board-vision exercises.

import { api, post } from './api.js';
import {
  esc,
  formatClock,
  qs,
  qsa,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { BoardView } from './board.js';
import {
  activeEngineFor,
  engineLabel,
  engineOptionsHtml,
  setCleanup,
  store,
} from './state.js';

export async function renderPuzzles(view) {
  setPageMeta('Câu đố', 'Luyện chiến thuật, Rush tính giờ và bài tập quan sát bàn cờ');
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Câu đố &amp; quan sát</h2>
        <p>Mọi câu đố đều được engine kiểm chứng trước khi xuất hiện. Hãy tìm nước đi mạnh nhất cho bên đang đi.</p>
      </div>
      <div class="row wrap">
        <select class="select" id="puzzle-engine" style="width:auto;min-width:165px">${engineOptionsHtml(activeEngineFor('puzzle'))}</select>
        <button class="btn" id="btn-rush" type="button">⚡ Rush 2 phút</button>
      </div>
    </div>
    <div class="puzzle-layout">
      <section class="puzzle-board-wrap">
        <div id="puzzle-board-host"></div>
        <div class="row wrap" style="margin-top:10px">
          <button class="btn btn-primary" id="btn-puzzle-daily" type="button">★ Câu đố hôm nay</button>
          <button class="btn" id="btn-puzzle-reveal" type="button">Xem lời giải</button>
          <button class="btn" id="btn-puzzle-next" type="button">Câu tiếp →</button>
          <span class="badge accent" id="puzzle-status">Sẵn sàng</span>
        </div>
        <div class="coach-box" id="puzzle-coach" hidden></div>
        <div class="card-flat" id="rush-panel" hidden style="margin-top:12px">
          <div class="row between">
            <strong>Rush tính giờ</strong>
            <span class="badge warn" id="rush-timer">2:00</span>
          </div>
          <div class="row wrap" style="margin-top:8px">
            <span class="badge accent" id="rush-solved">Đúng: 0</span>
            <span class="badge" id="rush-progress">Câu 0/0</span>
          </div>
        </div>
      </section>

      <aside class="puzzle-side">
        <div class="panel">
          <div class="panel-head">
            <h3>Bộ lọc câu đố</h3>
            <span class="badge" id="puzzle-count">0 câu</span>
          </div>
          <div class="panel-body stack">
            <div class="grid two">
              <div class="field">
                <label for="puzzle-difficulty">Độ khó</label>
                <select class="select" id="puzzle-difficulty">
                  <option value="">Tất cả</option>
                  <option value="1">Mức 1 · Cơ bản</option>
                  <option value="2">Mức 2 · Trung bình</option>
                  <option value="3">Mức 3 · Khó</option>
                </select>
              </div>
              <div class="field">
                <label for="puzzle-theme">Chủ đề</label>
                <select class="select" id="puzzle-theme"><option value="">Tất cả</option></select>
              </div>
            </div>
            <div class="puzzle-list" id="puzzle-list"></div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h3>Kiểm chứng bằng engine</h3>
            <span class="badge" id="verify-engine">—</span>
          </div>
          <div class="panel-body stack">
            <div class="field">
              <label for="verify-fen">FEN cần kiểm chứng</label>
              <textarea class="textarea" id="verify-fen" style="min-height:74px" placeholder="Dán FEN của thế cờ…"></textarea>
            </div>
            <button class="btn btn-blue" id="btn-verify-puzzle" type="button">Kiểm chứng bằng engine</button>
            <div class="coach-box" id="verify-result" hidden></div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h3>Bài tập quan sát</h3>
            <span class="badge blue" id="vision-kind">Tọa độ</span>
          </div>
          <div class="panel-body stack">
            <div class="pill-tabs" id="vision-tabs">
              <button type="button" class="active" data-vision="coordinate">Tọa độ</button>
              <button type="button" data-vision="color">Màu ô</button>
              <button type="button" data-vision="knight">Nước Mã</button>
            </div>
            <p id="vision-prompt" class="muted">Đang tải câu hỏi…</p>
            <div class="stack" id="vision-options"></div>
            <div class="coach-box" id="vision-feedback" hidden></div>
            <button class="btn btn-sm" id="btn-vision-next" type="button">Câu khác</button>
          </div>
        </div>
      </aside>
    </div>
  `;

  const state = {
    puzzles: [],
    current: null,
    board: null,
    startedAt: Date.now(),
    solved: false,
    rush: null,
    rushTimer: null,
    rushIndex: 0,
    rushSolved: 0,
    rushEndsAt: 0,
    visionKind: 'coordinate',
    visionQuestion: null,
  };

  const host = qs('#puzzle-board-host', view);
  const coach = qs('#puzzle-coach', view);
  const status = qs('#puzzle-status', view);

  state.board = new BoardView(host, {
    orientation: 'white',
    pieceSet: store.settings.pieceSet,
    coords: store.settings.showCoordinates,
    onMove: (move) => submitMove(move.uci),
  });

  function renderList() {
    const list = qs('#puzzle-list', view);
    qs('#puzzle-count', view).textContent = `${state.puzzles.length} câu`;
    if (!state.puzzles.length) {
      list.innerHTML = '<div class="empty-state">Không có câu đố phù hợp bộ lọc.</div>';
      return;
    }
    list.innerHTML = state.puzzles.map((puzzle) => `
      <button class="puzzle-row ${state.current?.id === puzzle.id ? 'active' : ''}" type="button" data-puzzle="${esc(puzzle.id)}">
        <div>
          <strong>${esc(puzzle.title)}</strong>
          <small>${esc(puzzle.theme)} · Elo ${puzzle.rating}</small>
        </div>
        <span class="difficulty-dots" aria-label="Độ khó ${puzzle.difficulty}">
          ${[1, 2, 3].map((level) => `<i class="${level <= puzzle.difficulty ? 'on' : ''}"></i>`).join('')}
        </span>
      </button>
    `).join('');
    qsa('[data-puzzle]', list).forEach((button) => {
      button.addEventListener('click', () => loadPuzzle(button.dataset.puzzle));
    });
  }

  async function loadPuzzle(puzzleId) {
    try {
      const puzzle = await api(`/api/puzzles/${encodeURIComponent(puzzleId)}`);
      await showPuzzle(puzzle);
    } catch (error) {
      showError(error);
    }
  }

  async function showPuzzle(puzzle, { rush = false } = {}) {
    state.current = puzzle;
    state.startedAt = Date.now();
    state.solved = false;
    coach.hidden = true;
    status.textContent = rush ? `Rush · câu ${state.rushIndex + 1}` : `Mức ${puzzle.difficulty} · ${puzzle.theme}`;
    status.className = 'badge accent';
    state.board.clearClassifications();
    state.board.clearHint();
    state.board.setOrientation(puzzle.side_to_move === 'black' ? 'black' : 'white');
    try {
      const legal = await api(`/api/board/moves?fen=${encodeURIComponent(puzzle.fen)}`);
      state.board.setPosition(puzzle.fen, {
        legalMoves: legal.legal_moves || [],
        animate: false,
      });
    } catch (error) {
      showError(error);
    }
    renderList();
  }

  async function submitMove(uci) {
    const puzzle = state.current;
    if (!puzzle) return;
    if (state.solved) {
      toast('Câu này đã giải xong. Hãy chọn câu tiếp theo.', 'info');
      return;
    }
    try {
      const result = await post(`/api/puzzles/${encodeURIComponent(puzzle.id)}/attempt`, {
        uci,
        elapsed_ms: Date.now() - state.startedAt,
      });
      if (result.solved) {
        state.solved = true;
        state.rushSolved += 1;
        status.textContent = 'Chính xác!';
        status.className = 'badge accent';
        coach.hidden = false;
        coach.innerHTML = `<strong>Chính xác!</strong><div>${esc(result.message)} Nước đúng: <b>${esc(result.correct_san)}</b>.</div>`;
        state.board.setPosition(result.fen_after, { legalMoves: [], lastMove: { from: uci.slice(0, 2), to: uci.slice(2, 4), san: result.correct_san }, animate: true });
        if (state.rush) {
          updateRushPanel();
          window.setTimeout(() => {
            if (state.rush && state.rushIndex < state.rush.puzzles.length - 1) {
              state.rushIndex += 1;
              showPuzzle(state.rush.puzzles[state.rushIndex], { rush: true });
            } else if (state.rush) {
              endRush();
            }
          }, 800);
        }
      } else {
        status.textContent = 'Chưa đúng';
        status.className = 'badge danger';
        coach.hidden = false;
        coach.innerHTML = `<strong>Chưa đúng</strong><div>${esc(result.message)}</div>`;
        const legal = await api(`/api/board/moves?fen=${encodeURIComponent(puzzle.fen)}`);
        state.board.setPosition(puzzle.fen, { legalMoves: legal.legal_moves || [], animate: false });
      }
    } catch (error) {
      showError(error);
    }
  }

  async function revealPuzzle() {
    const puzzle = state.current;
    if (!puzzle) return;
    try {
      const result = await post(`/api/puzzles/${encodeURIComponent(puzzle.id)}/reveal`, {});
      state.solved = true;
      status.textContent = 'Đã xem lời giải';
      status.className = 'badge warn';
      coach.hidden = false;
      coach.innerHTML = `<strong>Lời giải</strong><div>Nước đúng là <b>${esc(result.solution_san)}</b> (${esc(result.solution_uci)}).</div>`;
      state.board.setPosition(result.fen_after, {
        legalMoves: [],
        lastMove: { from: result.solution_uci.slice(0, 2), to: result.solution_uci.slice(2, 4), san: result.solution_san },
        animate: true,
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadList() {
    const difficulty = qs('#puzzle-difficulty', view).value;
    const theme = qs('#puzzle-theme', view).value;
    const params = new URLSearchParams();
    if (difficulty) params.set('difficulty', difficulty);
    if (theme) params.set('theme', theme);
    try {
      const data = await api(`/api/puzzles?${params.toString()}`);
      state.puzzles = data.puzzles || [];
      const themeSelect = qs('#puzzle-theme', view);
      const currentTheme = themeSelect.value;
      themeSelect.innerHTML = '<option value="">Tất cả</option>'
        + (data.themes || []).map((item) => `<option value="${esc(item)}" ${item === currentTheme ? 'selected' : ''}>${esc(item)}</option>`).join('');
      renderList();
      if (!state.current && state.puzzles.length) {
        await loadPuzzle(state.puzzles[0].id);
      }
    } catch (error) {
      showError(error);
    }
  }

  async function loadDaily() {
    try {
      const puzzle = await api('/api/puzzles/daily');
      await showPuzzle(puzzle);
    } catch (error) {
      showError(error);
    }
  }

  async function nextPuzzle() {
    if (!state.puzzles.length) return;
    const index = state.puzzles.findIndex((item) => item.id === state.current?.id);
    const next = state.puzzles[(index + 1) % state.puzzles.length];
    await loadPuzzle(next.id);
  }

  // ---------------- Rush mode ----------------
  function updateRushPanel() {
    const panel = qs('#rush-panel', view);
    if (!state.rush) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    qs('#rush-solved', view).textContent = `Đúng: ${state.rushSolved}`;
    qs('#rush-progress', view).textContent = `Câu ${Math.min(state.rushIndex + 1, state.rush.puzzles.length)}/${state.rush.puzzles.length}`;
  }

  async function startRush() {
    try {
      const data = await api('/api/puzzles/rush?seconds=120&count=8');
      state.rush = data;
      state.rushIndex = 0;
      state.rushSolved = 0;
      state.rushEndsAt = Date.now() + Number(data.seconds || 120) * 1000;
      updateRushPanel();
      if (state.rushTimer) window.clearInterval(state.rushTimer);
      state.rushTimer = window.setInterval(() => {
        const remaining = state.rushEndsAt - Date.now();
        qs('#rush-timer', view).textContent = formatClock(Math.max(0, remaining));
        if (remaining <= 0) endRush();
      }, 200);
      if (data.puzzles?.length) await showPuzzle(data.puzzles[0], { rush: true });
      toast('Rush bắt đầu! Giải nhanh trong 2 phút.', 'info');
    } catch (error) {
      showError(error);
    }
  }

  function endRush() {
    if (state.rushTimer) window.clearInterval(state.rushTimer);
    state.rushTimer = null;
    const solved = state.rushSolved;
    state.rush = null;
    qs('#rush-panel', view).hidden = true;
    toast(`Rush kết thúc: bạn giải đúng ${solved} câu.`, 'success', 5000);
  }

  // ---------------- Verification ----------------
  async function verifyFen() {
    const fen = qs('#verify-fen', view).value.trim();
    if (!fen) {
      toast('Hãy dán FEN cần kiểm chứng.', 'info');
      return;
    }
    const engine = qs('#puzzle-engine', view).value || activeEngineFor('puzzle');
    const box = qs('#verify-result', view);
    box.hidden = false;
    box.innerHTML = '<strong>Đang kiểm chứng</strong><div>Engine đang tính toán…</div>';
    try {
      const result = await post('/api/puzzles/verify', { fen, engine, depth: 4, movetime_ms: 400 });
      qs('#verify-engine', view).textContent = result.engine_label || engineLabel(result.engine);
      box.innerHTML = `
        <strong>${result.verified ? 'Đã kiểm chứng' : 'Chưa đủ rõ ràng'}</strong>
        <div>${esc(result.message || '')}</div>
        <div class="small muted" style="margin-top:5px">Engine: ${esc(result.engine_label || engineLabel(result.engine))} · Điểm: ${esc(result.score_text || '—')}${result.fallback_message ? ' · ' + esc(result.fallback_message) : ''}</div>
      `;
    } catch (error) {
      box.innerHTML = `<strong>Lỗi</strong><div>${esc(error.message)}</div>`;
      showError(error);
    }
  }

  // ---------------- Vision ----------------
  async function loadVision(kind = state.visionKind) {
    state.visionKind = kind;
    qs('#vision-kind', view).textContent = { coordinate: 'Tọa độ', color: 'Màu ô', knight: 'Nước Mã' }[kind] || kind;
    qsa('[data-vision]', view).forEach((button) => button.classList.toggle('active', button.dataset.vision === kind));
    qs('#vision-feedback', view).hidden = true;
    try {
      const question = await api(`/api/vision/${kind}`);
      state.visionQuestion = question;
      qs('#vision-prompt', view).textContent = question.prompt;
      const options = qs('#vision-options', view);
      options.innerHTML = (question.options || []).map((option) => `
        <button class="quiz-option" type="button" data-vision-answer="${esc(option)}">${esc(option)}</button>
      `).join('');
      qsa('[data-vision-answer]', options).forEach((button) => {
        button.addEventListener('click', () => checkVision(button.dataset.visionAnswer, button));
      });
    } catch (error) {
      showError(error);
    }
  }

  async function checkVision(answer, button) {
    if (!state.visionQuestion) return;
    try {
      const result = await post('/api/vision/check', { question: state.visionQuestion, answer });
      qsa('[data-vision-answer]', view).forEach((item) => {
        if (item.dataset.visionAnswer === result.answer) item.classList.add('correct');
        else if (item === button && !result.correct) item.classList.add('wrong');
      });
      const feedback = qs('#vision-feedback', view);
      feedback.hidden = false;
      feedback.innerHTML = `<strong>${result.correct ? 'Chính xác!' : 'Chưa đúng'}</strong><div>${esc(result.explanation || '')}</div>`;
    } catch (error) {
      showError(error);
    }
  }

  // ---------------- Events ----------------
  qs('#puzzle-difficulty', view).addEventListener('change', loadList);
  qs('#puzzle-theme', view).addEventListener('change', loadList);
  qs('#btn-puzzle-daily', view).addEventListener('click', loadDaily);
  qs('#btn-puzzle-reveal', view).addEventListener('click', revealPuzzle);
  qs('#btn-puzzle-next', view).addEventListener('click', nextPuzzle);
  qs('#btn-rush', view).addEventListener('click', startRush);
  qs('#btn-verify-puzzle', view).addEventListener('click', verifyFen);
  qs('#btn-vision-next', view).addEventListener('click', () => loadVision(state.visionKind));
  qsa('[data-vision]', view).forEach((button) => {
    button.addEventListener('click', () => loadVision(button.dataset.vision));
  });

  await loadList();
  loadVision('coordinate');
  setCleanup(() => {
    if (state.rushTimer) window.clearInterval(state.rushTimer);
    state.board?.destroy();
  });
}
