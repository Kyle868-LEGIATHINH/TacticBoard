// Analysis page: free board, streaming MultiPV, position editor, variations,
// PGN/FEN import-export, game database, opening explorer and trend charts.

import { api, post, wsUrl } from './api.js';
import {
  badgeForClassification,
  closeModal,
  esc,
  evalPercent,
  openModal,
  playSound,
  qs,
  qsa,
  relativeTime,
  scoreText,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { BoardView, parseFen } from './board.js';
import { analyzePositionWasm, isBrowserEngineAvailable } from './browser_engine.js';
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
        <div class="board-shell-row">
          <div class="eval-bar-wrap" title="Thanh đánh giá (Trắng dưới / Đen trên)">
            <div class="eval-bar">
              <div class="eval-bar-fill" id="analysis-eval-fill" style="height:50%"></div>
            </div>
            <span class="eval-bar-label" id="analysis-eval-label">0.0</span>
          </div>
          <div class="board-stage">
            <div id="analysis-board-host"></div>
          </div>
        </div>
        <div class="row wrap" style="justify-content:space-between;margin-top:8px">
          <div class="row" style="gap:4px">
            <button class="btn btn-sm" id="btn-nav-start" type="button" title="Về đầu ván (Home)">|◀</button>
            <button class="btn btn-sm" id="btn-nav-prev" type="button" title="Nước trước (←)">◀</button>
            <button class="btn btn-sm" id="btn-nav-play" type="button" title="Tự phát / Dừng (Space)">▶</button>
            <button class="btn btn-sm" id="btn-nav-next" type="button" title="Nước sau (→)">▶|</button>
            <button class="btn btn-sm" id="btn-nav-end" type="button" title="Tới cuối ván (End)">⟫</button>
          </div>
          <div class="row wrap" style="gap:6px">
            <button class="btn btn-primary btn-sm" id="btn-analyse" type="button">▶ Phân tích thế</button>
            <button class="btn btn-sm" id="btn-stop" type="button" disabled>■ Dừng</button>
            <button class="btn btn-sm" id="btn-hint" type="button">💡 Gợi ý</button>
            <button class="btn btn-sm" id="btn-review-current" type="button" disabled>⚡ Game Review</button>
          </div>
        </div>
        <div class="coach-box" id="analysis-coach" hidden></div>
        <div class="card-flat" id="analysis-review-card" hidden style="margin-top:10px">
          <div class="row between wrap" style="margin-bottom:8px">
            <strong id="review-summary-title">Game Review</strong>
            <span class="badge accent" id="review-opening-badge" hidden></span>
          </div>
          <div class="review-summary" id="review-players-summary" style="margin-bottom:10px">
            <div class="stat-tile" style="padding:10px 12px">
              <span class="small muted" id="review-white-name">Trắng</span>
              <strong id="review-white-acc" style="font-size:20px">—</strong>
              <span class="small faint">Độ chính xác</span>
            </div>
            <div class="stat-tile" style="padding:10px 12px">
              <span class="small muted" id="review-black-name">Đen</span>
              <strong id="review-black-acc" style="font-size:20px">—</strong>
              <span class="small faint">Độ chính xác</span>
            </div>
          </div>
          <canvas id="analysis-eval-canvas" class="eval-graph" style="height:120px;cursor:pointer" title="Bấm vào biểu đồ để nhảy tới nước đi"></canvas>
          <div id="review-breakdown" style="margin-top:10px"></div>
          <div id="review-moments-wrap" hidden style="margin-top:10px">
            <span class="small faint" style="display:block;margin-bottom:6px">Khoảnh khắc then chốt</span>
            <div class="row wrap" id="review-moments" style="gap:6px"></div>
          </div>
        </div>
      </section>

      <aside class="panel">
        <div class="panel-head">
          <h3>Kết quả engine</h3>
          <span class="badge" id="analysis-depth">Độ sâu —</span>
        </div>
        <div class="panel-section">
          <div class="panel-body">
            <div class="row between">
              <span class="card-title">Lịch sử ván đấu</span>
              <button class="btn btn-sm" id="btn-refresh-history" type="button">↻ Tải lại</button>
            </div>
            <div class="stack" id="analysis-history-list" style="margin-top:8px;max-height:190px;overflow-y:auto;gap:6px">
              <div class="small faint">Đang tải lịch sử…</div>
            </div>
          </div>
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
    startFen: START_FEN,
    whiteName: 'Trắng',
    blackName: 'Đen',
    history: [],
    currentPly: 0,
    loadedGameId: null,
    historyGames: [],
    review: null,
    reviewBusy: false,
    playTimer: null,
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

  function updateEvalBar(scoreCp = 0, mateIn = null) {
    const fill = qs('#analysis-eval-fill', view);
    const label = qs('#analysis-eval-label', view);
    if (!fill || !label) return;
    const pct = evalPercent(scoreCp, mateIn);
    fill.style.height = `${pct}%`;
    label.textContent = mateIn !== null && mateIn !== undefined
      ? scoreText(scoreCp, mateIn)
      : `${scoreCp >= 0 ? '+' : ''}${(Number(scoreCp || 0) / 100).toFixed(1)}`;
  }

  function drawEvalGraph(points) {
    const canvas = qs('#analysis-eval-canvas', view);
    if (!canvas || !Array.isArray(points) || points.length < 2) return;
    const width = Math.max(240, canvas.clientWidth || 420);
    const height = Math.max(100, canvas.clientHeight || 120);
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, width, height);
    // Dark top (Black advantage) / subtle base
    ctx.fillStyle = '#181e22';
    ctx.fillRect(0, 0, width, height);
    const midY = height / 2;

    const coords = points.map((p, i) => {
      const x = (i / Math.max(1, points.length - 1)) * width;
      const clamped = Math.max(-800, Math.min(800, Number(p.eval || 0)));
      const y = midY - (clamped / 800) * (midY - 6);
      return [x, y];
    });
    // White advantage fill from bottom up to eval line
    ctx.beginPath();
    ctx.moveTo(0, height);
    coords.forEach(([x, y]) => ctx.lineTo(x, y));
    ctx.lineTo(width, height);
    ctx.closePath();
    ctx.fillStyle = 'rgba(244, 246, 248, 0.85)';
    ctx.fill();

    // Midline
    ctx.strokeStyle = 'rgba(126, 231, 135, 0.35)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, midY);
    ctx.lineTo(width, midY);
    ctx.stroke();

    // Highlight current ply vertical marker + dot
    const activeIdx = Math.max(0, Math.min(points.length - 1, state.currentPly));
    const [ax, ay] = coords[activeIdx];
    ctx.strokeStyle = '#7ee787';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(ax, 0);
    ctx.lineTo(ax, height);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(ax, ay, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = '#7ee787';
    ctx.fill();
  }

  function renderReviewBreakdown(moves) {
    const box = qs('#review-breakdown', view);
    const momentsWrap = qs('#review-moments-wrap', view);
    const momentsBox = qs('#review-moments', view);
    if (!box) return;
    const order = [
      ['Brilliant', 'Tuyệt tác'],
      ['Great', 'Xuất sắc'],
      ['Best', 'Tốt nhất'],
      ['Excellent', 'Rất tốt'],
      ['Good', 'Tốt'],
      ['Book', 'Khai cuộc'],
      ['Inaccuracy', 'Chưa chính xác'],
      ['Mistake', 'Sai lầm'],
      ['Miss', 'Bỏ lỡ'],
      ['Blunder', 'Sai nghiêm trọng'],
    ];
    const counts = {};
    order.forEach(([k]) => { counts[k] = { white: 0, black: 0 }; });
    (moves || []).forEach((m) => {
      if (!counts[m.classification]) counts[m.classification] = { white: 0, black: 0 };
      counts[m.classification][m.color === 'white' ? 'white' : 'black'] += 1;
    });
    const rowsHtml = order
      .filter(([k]) => (counts[k].white + counts[k].black) > 0)
      .map(([k, label]) => {
        const badge = badgeForClassification(k);
        return `
          <div class="row between" style="padding:3px 6px;border-radius:6px;font-size:12px">
            <span class="mono" style="width:28px;text-align:center;font-weight:700">${counts[k].white}</span>
            <span class="row" style="gap:6px">
              <span class="move-badge ${badge.cls}" style="position:static;min-width:20px;height:18px;font-size:10px;display:inline-flex;align-items:center;justify-content:center;border-radius:5px">${esc(badge.symbol || '•')}</span>
              <span>${esc(label)}</span>
            </span>
            <span class="mono" style="width:28px;text-align:center;font-weight:700">${counts[k].black}</span>
          </div>
        `;
      }).join('');
    box.innerHTML = rowsHtml || '';

    const keyKinds = new Set(['Brilliant', 'Great', 'Miss', 'Blunder', 'Mistake']);
    const moments = (moves || []).filter((m) => keyKinds.has(m.classification)).slice(0, 10);
    if (momentsWrap && momentsBox) {
      momentsWrap.hidden = moments.length === 0;
      momentsBox.innerHTML = moments.map((m) => {
        const badge = badgeForClassification(m.classification);
        return `
          <button class="btn btn-sm" type="button" data-jump-ply="${m.ply + 1}" title="${esc(m.explanation)}">
            <span class="move-badge ${badge.cls}" style="position:static;padding:0 4px;border-radius:4px;font-size:10px;margin-right:4px">${esc(badge.symbol)}</span>
            ${m.move_number}${m.color === 'white' ? '.' : '...'} ${esc(m.san)}
          </button>
        `;
      }).join('');
      qsa('[data-jump-ply]', momentsBox).forEach((btn) => {
        btn.addEventListener('click', () => jumpToPly(Number(btn.dataset.jumpPly)));
      });
    }
  }

  function applyReviewDecorationsForPly(ply) {
    if (!state.board) return;
    state.board.clearClassifications();
    state.board.clearHint();
    const reports = state.review?.moves || [];
    if (!reports.length || ply <= 0) {
      updateEvalBar(0, null);
      coach.hidden = true;
      return;
    }
    const report = reports.find((m) => m.ply === ply - 1);
    if (!report) return;
    updateEvalBar(report.eval_after, null);
    if (report.uci && report.uci.length >= 4) {
      state.board.setClassification(report.uci.slice(2, 4), report.classification);
    }
    if (report.best_uci && report.best_uci.length >= 4 && report.best_uci !== report.uci && !['Book', 'Best', 'Great', 'Brilliant'].includes(report.classification)) {
      state.board.setHint({ from: report.best_uci.slice(0, 2), to: report.best_uci.slice(2, 4) });
    }
    showCoachForPly(report.ply);
  }

  function showCoachForPly(ply) {
    const reports = state.review?.moves || [];
    const report = reports.find((m) => m.ply === ply);
    if (!report) return;
    coach.hidden = false;
    const badge = badgeForClassification(report.classification);
    const lossText = report.loss_cp > 0 ? ` · −${(report.loss_cp / 100).toFixed(2)}` : '';
    coach.innerHTML = `
      <strong>${esc(badge?.symbol || '')} ${esc(report.classification_vi || report.classification)} · ${report.move_number}${report.color === 'white' ? '.' : '...'} ${esc(report.san)}${lossText}</strong>
      <div>${esc(report.explanation || '')}</div>
      ${report.best_san && report.best_uci !== report.uci ? `<div class="small muted" style="margin-top:4px">Nước tốt nhất: <strong>${esc(report.best_san)}</strong></div>` : ''}
    `;
  }

  function renderVariation() {
    const list = qs('#variation-list', view);
    const reviewBtn = qs('#btn-review-current', view);
    if (reviewBtn) reviewBtn.disabled = state.history.length === 0 || state.reviewBusy;
    if (!state.history.length) {
      list.innerHTML = '<div class="small faint" style="padding:6px">Chưa có nước nào trong biến.</div>';
      return;
    }
    const reviewByPly = new Map((state.review?.moves || []).map((m) => [m.ply, m]));
    const rows = [];
    for (let i = 0; i < state.history.length; i += 2) {
      const num = Math.floor(i / 2) + 1;
      const cellHtml = (idx) => {
        if (idx >= state.history.length) return '<span></span>';
        const item = state.history[idx];
        const rev = reviewByPly.get(idx);
        const badge = rev ? badgeForClassification(rev.classification) : null;
        const active = state.currentPly === idx + 1;
        return `
          <button class="move-cell ${active ? 'active' : ''}" type="button" data-history-index="${idx}">
            <span class="move-san">${esc(rev?.san || item.san || item.uci)}</span>
            ${badge && badge.symbol ? `<span class="move-badge ${badge.cls}" title="${esc(rev.classification_vi || rev.classification)}">${esc(badge.symbol)}</span>` : ''}
          </button>
        `;
      };
      const rowCurrent = state.currentPly === i + 1 || state.currentPly === i + 2;
      rows.push(`
        <div class="move-row ${rowCurrent ? 'current' : ''}">
          <span class="move-num">${num}.</span>
          ${cellHtml(i)}
          ${cellHtml(i + 1)}
        </div>
      `);
    }
    list.innerHTML = rows.join('');
    qsa('[data-history-index]', list).forEach((button) => {
      button.addEventListener('click', () => {
        const index = Number(button.dataset.historyIndex);
        jumpToPly(index + 1);
      });
    });
    const activeCell = list.querySelector('.move-cell.active');
    if (activeCell) {
      const listRect = list.getBoundingClientRect();
      const actRect = activeCell.getBoundingClientRect();
      if (actRect.top < listRect.top) {
        list.scrollTop += actRect.top - listRect.top;
      } else if (actRect.bottom > listRect.bottom) {
        list.scrollTop += actRect.bottom - listRect.bottom;
      }
    }
  }

  function jumpToPly(plies) {
    const clamped = Math.max(0, Math.min(state.history.length, plies));
    const prevPly = state.currentPly;
    const board = parseFen(state.startFen).board;
    for (let index = 0; index < clamped; index += 1) {
      applyUci(board, state.history[index].uci);
    }
    state.currentPly = clamped;
    state.fen = boardToFen(board, state.startFen, clamped);
    updateBoard();
    renderVariation();
    refreshLegalMoves();
    if (state.review) {
      applyReviewDecorationsForPly(clamped);
      drawEvalGraph(state.review.eval_graph || []);
      if (clamped > prevPly) {
        const report = (state.review.moves || []).find((m) => m.ply === clamped - 1);
        if (report && String(report.classification).toLowerCase() === 'brilliant') playSound('brilliant');
        else if (report?.san?.includes('#') || report?.san?.includes('+')) playSound('check');
        else if (report?.san?.includes('x')) playSound('capture');
        else if (report?.san?.startsWith('O-O')) playSound('castle');
        else playSound('move');
      }
    }
  }

  function stopAutoPlay() {
    if (state.playTimer) {
      window.clearInterval(state.playTimer);
      state.playTimer = null;
    }
    const btn = qs('#btn-nav-play', view);
    if (btn) btn.textContent = '▶';
  }

  function toggleAutoPlay() {
    if (state.playTimer) {
      stopAutoPlay();
      return;
    }
    if (!state.history.length) return;
    if (state.currentPly >= state.history.length) jumpToPly(0);
    const btn = qs('#btn-nav-play', view);
    if (btn) btn.textContent = '⏸';
    state.playTimer = window.setInterval(() => {
      if (state.currentPly >= state.history.length) {
        stopAutoPlay();
        return;
      }
      jumpToPly(state.currentPly + 1);
    }, 850);
  }

  function rebuildTo(plies) {
    const board = parseFen(state.startFen).board;
    for (let index = 0; index < plies && index < state.history.length; index += 1) {
      applyUci(board, state.history[index].uci);
    }
    state.history = state.history.slice(0, plies);
    state.currentPly = plies;
    state.review = null;
    state.fen = boardToFen(board, state.startFen, plies);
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
    const lastIdx = state.currentPly - 1;
    const lastUci = lastIdx >= 0 && lastIdx < state.history.length ? state.history[lastIdx].uci : null;
    state.board.setPosition(state.fen, {
      legalMoves: state.legalMoves || [],
      lastMove: lastUci ? {
        from: lastUci.slice(0, 2),
        to: lastUci.slice(2, 4),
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
    state.history = state.history.slice(0, state.currentPly);
    state.history.push({ uci: move.uci, san });
    state.currentPly = state.history.length;
    state.review = null;
    state.fen = boardToFen(board, state.startFen, state.currentPly);
    state.hint = null;
    state.board?.clearHint();
    updateBoard();
    renderVariation();
    refreshLegalMoves();
    refreshExplorer();
    if (state.analysing) requestAnalysis();
  }

  async function loadGameObject(game, { autoReview = false } = {}) {
    stopAutoPlay();
    const movesUci = Array.isArray(game.moves_uci) ? game.moves_uci : [];
    state.startFen = game.start_fen || START_FEN;
    state.whiteName = game.white_name || (game.color === 'black' ? (game.opponent || 'Trắng') : 'Bạn (Trắng)');
    state.blackName = game.black_name || (game.color === 'white' ? (game.opponent || 'Đen') : 'Bạn (Đen)');
    state.loadedGameId = game.game_id || null;
    state.history = [];
    state.review = null;
    qs('#analysis-review-card', view).hidden = true;
    coach.hidden = true;
    updateEvalBar(0, null);
    state.fen = state.startFen;
    for (const uci of movesUci) {
      const board = parseFen(state.fen).board;
      if (!applyUci(board, uci)) break;
      state.history.push({ uci, san: uci });
      state.fen = boardToFen(board, state.startFen, state.history.length);
    }
    state.currentPly = state.history.length;
    state.board?.clearHint();
    state.board?.clearClassifications();
    state.board?.clearUserAnnotations();
    updateBoard({ animate: false });
    await refreshLegalMoves();
    renderVariation();
    refreshExplorer();
    if (autoReview && state.history.length > 0) {
      await runFastReview();
    }
  }

  async function runFastReview() {
    if (!state.history.length || state.reviewBusy) return;
    stopAutoPlay();
    state.reviewBusy = true;
    const reviewBtn = qs('#btn-review-current', view);
    if (reviewBtn) {
      reviewBtn.disabled = true;
      reviewBtn.textContent = 'Đang review…';
    }
    qs('#analysis-lines', view).innerHTML = '<div class="empty-state"><span class="spinner"></span> Đang phân tích nhanh cả ván…</div>';
    try {
      const engine = qs('#analysis-engine-select', view).value || state.engine;
      const result = await post('/api/analysis/review', {
        game_id: state.loadedGameId,
        start_fen: state.startFen,
        moves_uci: state.history.map((h) => h.uci),
        engine,
        depth: 5,
        movetime_ms: 100,
      });
      state.review = result;
      (result.moves || []).forEach((m) => {
        if (state.history[m.ply]) state.history[m.ply].san = m.san || state.history[m.ply].uci;
      });
      const card = qs('#analysis-review-card', view);
      if (card) card.hidden = false;
      qs('#review-white-name', view).textContent = state.whiteName || 'Trắng';
      qs('#review-black-name', view).textContent = state.blackName || 'Đen';
      qs('#review-white-acc', view).textContent = `${Number(result.white_accuracy || 0).toFixed(1)}%`;
      qs('#review-black-acc', view).textContent = `${Number(result.black_accuracy || 0).toFixed(1)}%`;
      const openBadge = qs('#review-opening-badge', view);
      if (openBadge) {
        if (result.opening_name) {
          openBadge.textContent = result.opening_name;
          openBadge.hidden = false;
        } else {
          openBadge.hidden = true;
        }
      }
      qs('#analysis-engine-badge', view).textContent = `Engine: ${result.engine_label || engineLabel(result.engine || engine)}`;
      qs('#analysis-lines', view).innerHTML = `<div class="small muted">Review xong (${result.moves?.length || 0} nước). Dùng ◀ / ▶ hoặc bấm từng nước / biểu đồ để xem giải thích & mũi tên nước tốt nhất.</div>`;
      renderReviewBreakdown(result.moves || []);
      renderVariation();
      applyReviewDecorationsForPly(state.currentPly);
      drawEvalGraph(result.eval_graph || []);
      toast('Đã hoàn tất Game Review!', 'success');
    } catch (error) {
      showError(error);
      qs('#analysis-lines', view).innerHTML = '<div class="empty-state">Không thể phân tích ván đấu.</div>';
    } finally {
      state.reviewBusy = false;
      if (reviewBtn) {
        reviewBtn.disabled = state.history.length === 0;
        reviewBtn.textContent = '⚡ Game Review';
      }
    }
  }

  async function refreshHistory() {
    const box = qs('#analysis-history-list', view);
    if (!box) return;
    box.innerHTML = '<div class="small faint">Đang tải lịch sử…</div>';
    try {
      const data = await api('/api/analysis/history?limit=25');
      state.historyGames = data.games || [];
      if (!data.authenticated) {
        box.innerHTML = '<div class="small faint">Đăng nhập để xem và phân tích lịch sử ván đấu đã lưu.</div>';
        return;
      }
      if (!state.historyGames.length) {
        box.innerHTML = '<div class="small faint">Chưa có ván đấu nào hoàn thành.</div>';
        return;
      }
      box.innerHTML = state.historyGames.map((g, idx) => `
        <div class="list-card" style="padding:8px 10px;gap:8px">
          <div class="grow" style="min-width:0">
            <div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">
              <strong>${esc(g.opponent)}</strong>
              <span class="badge ${g.result === 'win' ? 'accent' : g.result === 'loss' ? 'danger' : ''}">${esc(g.result)}</span>
            </div>
            <div class="small faint">${esc(g.time_control)} · ${g.move_count} nước · ${esc(relativeTime(g.played_at))}</div>
          </div>
          <div class="row" style="gap:4px">
            <button class="btn btn-sm" type="button" data-load-hist="${idx}">Tải</button>
            <button class="btn btn-sm btn-primary" type="button" data-review-hist="${idx}" ${g.move_count ? '' : 'disabled'}>Review</button>
          </div>
        </div>
      `).join('');
      qsa('[data-load-hist]', box).forEach((btn) => {
        btn.addEventListener('click', () => {
          const g = state.historyGames[Number(btn.dataset.loadHist)];
          if (g) loadGameObject(g, { autoReview: false });
        });
      });
      qsa('[data-review-hist]', box).forEach((btn) => {
        btn.addEventListener('click', () => {
          const g = state.historyGames[Number(btn.dataset.reviewHist)];
          if (g) loadGameObject(g, { autoReview: true });
        });
      });
    } catch {
      box.innerHTML = '<div class="small faint">Không thể tải lịch sử ván đấu.</div>';
    }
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

  async function requestAnalysis() {
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    state.analysing = true;
    qs('#btn-analyse', view).disabled = true;
    qs('#btn-stop', view).disabled = false;
    qs('#analysis-lines', view).innerHTML = '<div class="empty-state"><span class="spinner"></span> Đang tính toán…</div>';
    const engine = qs('#analysis-engine-select', view).value || state.engine;
    state.engine = engine;
    if (engine === 'stockfish' && await isBrowserEngineAvailable()) {
      try {
        const analysis = await analyzePositionWasm({ fen: state.fen, depth: 14, movetimeMs: 1200, multipv: 3 });
        qs('#analysis-depth', view).textContent = `Độ sâu ${analysis.depth || '—'}`;
        renderLines(analysis.lines || [], analysis.engine_label || 'Stockfish WASM (CPU máy bạn)');
        qs('#analysis-engine-badge', view).textContent = `Engine: ${analysis.engine_label} · ${analysis.score_text || ''}`;
        updateEvalBar(analysis.score_cp, analysis.mate_in);
        state.analysing = false;
        qs('#btn-analyse', view).disabled = false;
        qs('#btn-stop', view).disabled = true;
        return;
      } catch {
        // Fall through to server WebSocket analysis.
      }
    }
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
      if (state.history.length && state.currentPly > 0) jumpToPly(state.currentPly - 1);
      event.preventDefault();
    } else if (event.key === 'ArrowRight') {
      if (state.history.length && state.currentPly < state.history.length) jumpToPly(state.currentPly + 1);
      event.preventDefault();
    } else if (event.key === 'Home') {
      if (state.history.length) jumpToPly(0);
      event.preventDefault();
    } else if (event.key === 'End') {
      if (state.history.length) jumpToPly(state.history.length);
      event.preventDefault();
    } else if (event.key === ' ') {
      if (state.history.length) toggleAutoPlay();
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
  refreshHistory();

  qs('#analysis-engine-select', view).value = state.engine;
  qs('#analysis-engine-select', view).addEventListener('change', (event) => {
    state.engine = event.target.value;
    qs('#analysis-engine-badge', view).textContent = `Engine: ${engineLabel(state.engine)}`;
  });
  qs('#btn-analyse', view).addEventListener('click', requestAnalysis);
  qs('#btn-stop', view).addEventListener('click', stopAnalysis);
  qs('#btn-hint', view).addEventListener('click', requestHint);
  qs('#btn-review-current', view).addEventListener('click', runFastReview);
  qs('#btn-refresh-history', view).addEventListener('click', refreshHistory);
  qs('#btn-nav-start', view).addEventListener('click', () => jumpToPly(0));
  qs('#btn-nav-prev', view).addEventListener('click', () => jumpToPly(state.currentPly - 1));
  qs('#btn-nav-play', view).addEventListener('click', toggleAutoPlay);
  qs('#btn-nav-next', view).addEventListener('click', () => jumpToPly(state.currentPly + 1));
  qs('#btn-nav-end', view).addEventListener('click', () => jumpToPly(state.history.length));
  qs('#analysis-eval-canvas', view)?.addEventListener('click', (event) => {
    const pts = state.review?.eval_graph || [];
    if (pts.length < 2) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)));
    const ply = Math.round(ratio * (pts.length - 1));
    jumpToPly(ply);
  });
  qs('#btn-flip', view).addEventListener('click', () => state.board?.flip());
  qs('#btn-open-editor', view).addEventListener('click', openEditor);
  qs('#btn-reset', view).addEventListener('click', () => {
    state.startFen = START_FEN;
    state.fen = START_FEN;
    state.history = [];
    state.currentPly = 0;
    state.loadedGameId = null;
    state.review = null;
    qs('#analysis-review-card', view).hidden = true;
    coach.hidden = true;
    state.board.clearHint();
    state.board.clearUserAnnotations();
    updateBoard({ animate: false });
    refreshLegalMoves();
    renderVariation();
    refreshExplorer();
  });

  if (window.__NEON_ANALYSIS_GAME__) {
    const pending = window.__NEON_ANALYSIS_GAME__;
    window.__NEON_ANALYSIS_GAME__ = null;
    loadGameObject(pending, { autoReview: Boolean(pending.autoReview) });
  }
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
    stopAutoPlay();
    stopAnalysis();
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    document.removeEventListener('keydown', onKeyDown);
    state.board?.destroy();
  });
}
