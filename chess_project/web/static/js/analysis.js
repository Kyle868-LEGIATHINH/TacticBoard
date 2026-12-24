// Analysis page: free board, streaming MultiPV, position editor, variations,
// PGN/FEN import-export, game database, opening explorer and trend charts.

import { api, post, wsUrl } from './api.js';
import {
  badgeForClassification,
  closeModal,
  esc,
  openModal,
  qs,
  qsa,
  scoreText,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { BoardView, parseFen } from './board.js';
import {
  activeEngineFor,
  engineLabel,
  engineOptionsHtml,
  setCleanup,
  store,
  stockfishMessage,
} from './state.js';

const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

function applyUci(board, uci) {
  if (!uci || uci.length < 4) return false;
  const from = (Number(uci[1]) - 1) * 8 + 'abcdefgh'.indexOf(uci[0]);
  const to = (Number(uci[3]) - 1) * 8 + 'abcdefgh'.indexOf(uci[2]);
  const piece = board[from];
  if (!piece) return false;
  const white = piece === piece.toUpperCase();
  const promo = uci[4];
  board[to] = promo ? (white ? promo.toUpperCase() : promo.toLowerCase()) : piece;
  board[from] = null;
  if (piece.toUpperCase() === 'K' && Math.abs((to % 8) - (from % 8)) === 2) {
    const rank = Math.floor(from / 8);
    if (to % 8 === 6) {
      board[rank * 8 + 5] = board[rank * 8 + 7];
      board[rank * 8 + 7] = null;
    } else if (to % 8 === 2) {
      board[rank * 8 + 3] = board[rank * 8 + 0];
      board[rank * 8 + 0] = null;
    }
  }
  return true;
}

export async function renderAnalysis(view) {
  setPageMeta('Phân tích', 'Bàn phân tích tự do, MultiPV, chỉnh thế cờ và nhập/xuất PGN');
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Phân tích</h2>
        <p>Di chuyển quân để tạo biến, xem top 3 nước đi trực tiếp từ engine và chỉnh thế cờ bằng FEN.</p>
      </div>
      <div class="row wrap">
        <span class="badge accent" id="analysis-engine-badge">Engine: —</span>
        <button class="btn btn-ghost" id="btn-open-editor" type="button">Chỉnh thế cờ</button>
      </div>
    </div>
    <div class="analysis-layout">
      <section class="analysis-board-col">
        <div class="row wrap" style="justify-content:space-between">
          <div class="board-toolbar">
            <button class="btn btn-sm" id="btn-flip" type="button">⇅ Lật bàn <kbd>X</kbd></button>
            <button class="btn btn-sm" id="btn-reset" type="button">Về thế ban đầu</button>
            <button class="btn btn-sm" id="btn-back" type="button">← Lùi biến</button>
          </div>
          <select class="select" id="analysis-engine-select" style="width:auto;min-width:170px">${engineOptionsHtml()}</select>
        </div>
        <div id="analysis-board-host"></div>
        <div class="row wrap" style="margin-top:10px">
          <button class="btn btn-primary" id="btn-analyse" type="button">▶ Phân tích</button>
          <button class="btn" id="btn-stop" type="button" disabled>■ Dừng</button>
          <button class="btn" id="btn-hint" type="button">💡 Gợi ý</button>
        </div>
        <div class="coach-box" id="analysis-coach" hidden></div>
      </section>

      <aside class="panel">
        <div class="panel-head">
          <h3>Kết quả engine</h3>
          <span class="badge" id="analysis-depth">Độ sâu —</span>
        </div>
        <div class="panel-section">
          <div class="panel-body">
            <div class="eval-lines" id="analysis-lines">
              <div class="empty-state">Nhấn “Phân tích” để xem top 3 nước đi.</div>
            </div>
          </div>
        </div>
        <div class="panel-section">
          <div class="panel-body">
            <span class="card-title">Biến đã đi</span>
            <div class="move-list" id="variation-list" style="margin-top:8px;max-height:130px"></div>
          </div>
        </div>
        <div class="panel-section">
          <div class="panel-body">
            <span class="card-title">PGN / FEN</span>
            <div class="stack" style="margin-top:8px">
              <textarea class="textarea pgn-output" id="analysis-fen" placeholder="FEN hiện tại"></textarea>
              <div class="row wrap">
                <button class="btn btn-sm" id="btn-apply-fen" type="button">Áp dụng FEN</button>
                <button class="btn btn-sm" id="btn-copy-fen" type="button">Sao chép FEN</button>
              </div>
              <textarea class="textarea pgn-output" id="analysis-pgn" placeholder="Dán PGN để tải ván…"></textarea>
              <div class="row wrap">
                <button class="btn btn-sm" id="btn-import-pgn" type="button">Tải PGN</button>
                <button class="btn btn-sm" id="btn-export-pgn" type="button">Xuất PGN</button>
              </div>
            </div>
          </div>
        </div>
        <div class="panel-section">
          <div class="panel-body">
            <div class="row between">
              <span class="card-title">Khai cuộc</span>
              <span class="badge" id="explorer-count">0 ván</span>
            </div>
            <div class="eval-lines" id="explorer-lines" style="margin-top:8px">
              <div class="small faint">Chưa có dữ liệu PGN được nhập.</div>
            </div>
          </div>
        </div>
      </aside>
    </div>
  `;

  const state = {
    fen: START_FEN,
    history: [],
    board: null,
    socket: null,
    analysing: false,
    topLines: [],
    hint: null,
    engine: activeEngineFor('analysis'),
  };

  const host = qs('#analysis-board-host', view);
  const coach = qs('#analysis-coach', view);

  function updateFenField() {
    qs('#analysis-fen', view).value = state.fen;
  }

  function renderVariation() {
    const list = qs('#variation-list', view);
    if (!state.history.length) {
      list.innerHTML = '<div class="small faint" style="padding:6px">Chưa có nước nào trong biến.</div>';
      return;
    }
    list.innerHTML = state.history.map((item, index) => `
      <div class="move-row" style="grid-template-columns:28px 1fr">
        <span class="move-num">${index + 1}.</span>
        <button class="move-cell" type="button" data-history-index="${index}">
          <span class="move-san">${esc(item.san || item.uci)}</span>
        </button>
      </div>
    `).join('');
    qsa('[data-history-index]', list).forEach((button) => {
      button.addEventListener('click', () => {
        const index = Number(button.dataset.historyIndex);
        rebuildTo(index + 1);
      });
    });
  }

  function rebuildTo(plies) {
    const board = parseFen(START_FEN).board;
    for (let index = 0; index < plies && index < state.history.length; index += 1) {
      applyUci(board, state.history[index].uci);
    }
    state.history = state.history.slice(0, plies);
    state.fen = boardToFen(board, START_FEN, plies);
    updateBoard();
    renderVariation();
    refreshLegalMoves();
  }

  function boardToFen(board, startFen, plies) {
    const rows = [];
    for (let rank = 7; rank >= 0; rank -= 1) {
      let row = '';
      let empty = 0;
      for (let file = 0; file < 8; file += 1) {
        const piece = board[rank * 8 + file];
        if (!piece) empty += 1;
        else {
          if (empty) { row += String(empty); empty = 0; }
          row += piece;
        }
      }
      if (empty) row += String(empty);
      rows.push(row);
    }
    const parsed = parseFen(startFen);
    const whiteTurn = (parsed.turn === 'white') === (plies % 2 === 0);
    return `${rows.join('/')} ${whiteTurn ? 'w' : 'b'} - - 0 ${Math.floor(plies / 2) + 1}`;
  }

  function updateBoard(options = {}) {
    if (!state.board) return;
    state.board.setPosition(state.fen, {
      legalMoves: state.legalMoves || [],
      lastMove: state.history.length ? {
        from: state.history[state.history.length - 1].uci.slice(0, 2),
        to: state.history[state.history.length - 1].uci.slice(2, 4),
      } : null,
      animate: options.animate !== false,
    });
    updateFenField();
  }

  async function refreshLegalMoves() {
    try {
      const data = await api(`/api/board/moves?fen=${encodeURIComponent(state.fen)}`);
      state.legalMoves = data.legal_moves || [];
      state.board?.setLegalMoves(state.legalMoves);
    } catch {
      state.legalMoves = [];
      state.board?.setLegalMoves([]);
    }
  }

  async function refreshExplorer() {
    try {
      const moves = state.history.map((item) => item.uci).join(',');
      const data = await api(`/api/analysis/explorer?moves=${encodeURIComponent(moves)}`);
      qs('#explorer-count', view).textContent = `${data.total_games || 0} ván`;
      const box = qs('#explorer-lines', view);
      if (data.opening) {
        box.innerHTML = `<div class="small accent">${esc(data.opening.name)} (${esc(data.opening.eco || '')})</div>`
          + (data.continuations || []).map((item) => `
            <div class="eval-line">
              <span class="score">${Number(item.percent || 0).toFixed(0)}%</span>
              <span class="pv">${esc(item.san)} · ${item.games} ván</span>
            </div>
          `).join('');
      } else {
        box.innerHTML = '<div class="small faint">Chưa có dữ liệu PGN được nhập cho thế cờ này.</div>';
      }
    } catch {
      qs('#explorer-lines', view).innerHTML = '<div class="small faint">Không thể tải dữ liệu khai cuộc.</div>';
    }
  }

  function renderLines(lines, engineLabelText = '') {
    const box = qs('#analysis-lines', view);
    if (!lines?.length) {
      box.innerHTML = '<div class="empty-state">Chưa có kết quả phân tích.</div>';
      return;
    }
    state.topLines = lines;
    box.innerHTML = lines.map((line, index) => {
      const score = line.score_text || scoreText(line.score_cp, line.mate_in);
      const pvSan = line.pv_san || (line.pv || []).slice(0, 8).join(' ');
      return `
        <div class="eval-line">
          <span class="score">${esc(score)}</span>
          <span class="pv">${index + 1}. ${esc(line.san || line.uci || '')} ${esc(pvSan)}</span>
          <button type="button" data-play-line="${index}" title="Đi nước đầu của biến">▶</button>
        </div>
      `;
    }).join('');
    qsa('[data-play-line]', box).forEach((button) => {
      button.addEventListener('click', () => {
        const line = lines[Number(button.dataset.playLine)];
        if (line?.uci) playMove({ uci: line.uci });
      });
    });
    if (engineLabelText) {
      qs('#analysis-engine-badge', view).textContent = `Engine: ${engineLabelText}`;
    }
  }

  function playMove(move) {
    const board = parseFen(state.fen).board;
    if (!applyUci(board, move.uci)) return;
    const san = state.legalMoves.find((item) => item.uci === move.uci)?.san || move.uci;
    state.history.push({ uci: move.uci, san });
    state.fen = boardToFen(board, START_FEN, state.history.length);
    state.hint = null;
    state.board?.clearHint();
    updateBoard();
    refreshLegalMoves();
    refreshExplorer();
    if (state.analysing) requestAnalysis();
  }

  function openEditor() {
    openModal({
      title: 'Chỉnh thế cờ',
      width: 520,
      body: `
        <div class="field">
          <label for="editor-fen">FEN</label>
          <textarea class="textarea" id="editor-fen">${esc(state.fen)}</textarea>
        </div>
        <div class="grid two">
          <div class="field">
            <label for="editor-turn">Lượt đi</label>
            <select class="select" id="editor-turn"><option value="w">Trắng</option><option value="b">Đen</option></select>
          </div>
          <div class="field">
            <label for="editor-castling">Nhập thành</label>
            <input class="input" id="editor-castling" value="-" maxlength="4">
          </div>
        </div>
      `,
      footer: `
        <button class="btn" type="button" data-modal-close>Hủy</button>
        <button class="btn" type="button" id="editor-clear">Xóa bàn</button>
        <button class="btn btn-primary" type="button" id="editor-apply">Áp dụng</button>
      `,
    });
    const root = document.getElementById('modal-root');
    root.querySelector('#editor-clear')?.addEventListener('click', () => {
      root.querySelector('#editor-fen').value = '8/8/8/8/8/8/8/8 w - - 0 1';
    });
    root.querySelector('#editor-apply')?.addEventListener('click', async () => {
      const fen = root.querySelector('#editor-fen').value.trim();
      const turn = root.querySelector('#editor-turn').value;
      const castling = root.querySelector('#editor-castling').value.trim() || '-';
      const parts = fen.split(/\s+/);
      parts[1] = turn;
      parts[2] = castling;
      if (parts.length < 6) parts.push('-', '0', '1');
      try {
        const data = await api(`/api/board/moves?fen=${encodeURIComponent(parts.slice(0, 6).join(' '))}`);
        state.fen = data.fen;
        state.history = [];
        state.legalMoves = data.legal_moves || [];
        closeModal();
        updateBoard({ animate: false });
        renderVariation();
        refreshExplorer();
        toast('Đã cập nhật thế cờ.', 'success');
      } catch (error) {
        showError(error);
      }
    });
  }

  function stopAnalysis() {
    if (state.socket) {
      try { state.socket.send(JSON.stringify({ action: 'stop' })); } catch { /* noop */ }
    }
    state.analysing = false;
    qs('#btn-analyse', view).disabled = false;
    qs('#btn-stop', view).disabled = true;
  }

  function requestAnalysis() {
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    state.analysing = true;
    qs('#btn-analyse', view).disabled = true;
    qs('#btn-stop', view).disabled = false;
    qs('#analysis-lines', view).innerHTML = '<div class="empty-state"><span class="spinner"></span> Đang tính toán…</div>';
    const engine = qs('#analysis-engine-select', view).value || state.engine;
    state.engine = engine;
    const socket = new WebSocket(wsUrl('/ws/analysis'));
    state.socket = socket;
    socket.onopen = () => {
      socket.send(JSON.stringify({
        action: 'analyse',
        fen: state.fen,
        engine,
        depth: 12,
        movetime_ms: 900,
        multipv: 3,
      }));
    };
    socket.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      if (message.type === 'progress') {
        qs('#analysis-depth', view).textContent = `Độ sâu ${message.depth || '—'}`;
        if (message.lines?.length) {
          renderLines(message.lines, message.engine_label || engineLabel(message.engine || engine));
        }
        if (message.score_text) {
          qs('#analysis-engine-badge', view).textContent = `Engine: ${message.engine_label || engineLabel(engine)} · ${message.score_text}`;
        }
      } else if (message.type === 'result') {
        const analysis = message.analysis || {};
        qs('#analysis-depth', view).textContent = `Độ sâu ${analysis.depth || '—'}`;
        renderLines(analysis.lines || [], analysis.engine_label || engineLabel(analysis.engine || engine));
        qs('#analysis-engine-badge', view).textContent = `Engine: ${analysis.engine_label || engineLabel(analysis.engine || engine)} · ${analysis.score_text || ''}`;
        if (analysis.fallback_message) toast(analysis.fallback_message, 'info', 5000);
        state.analysing = false;
        qs('#btn-analyse', view).disabled = false;
        qs('#btn-stop', view).disabled = true;
      } else if (message.type === 'error') {
        toast(message.message || 'Không thể phân tích.', 'error');
        state.analysing = false;
        qs('#btn-analyse', view).disabled = false;
        qs('#btn-stop', view).disabled = true;
      }
    };
    socket.onerror = () => {
      state.analysing = false;
      qs('#btn-analyse', view).disabled = false;
      qs('#btn-stop', view).disabled = true;
      toast('Mất kết nối phân tích. Hãy thử lại.', 'error');
    };
    socket.onclose = () => {
      state.analysing = false;
      qs('#btn-analyse', view).disabled = false;
      qs('#btn-stop', view).disabled = true;
    };
  }

  async function requestHint() {
    try {
      const engine = qs('#analysis-engine-select', view).value || state.engine;
      const hint = await post('/api/analysis/hint', {
        fen: state.fen,
        engine,
        depth: 4,
        movetime_ms: 500,
        multipv: 3,
      });
      state.hint = hint;
      if (state.board && hint.from && hint.to) {
        state.board.setHint({ from: hint.from, to: hint.to });
      }
      coach.hidden = false;
      coach.innerHTML = `
        <strong>Gợi ý từ ${esc(hint.engine_label || engineLabel(hint.engine || engine))}</strong>
        <div>${esc(hint.explanation || `Nước tốt nhất: ${hint.san || ''}`)}</div>
      `;
    } catch (error) {
      showError(error);
    }
  }

  async function importPgn() {
    const pgn = qs('#analysis-pgn', view).value.trim();
    if (!pgn) {
      toast('Hãy dán PGN vào ô bên dưới.', 'info');
      return;
    }
    try {
      const data = await post('/api/analysis/parse-pgn', { pgn });
      const game = data.games?.[0];
      if (!game) {
        toast('Không tìm thấy ván cờ trong PGN.', 'error');
        return;
      }
      state.history = [];
      state.fen = game.start_fen || START_FEN;
      for (const uci of game.moves_uci || []) {
        const board = parseFen(state.fen).board;
        if (!applyUci(board, uci)) break;
        state.history.push({ uci, san: uci });
        state.fen = boardToFen(board, game.start_fen || START_FEN, state.history.length);
      }
      state.board.clearHint();
      state.board.clearUserAnnotations();
      updateBoard({ animate: false });
      await refreshLegalMoves();
      renderVariation();
      refreshExplorer();
      toast(`Đã tải ${game.white} — ${game.black}.`, 'success');
    } catch (error) {
      showError(error);
    }
  }

  async function exportPgn() {
    const lines = state.history.map((item) => item.san);
    const pgn = `[Event "Neon Chess Analysis"]\n[White "Phân tích"]\n[Black "Phân tích"]\n[Result "*"]\n[FEN "${START_FEN}"]\n\n1. ${lines.join(' ')} *`;
    qs('#analysis-pgn', view).value = pgn;
    try {
      await navigator.clipboard.writeText(pgn);
      toast('Đã xuất và sao chép PGN.', 'success');
    } catch {
      toast('Đã xuất PGN vào ô văn bản.', 'success');
    }
  }

  function toggleFocus() {
    host.classList.toggle('focus-mode');
  }

  function onKeyDown(event) {
    const target = event.target;
    if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)) return;
    if (document.getElementById('modal-root') && !document.getElementById('modal-root').hidden) return;
    if (event.key === 'x' || event.key === 'X') {
      state.board?.flip();
      event.preventDefault();
    } else if (event.key === 'z' || event.key === 'Z') {
      toggleFocus();
      event.preventDefault();
    } else if (event.key === 'f' || event.key === 'F') {
      state.board?.setSlam();
    } else if (event.key === 'h' || event.key === 'H') {
      requestHint();
    } else if (event.key === 'ArrowLeft') {
      if (state.history.length) rebuildTo(state.history.length - 1);
      event.preventDefault();
    }
  }

  state.board = new BoardView(host, {
    orientation: 'white',
    pieceSet: store.settings.pieceSet,
    coords: store.settings.showCoordinates,
    onMove: (move) => playMove(move),
    onSelect: () => {
      if (state.hint) {
        state.hint = null;
        state.board?.clearHint();
        coach.hidden = true;
      }
    },
  });
  updateBoard({ animate: false });
  await refreshLegalMoves();
  renderVariation();
  refreshExplorer();

  qs('#analysis-engine-select', view).value = state.engine;
  qs('#analysis-engine-select', view).addEventListener('change', (event) => {
    state.engine = event.target.value;
    qs('#analysis-engine-badge', view).textContent = `Engine: ${engineLabel(state.engine)}`;
  });
  qs('#btn-analyse', view).addEventListener('click', requestAnalysis);
  qs('#btn-stop', view).addEventListener('click', stopAnalysis);
  qs('#btn-hint', view).addEventListener('click', requestHint);
  qs('#btn-flip', view).addEventListener('click', () => state.board?.flip());
  qs('#btn-open-editor', view).addEventListener('click', openEditor);
  qs('#btn-reset', view).addEventListener('click', () => {
    state.fen = START_FEN;
    state.history = [];
    state.board.clearHint();
    state.board.clearUserAnnotations();
    updateBoard({ animate: false });
    refreshLegalMoves();
    renderVariation();
    refreshExplorer();
  });
  qs('#btn-back', view).addEventListener('click', () => {
    if (state.history.length) rebuildTo(state.history.length - 1);
  });
  qs('#btn-apply-fen', view).addEventListener('click', async () => {
    try {
      const data = await api(`/api/board/moves?fen=${encodeURIComponent(qs('#analysis-fen', view).value.trim())}`);
      state.fen = data.fen;
      state.history = [];
      state.legalMoves = data.legal_moves || [];
      updateBoard({ animate: false });
      renderVariation();
      refreshExplorer();
    } catch (error) {
      showError(error);
    }
  });
  qs('#btn-copy-fen', view).addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(state.fen);
      toast('Đã sao chép FEN.', 'success');
    } catch {
      toast('Không thể truy cập bộ nhớ tạm.', 'error');
    }
  });
  qs('#btn-import-pgn', view).addEventListener('click', importPgn);
  qs('#btn-export-pgn', view).addEventListener('click', exportPgn);

  document.addEventListener('keydown', onKeyDown);
  setCleanup(() => {
    stopAnalysis();
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    document.removeEventListener('keydown', onKeyDown);
    state.board?.destroy();
  });
}
