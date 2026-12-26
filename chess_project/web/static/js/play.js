// Play page: New Game dialog, live game state, clocks, move list, eval bar,
// hints, takeback/draw/resign, premoves, keyboard shortcuts and game review.

import { api, post, wsUrl } from './api.js';
import {
  badgeForClassification,
  closeModal,
  confetti,
  confirmDialog,
  esc,
  formatClock,
  openModal,
  playSound,
  qs,
  qsa,
  scoreText,
  setPageMeta,
  showError,
  slamEffect,
  toast,
} from './core.js';
import { BoardView, pieceLetterFor, parseFen } from './board.js';
import { analyzePositionLocalCpu, analyzePositionWasm, isBrowserEngineAvailable } from './browser_engine.js';
import {
  activeEngineFor,
  engineLabel,
  engineOptionsHtml,
  navigate,
  refreshEngines,
  refreshSession,
  saveSettings,
  setCleanup,
  store,
  stockfishMessage,
} from './state.js';
import { rankBadgeHtml } from './pages_account.js';

const PIECE_ORDER = 'QRBNP';

function pieceLetter(piece) {
  return piece ? piece.toUpperCase() : '';
}

export async function renderPlay(view, routeParam = '') {
  setPageMeta('Play Chess', 'Auto-match worldwide in ranked or casual games, or challenge bots');
  const initTc = store.settings.autoMatchTimeControl || 'rapid';
  const initRanked = Boolean(store.settings.autoMatchRanked && (!store.user || !store.user.is_guest));
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Play Chess</h2>
        <p>Find an opponent automatically in Ranked or Casual mode, or play against human-timed bots and local rooms.</p>
      </div>
      <div class="row wrap">
        <a class="btn btn-ghost" href="#/leaderboards">🏆 Leaderboards</a>
        <button class="btn" id="btn-new-game" type="button">＋ Bot / Local / Room</button>
        <button class="btn btn-ghost" id="btn-resume" type="button" hidden>Resume Local</button>
      </div>
    </div>

    <div class="matchmaking-bar" id="mm-bar">
      <div class="row wrap">
        <strong class="mono" style="color:var(--accent)">⚡ AUTO MATCH</strong>
        <select class="select" id="mm-tc" style="width:155px">
          <option value="any" ${initTc === 'any' ? 'selected' : ''}>Any Time Control</option>
          <option value="bullet" ${initTc === 'bullet' ? 'selected' : ''}>Bullet 1+0</option>
          <option value="bullet_2_1" ${initTc === 'bullet_2_1' ? 'selected' : ''}>Bullet 2+1</option>
          <option value="blitz" ${initTc === 'blitz' ? 'selected' : ''}>Blitz 3+2</option>
          <option value="blitz_5_0" ${initTc === 'blitz_5_0' ? 'selected' : ''}>Blitz 5+0</option>
          <option value="rapid" ${initTc === 'rapid' ? 'selected' : ''}>Rapid 10+0</option>
          <option value="rapid_10_5" ${initTc === 'rapid_10_5' ? 'selected' : ''}>Rapid 10+5</option>
          <option value="rapid_15_10" ${initTc === 'rapid_15_10' ? 'selected' : ''}>Rapid 15+10</option>
          <option value="daily" ${initTc === 'daily' ? 'selected' : ''}>Daily 24h</option>
        </select>
        <div class="pill-tabs" id="mm-mode-tabs">
          <button type="button" class="${initRanked ? '' : 'active'}" data-mm-ranked="0">Casual</button>
          <button type="button" class="${initRanked ? 'active' : ''}" data-mm-ranked="1">Ranked</button>
        </div>
      </div>
      <div class="row wrap">
        <span class="small muted" id="mm-status-hint">${store.cooldown?.in_cooldown ? `⚠ Cooldown: ${store.cooldown.remaining_seconds}s` : 'Server-verified clocks & Glicko-2'}</span>
        <button class="btn btn-primary" id="btn-auto-match" type="button">⚡ Find Opponent</button>
      </div>
    </div>

    <div id="online-banners"></div>

    <div class="play-layout" id="play-layout">
      <section class="board-area" aria-label="Khu vực bàn cờ">
        <div class="board-shell-row">
          <div class="eval-bar-wrap" id="eval-bar-wrap" title="Thanh đánh giá" hidden>
            <div class="eval-bar"><div class="eval-bar-fill" id="eval-fill" style="height:50%"></div></div>
            <span class="eval-bar-label" id="eval-label">0.00</span>
          </div>
          <div class="board-stage" id="board-stage">
            <div class="player-bar top" id="bar-top">
              <img class="avatar" src="/static/assets/avatars/bot.svg" alt="">
              <div class="player-info"><strong id="top-name">Đối thủ</strong><small id="top-meta">—</small></div>
              <div class="captured-row" id="top-captured"></div>
              <button class="btn btn-ghost btn-sm focus-exit" id="focus-exit" type="button" hidden>Exit Focus <kbd>Z</kbd></button>
              <div class="clock" id="top-clock">10:00</div>
            </div>
            <div id="board-host"></div>
            <div class="player-bar bottom" id="bar-bottom">
              <img class="avatar" src="/static/assets/avatars/player.svg" alt="">
              <div class="player-info"><strong id="bottom-name">Bạn</strong><small id="bottom-meta">—</small></div>
              <div class="captured-row" id="bottom-captured"></div>
              <div class="clock" id="bottom-clock">10:00</div>
            </div>
          </div>
        </div>
        <div class="row wrap" id="play-controls">
          <button class="btn btn-primary" id="btn-hint" type="button">💡 Gợi ý <kbd>H</kbd></button>
          <button class="btn" id="btn-flip" type="button">⇅ Lật bàn <kbd>X</kbd></button>
          <button class="btn" id="btn-takeback" type="button">↶ Hoàn nước</button>
          <button class="btn" id="btn-draw" type="button">½ Đề nghị hòa</button>
          <button class="btn btn-danger" id="btn-resign" type="button">⚑ Xin thua</button>
          <button class="btn" id="btn-abort-online" type="button" hidden>✕ Abort</button>
          <button class="btn btn-ghost btn-sm" id="btn-report-online" type="button" hidden>⚑ Report</button>
          <span class="badge" id="engine-badge">Engine: —</span>
        </div>
        <div class="coach-box" id="hint-box" hidden></div>
      </section>

      <aside class="panel" id="side-panel" aria-label="Thông tin ván đấu">
        <div class="panel-head">
          <div>
            <h3 class="opening-name" id="opening-name">Ván mới</h3>
            <span class="engine-attribution" id="game-engine-note">Chưa bắt đầu</span>
          </div>
          <span class="badge" id="turn-badge">Trắng đi</span>
        </div>
        <div class="panel-section">
          <div class="panel-body" style="padding-bottom:8px">
            <div class="row between">
              <span class="card-title">Danh sách nước đi</span>
              <span class="small faint" id="move-count">0 nước</span>
            </div>
          </div>
          <div class="move-list" id="move-list" style="padding:0 10px 8px"></div>
        </div>
        <div class="panel-section" id="admin-cheat-panel" hidden>
          <div class="panel-body">
            <div class="row between" style="margin-bottom:8px">
              <span class="card-title">🛡 Admin Cheat / Assist</span>
              <span class="badge purple">ADMIN ONLY</span>
            </div>
            <div class="row wrap" style="gap:6px">
              <button class="btn btn-sm" id="btn-cheat-eval" type="button">Eval Bar: OFF</button>
              <button class="btn btn-sm btn-primary" id="btn-cheat-toggle" type="button">Cheat: ON</button>
            </div>
          </div>
        </div>
        <div class="panel-section" id="review-panel" hidden>
          <div class="panel-body">
            <div class="row between" style="margin-bottom:8px">
              <span class="card-title">Đánh giá ván đấu</span>
              <span class="badge accent" id="review-engine">—</span>
            </div>
            <div class="review-summary" id="review-summary"></div>
            <div class="review-actions">
              <button class="btn btn-sm" id="review-best" type="button">Best</button>
              <button class="btn btn-sm" id="review-followup" type="button">Xem tiếp</button>
              <button class="btn btn-sm" id="review-next" type="button">Nước tiếp</button>
            </div>
            <div class="coach-box" id="review-coach" style="margin-top:9px"></div>
            <div style="margin-top:10px">
              <span class="card-title">Khoảnh khắc</span>
              <div class="moments-list" id="review-moments" style="margin-top:6px"></div>
            </div>
          </div>
        </div>
        <div class="panel-section">
          <div class="panel-body" id="eval-lines-wrap" hidden>
            <span class="card-title">Top 3 nước đi</span>
            <div class="eval-lines" id="eval-lines" style="margin-top:8px"></div>
          </div>
        </div>
        <div class="nav-row">
          <button class="icon-btn" id="nav-first" type="button" title="Đầu ván">⏮</button>
          <button class="icon-btn" id="nav-prev" type="button" title="Nước trước">◀</button>
          <button class="icon-btn" id="nav-play" type="button" title="Tự động xem lại">▶</button>
          <button class="icon-btn" id="nav-next" type="button" title="Nước tiếp">▶|</button>
          <button class="icon-btn" id="nav-last" type="button" title="Cuối ván">⏭</button>
        </div>
        <div class="panel-section" id="chat-panel" hidden>
          <div class="panel-body">
            <div class="row between" style="margin-bottom:8px">
              <span class="card-title">Chat</span>
              <span class="small faint" id="chat-count">0 tin</span>
            </div>
            <div class="chat-messages" id="chat-messages" aria-live="polite">
              <div class="chat-empty">Chưa có tin nhắn nào. Hãy gửi lời chào!</div>
            </div>
            <form class="chat-form" id="chat-form" autocomplete="off">
              <input class="input" id="chat-input" type="text" maxlength="300" placeholder="Nhắn tin với đối thủ…">
              <button class="btn btn-primary btn-sm" id="chat-send" type="submit">Gửi</button>
            </form>
          </div>
        </div>
      </aside>
    </div>
  `;

  const state = {
    game: null,
    board: null,
    socket: null,
    wsBackoffMs: 1000,
    wsReconnectTimer: null,
    pollTimer: null,
    tickTimer: null,
    mmTimer: null,
    mmRanked: initRanked,
    claimingTimeout: false,
    chatMessages: [],
    chatLastId: 0,
    chatGameId: null,
    clockBase: { white: 0, black: 0, at: Date.now() },
    selectedMoveIndex: -1,
    hintStage: 0,
    hint: null,
    review: null,
    reviewPly: -1,
    reviewTimer: null,
    focusMode: false,
    lastFen: null,
    gameEndShown: false,
    premove: null,
    starting: false,
  };

  const boardHost = qs('#board-host', view);
  const boardStage = qs('#board-stage', view);
  const focusExit = qs('#focus-exit', view);

  function showHintBox(html) {
    const box = qs('#hint-box', view);
    box.hidden = false;
    box.innerHTML = html;
  }

  function hideHintBox() {
    const box = qs('#hint-box', view);
    box.hidden = true;
    box.innerHTML = '';
  }

  function updateEval(scoreCp, mateIn) {
    const pct = Math.max(2, Math.min(98, 50 + 50 * Math.tanh(Number(scoreCp || 0) / 350)));
    const fill = qs('#eval-fill', view);
    if (fill) fill.style.height = `${mateIn ? (mateIn > 0 ? 100 : 0) : pct}%`;
    const label = qs('#eval-label', view);
    if (label) label.textContent = scoreText(scoreCp, mateIn);
  }

  function setClockText(whiteMs, blackMs) {
    const topClock = qs('#top-clock', view);
    const bottomClock = qs('#bottom-clock', view);
    if (!topClock || !bottomClock || !state.game) return;
    const humanColor = state.game.human_color || 'white';
    const topIsWhite = state.board?.orientation === 'black';
    const topMs = topIsWhite ? whiteMs : blackMs;
    const bottomMs = topIsWhite ? blackMs : whiteMs;
    topClock.textContent = formatClock(topMs);
    bottomClock.textContent = formatClock(bottomMs);
    topClock.classList.toggle('low', topMs < 20000);
    bottomClock.classList.toggle('low', bottomMs < 20000);
  }

  function renderCaptured(game) {
    const captured = game.captured || { white: [], black: [] };
    const topIsWhite = state.board?.orientation === 'black';
    const topList = topIsWhite ? captured.white : captured.black;
    const bottomList = topIsWhite ? captured.black : captured.white;
    const render = (list) => (list || [])
      .slice()
      .sort((a, b) => PIECE_ORDER.indexOf(a.toUpperCase()) - PIECE_ORDER.indexOf(b.toUpperCase()))
      .map((piece) => `<img src="/static/assets/pieces/${store.settings.pieceSet === 'neon' ? 'neon' : 'classic'}/${piece === piece.toUpperCase() ? 'w' : 'b'}${piece.toUpperCase()}.svg" alt="${esc(piece)}">`)
      .join('');
    qs('#top-captured', view).innerHTML = render(topList);
    qs('#bottom-captured', view).innerHTML = render(bottomList);
  }

  function renderPlayerBars(game) {
    const humanColor = game.human_color || 'white';
    const white = game.white || { name: game.white_name, elo: game.white_elo, rank: game.white_rank };
    const black = game.black || { name: game.black_name, elo: game.black_elo, rank: game.black_rank };
    const orientation = state.board?.orientation || 'white';
    const topPlayer = orientation === 'white' ? black : white;
    const bottomPlayer = orientation === 'white' ? white : black;
    const topColor = orientation === 'white' ? 'black' : 'white';
    const bottomColor = orientation === 'white' ? 'white' : 'black';

    const topRank = topPlayer.rank || (topColor === 'white' ? game.white_rank : game.black_rank);
    const bottomRank = bottomPlayer.rank || (bottomColor === 'white' ? game.white_rank : game.black_rank);

    qs('#top-name', view).innerHTML = `${esc(topPlayer.name || 'Đối thủ')} ${game.stateless && topRank ? rankBadgeHtml(topRank) : ''}`;
    qs('#bottom-name', view).innerHTML = `${esc(bottomPlayer.name || 'Bạn')} ${game.stateless && bottomRank ? rankBadgeHtml(bottomRank) : ''}`;
    qs('#top-meta', view).textContent = `Rating ${topPlayer.elo ?? '—'} · ${topColor === 'white' ? 'White' : 'Black'}`;
    qs('#bottom-meta', view).textContent = `Rating ${bottomPlayer.elo ?? '—'} · ${bottomColor === 'white' ? 'White' : 'Black'}`;
    qs('#bar-top', view).classList.toggle('active', game.turn === topColor && !game.finished);
    qs('#bar-bottom', view).classList.toggle('active', game.turn === bottomColor && !game.finished);

    const topAvatar = qs('#bar-top img.avatar', view);
    const bottomAvatar = qs('#bar-bottom img.avatar', view);
    const bothHuman = Boolean(game.stateless || game.mode === 'online' || game.mode === 'friend');
    if (topAvatar) topAvatar.src = `/static/assets/avatars/${bothHuman || topColor === humanColor ? 'player' : 'bot'}.svg`;
    if (bottomAvatar) bottomAvatar.src = `/static/assets/avatars/${bothHuman || bottomColor === humanColor ? 'player' : 'bot'}.svg`;

    const turnBadge = qs('#turn-badge', view);
    if (game.finished) turnBadge.textContent = `${game.status === 'aborted' ? 'Aborted' : 'Finished'} · ${game.result}`;
    else turnBadge.textContent = game.turn === 'white' ? 'White to move' : 'Black to move';
    turnBadge.className = `badge ${game.in_check ? 'danger' : 'accent'}`;

    const engineBadge = qs('#engine-badge', view);
    if (engineBadge) {
      if (game.stateless) {
        engineBadge.textContent = game.rated ? '★ Ranked Match' : 'Casual Online';
        engineBadge.className = `badge ${game.rated ? 'purple' : 'blue'}`;
      } else {
        engineBadge.textContent = `Engine: ${game.bot_engine_label || game.engine_label || engineLabel(game.bot_engine || game.engine_used)}`;
        engineBadge.className = `badge ${(game.bot_engine || game.engine_used) === 'stockfish' ? 'blue' : 'accent'}`;
      }
    }
    const note = qs('#game-engine-note', view);
    if (note) {
      if (game.stateless) {
        const exp = game.expected_rating?.[humanColor];
        const expText = exp ? ` · Win ${exp.win >= 0 ? `+${exp.win}` : exp.win} / Draw ${exp.draw >= 0 ? `+${exp.draw}` : exp.draw} / Loss ${exp.loss}` : '';
        note.textContent = `${game.rated ? 'Ranked' : 'Casual'} · ${game.time_control}${expText}`;
      } else {
        const parts = [`${game.mode === 'bot' || game.mode === 'practice' ? 'Đấu máy' : game.mode === 'online' ? 'Trực tuyến' : game.mode === 'local' ? 'Hai người' : 'Bạn bè'}`];
        if (game.time_control) parts.push(game.time_control);
        if (game.engine_fallback && game.engine_message) parts.push('đã tự chuyển sang Mô hình gốc');
        note.textContent = parts.join(' · ');
      }
    }
    renderOnlineBanners(game);
    renderCaptured(game);
    updateClockDisplay();
  }

  function renderOnlineBanners(game) {
    const host = qs('#online-banners', view);
    if (!host) return;
    if (!game || !game.stateless || game.finished) {
      host.innerHTML = '';
      return;
    }
    const parts = [];
    if (game.first_move_remaining_seconds !== null && game.first_move_remaining_seconds !== undefined && game.move_number < 2) {
      parts.push(`
        <div class="away-banner" style="border-color:var(--line-soft);background:var(--accent-soft);color:var(--accent)">
          <span>⏱ First-move check: <strong>${game.first_move_remaining_seconds}s</strong> remaining (no-show aborts without rating loss).</span>
        </div>
      `);
    }
    const myColor = game.viewer_color;
    const oppColor = myColor === 'white' ? 'black' : (myColor === 'black' ? 'white' : null);
    const oppAway = oppColor && game.away ? game.away[oppColor] : null;
    if (oppAway && oppAway.away) {
      parts.push(`
        <div class="away-banner">
          <span>⚠ Opponent seems away — ${oppAway.claimable ? 'grace period expired! You can claim the win now.' : `claim win in <strong>${oppAway.remaining_seconds}s</strong>`}</span>
          <button class="btn btn-sm ${oppAway.claimable ? 'btn-primary' : ''}" type="button" id="btn-claim-win" ${oppAway.claimable ? '' : 'disabled'}>Claim Win</button>
        </div>
      `);
    }
    if (myColor && game.draw_offer_by && game.draw_offer_by !== myColor) {
      parts.push(`
        <div class="away-banner" style="border-color:rgba(79,156,249,.4);background:var(--blue-soft);color:#9ccaff">
          <span>½ Your opponent offered a draw.</span>
          <div class="row" style="gap:6px">
            <button class="btn btn-sm btn-primary" type="button" id="btn-accept-draw-banner">Accept Draw</button>
            <button class="btn btn-sm" type="button" id="btn-decline-draw-banner">Decline</button>
          </div>
        </div>
      `);
    }
    host.innerHTML = parts.join('');
    qs('#btn-claim-win', host)?.addEventListener('click', claimOnlineTimeout);
    qs('#btn-accept-draw-banner', host)?.addEventListener('click', () => sendOnlineDraw('accept'));
    qs('#btn-decline-draw-banner', host)?.addEventListener('click', () => sendOnlineDraw('decline'));
  }

  function renderMoveList() {
    const list = qs('#move-list', view);
    if (!list) return;
    const game = state.game;
    if (!game || !game.history_uci?.length) {
      list.innerHTML = '<div class="empty-state" style="padding:18px 10px">Chưa có nước đi nào. Hãy bắt đầu ván mới.</div>';
      qs('#move-count', view).textContent = '0 nước';
      return;
    }
    const moves = game.history_uci;
    const sans = game.history_san || [];
    const reviewMoves = state.review?.moves || [];
    const reviewByPly = new Map(reviewMoves.map((move) => [move.ply, move]));
    const rows = [];
    for (let index = 0; index < moves.length; index += 2) {
      const whiteIndex = index;
      const blackIndex = index + 1;
      const whiteReview = reviewByPly.get(whiteIndex);
      const blackReview = reviewByPly.get(blackIndex);
      const renderCell = (ply, review) => {
        if (ply >= moves.length) return '<span></span>';
        const san = sans[ply] || moves[ply];
        const active = state.review ? state.reviewPly === ply : state.selectedMoveIndex === ply;
        const badge = review ? badgeForClassification(review.classification) : null;
        const piece = pieceForSan(san);
        return `
          <button class="move-cell ${active ? 'active' : ''}" type="button" data-ply="${ply}">
            ${piece ? `<img src="/static/assets/pieces/${store.settings.pieceSet === 'neon' ? 'neon' : 'classic'}/${piece}.svg" alt="">` : ''}
            <span class="move-san">${esc(san)}</span>
            ${badge && badge.symbol ? `<span class="move-badge ${badge.cls}" title="${esc(review.classification_vi || review.classification)}">${esc(badge.symbol)}</span>` : ''}
          </button>
        `;
      };
      rows.push(`<div class="move-row"><span class="move-num">${Math.floor(index / 2) + 1}.</span>${renderCell(whiteIndex, whiteReview)}${renderCell(blackIndex, blackReview)}</div>`);
    }
    list.innerHTML = rows.join('');
    qs('#move-count', view).textContent = `${moves.length} nước`;
    qsa('[data-ply]', list).forEach((button) => {
      button.addEventListener('click', () => {
        const ply = Number(button.dataset.ply);
        if (state.review) {
          jumpReview(ply);
        } else {
          state.selectedMoveIndex = ply;
          state.reviewPly = ply;
          renderMoveList();
        }
      });
    });
    const active = list.querySelector('.move-cell.active');
    if (active) {
      // Scroll only the move-list container itself, never the whole page (fixes mobile jump on every move).
      const listRect = list.getBoundingClientRect();
      const actRect = active.getBoundingClientRect();
      if (actRect.top < listRect.top) {
        list.scrollTop += actRect.top - listRect.top;
      } else if (actRect.bottom > listRect.bottom) {
        list.scrollTop += actRect.bottom - listRect.bottom;
      }
    }
  }

  function pieceForSan(san) {
    if (!san) return '';
    if (san.startsWith('O-O')) return 'wK';
    const letter = san[0];
    if ('KQRBN'.includes(letter)) return `w${letter}`;
    return 'wP';
  }

  function updateClockDisplay() {
    const game = state.game;
    if (!game) return;
    let whiteMs = state.clockBase.white;
    let blackMs = state.clockBase.black;
    const ticking = !game.finished && game.status !== 'waiting' && (!game.stateless || (game.move_number || 0) >= 1);
    if (ticking) {
      const elapsed = Date.now() - state.clockBase.at;
      if (game.turn === 'white') whiteMs = Math.max(0, whiteMs - elapsed);
      else blackMs = Math.max(0, blackMs - elapsed);
    }
    setClockText(whiteMs, blackMs);
    if (game.stateless && !game.finished && (whiteMs <= 0 || blackMs <= 0) && (game.move_number || 0) >= 1 && !state.claimingTimeout) {
      state.claimingTimeout = true;
      claimOnlineTimeout().finally(() => { state.claimingTimeout = false; });
    }
  }

  function syncClockBase(game) {
    state.clockBase = {
      white: Number(game.white_time_ms) || 0,
      black: Number(game.black_time_ms) || 0,
      at: Date.now(),
    };
  }

  function updateBoardFromGame({ animate = true } = {}) {
    const game = state.game;
    if (!game || !state.board) return;
    const fen = game.fen;
    const legal = game.legal_moves || [];
    const lastMove = game.last_move || null;
    let isHumanTurn;
    if (game.stateless) {
      isHumanTurn = Boolean(game.viewer_color) && game.viewer_color === game.turn;
    } else {
      isHumanTurn = game.human_color === game.turn || !['bot', 'practice'].includes(game.mode);
    }
    const interactive = !game.finished && (isHumanTurn || game.mode === 'local');
    state.board.setPosition(fen, {
      legalMoves: interactive ? legal : [],
      lastMove,
      inCheck: Boolean(game.in_check),
      premove: state.premove,
      animate: store.settings.animationMode === 'off' ? false : animate,
    });
    state.board.setInteractive(interactive);
    const premoveAllowed = store.settings.premove !== false
      && ['bot', 'practice', 'online'].includes(game.mode)
      && (!game.stateless || Boolean(game.viewer_color))
      && !game.finished;
    state.board.setPremoveEnabled(premoveAllowed);
    state.board.options.humanColor = game.stateless ? (game.viewer_color || 'white') : game.human_color;
    state.board.options.autoPromote = Boolean(store.settings.autoPromote);
    state.lastFen = fen;
  }

  function applyGame(game, { animate = true, silent = false } = {}) {
    if (!game) return;
    const previous = state.game;
    state.game = game;
    state.premove = game.premove || null;
    syncClockBase(game);
    if (!state.board) {
      state.board = new BoardView(boardHost, {
        orientation: game.human_color === 'black' ? 'black' : 'white',
        pieceSet: store.settings.pieceSet,
        coords: store.settings.showCoordinates,
        premoveEnabled: ['bot', 'practice', 'online'].includes(game.mode) && !game.finished,
        onMove: handleBoardMove,
        onPremove: handlePremove,
        onSelect: () => {
          if (state.hint) {
            state.board.clearHint();
            state.hint = null;
            state.hintStage = 0;
          }
        },
      });
      state.board.options.humanColor = game.human_color;
    }
    if (previous && previous.fen !== game.fen) {
      playMoveSound(previous, game);
    }
    updateBoardFromGame({ animate });
    renderPlayerBars(game);
    renderMoveList();
    const opening = state.review?.opening_name;
    qs('#opening-name', view).textContent = opening
      || (game.status === 'waiting' ? `Room ${game.room_code || ''} · Waiting for opponent…` : game.finished ? (game.status === 'aborted' ? 'Match Aborted' : 'Match Finished') : (game.stateless ? (game.rated ? 'Ranked Match' : 'Casual Online Match') : 'Ván đang diễn ra'));

    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    const cheatPanel = qs('#admin-cheat-panel', view);
    if (cheatPanel) cheatPanel.hidden = !isAdminCheat;
    if (isAdminCheat && state.cheatPaused === undefined) state.cheatPaused = false;
    const cheatActive = isAdminCheat && !state.cheatPaused;
    const toggleBtn = qs('#btn-cheat-toggle', view);
    if (toggleBtn) {
      toggleBtn.textContent = `Cheat: ${state.cheatPaused ? 'OFF' : 'ON'}`;
      toggleBtn.classList.toggle('btn-primary', !state.cheatPaused);
    }
    const isMyTurn = game.stateless
      ? (Boolean(game.viewer_color) && game.viewer_color === game.turn)
      : (game.human_color === game.turn || !['bot', 'practice'].includes(game.mode));
    const fenChanged = !previous || previous.fen !== game.fen || state.cheatArrowsFen !== game.fen;
    if (isMyTurn && (!previous || previous.fen !== game.fen || !state.turnStartedAt)) {
      state.turnStartedAt = performance.now();
    }
    if (!cheatActive || game.finished || !isMyTurn) {
      if (!isAdminCheat) state.cheatEvalOn = false;
      state.cheatArrowsFen = null;
      state.board?.clearCheatArrows();
    } else if (fenChanged) {
      state.board?.clearCheatArrows();
    }

    const evalWrap = qs('#eval-bar-wrap', view);
    if (evalWrap) evalWrap.hidden = !(state.review || (cheatActive && state.cheatEvalOn));
    const evalLinesWrap = qs('#eval-lines-wrap', view);
    if (evalLinesWrap && !(state.review || (cheatActive && state.cheatEvalOn))) evalLinesWrap.hidden = true;
    // Only analyze during the admin's own turn so we never compete with the bot engine!
    if (cheatActive && isMyTurn && !silent && !game.finished && fenChanged) {
      if (state.cheatEvalOn) {
        updateEvalFromGame(game);
      } else {
        updateCheatOverlay(game);
      }
    }

    qs('#btn-takeback', view).hidden = Boolean(game.stateless);
    qs('#btn-takeback', view).disabled = game.finished || Boolean(game.stateless) || !['bot', 'practice', 'local'].includes(game.mode);
    qs('#btn-hint', view).hidden = Boolean(game.stateless);
    qs('#btn-hint', view).disabled = !game.hint_enabled || game.finished || Boolean(game.stateless);
    qs('#btn-abort-online', view).hidden = !(game.stateless && !game.finished && (game.move_number || 0) < 2 && game.viewer_color);
    qs('#btn-resign', view).disabled = game.finished || (game.stateless && !game.viewer_color);
    qs('#btn-draw', view).disabled = game.finished || (game.stateless && (!game.viewer_color || (game.move_number || 0) < 2));
    qs('#btn-report-online', view).hidden = !(game.stateless && store.user && game.viewer_color);
    qs('#btn-resume', view).hidden = !game.public_id || Boolean(game.stateless);
    if (game.finished && !state.gameEndShown) {
      state.gameEndShown = true;
      showGameOver(game);
    }
  }

  function playOwnMoveSound(move) {
    const board = state.board?.board;
    if (!board || !move?.from || !move?.to) return;
    const fromFile = 'abcdefgh'.indexOf(move.from[0]);
    const toFile = 'abcdefgh'.indexOf(move.to[0]);
    const fromIdx = (Number(move.from[1]) - 1) * 8 + fromFile;
    const toIdx = (Number(move.to[1]) - 1) * 8 + toFile;
    const piece = (board[fromIdx] || '').toLowerCase();
    const fileStep = Math.abs(fromFile - toFile);
    if (board[toIdx] || (piece === 'p' && fileStep > 0)) playSound('capture');
    else if (piece === 'k' && fileStep > 1) playSound('castle');
    else playSound('move');
    const game = state.game;
    if (game) state.soundedMove = `${game.id || game.public_id}:${(game.history_uci?.length || 0) + 1}`;
  }

  function playMoveSound(previous, game) {
    if (game.history_uci.length <= (previous.history_uci?.length || 0)) return;
    if (game.finished) return; // showGameOver plays the end or win sound.
    const alreadyPlayed = state.soundedMove === `${game.id || game.public_id}:${game.history_uci.length}`;
    if (game.in_check) {
      playSound('check');
      return;
    }
    if (alreadyPlayed) return;
    const san = game.history_san?.[game.history_san.length - 1] || game.last_move?.san || '';
    if (san.includes('x')) playSound('capture');
    else if (san.startsWith('O-O')) playSound('castle');
    else playSound('move');
  }

  function applyCheatArrowsFromResult(result) {
    if (!state.board) return;
    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    if (!isAdminCheat || state.cheatPaused) {
      state.board.clearCheatArrows();
      return;
    }
    const arrows = [];
    const lines = result.lines || [];
    const bookSet = new Set((result.book_moves || []).map((m) => String(m || '').toLowerCase()));
    const bestCp = lines[0]?.score_cp;
    const usedMoves = new Set();

    // Draw worst-to-best so the primary arrow sits cleanly on top.
    for (let i = Math.min(lines.length, 4) - 1; i >= 0; i -= 1) {
      const line = lines[i];
      const uci = String(line?.uci || '').toLowerCase();
      if (uci.length < 4) continue;
      const from = uci.slice(0, 2);
      const to = uci.slice(2, 4);
      const isBook = bookSet.has(uci);
      const cp = typeof line?.score_cp === 'number' ? line.score_cp : null;
      const gap = (typeof bestCp === 'number' && cp !== null) ? Math.abs(bestCp - cp) : 0;

      if (i === 0) {
        // #1 Best / optimal move -> green solid arrow (with subtle B badge if it's also a book move).
        usedMoves.add(uci);
        arrows.push({
          from,
          to,
          color: isBook ? '#c89f65' : '#2ea043',
          width: 2.9,
          opacity: 0.65,
          label: isBook ? 'B' : '',
          labelBg: '#c89f65',
        });
      } else if (isBook) {
        // Book move ("chuẩn sách giáo khoa") -> warm gold-brown arrow with "B" badge.
        usedMoves.add(uci);
        arrows.push({
          from,
          to,
          color: '#c89f65',
          width: 2.6,
          opacity: 0.62,
          label: 'B',
          labelBg: '#c89f65',
        });
      } else if (i === 1 && gap <= 150) {
        // #2 Second choice -> blue dashed arrow with "2" badge (only when reasonably close).
        usedMoves.add(uci);
        arrows.push({
          from,
          to,
          color: '#2f81f7',
          dashed: true,
          width: 2.5,
          opacity: 0.58,
          label: '2',
          labelBg: '#2f81f7',
        });
      } else if (i >= 2 && gap <= 90) {
        // #3, #4 Optional orange candidate arrows (only shown when genuinely close to #1).
        usedMoves.add(uci);
        arrows.push({
          from,
          to,
          color: '#e67e22',
          width: 2.3,
          opacity: 0.48,
          label: String(i + 1),
          labelBg: '#e67e22',
        });
      }
    }

    // Show any known book move not already in the top engine lines.
    for (const uci of bookSet) {
      if (usedMoves.has(uci) || uci.length < 4) continue;
      arrows.unshift({
        from: uci.slice(0, 2),
        to: uci.slice(2, 4),
        color: '#c89f65',
        width: 2.5,
        opacity: 0.58,
        label: 'B',
        labelBg: '#c89f65',
      });
    }

    state.cheatArrowsFen = state.game?.fen || null;
    state.board.setCheatArrows(arrows);
  }

  let cheatRequestSeq = 0;

  async function updateCheatOverlay(game) {
    if (!game || game.finished) return;
    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    if (!isAdminCheat || state.cheatPaused) {
      state.board?.clearCheatArrows();
      return;
    }
    const reqId = ++cheatRequestSeq;
    const targetFen = game.fen;
    // 1. Prefer Stockfish WASM running directly on the user's own CPU (Web Worker).
    // 2. Otherwise use full-strength server Stockfish (no skill cap, depth 16).
    try {
      let result;
      if (await isBrowserEngineAvailable()) {
        result = await analyzePositionWasm({ fen: targetFen, depth: 16, movetimeMs: 1500, multipv: 4 });
        const localBook = analyzePositionLocalCpu(targetFen, { depth: 1, multipv: 1 });
        result.defenses = localBook.defenses || [];
      } else {
        result = await post('/api/analysis/position', {
          fen: targetFen,
          moves_uci: game.history_uci || [],
          engine: 'stockfish',
          depth: 16,
          movetime_ms: 1500,
          multipv: 4,
        });
      }
      if (reqId !== cheatRequestSeq || state.game?.fen !== targetFen || state.cheatPaused) return;
      applyCheatArrowsFromResult(result);
    } catch (err) {
      console.warn('[admin_cheat_mode] Stockfish cheat analysis failed:', err);
      // Fallback to local CPU only if Stockfish is unreachable.
      if (reqId === cheatRequestSeq && state.game?.fen === targetFen && !state.cheatPaused) {
        try {
          applyCheatArrowsFromResult(analyzePositionLocalCpu(targetFen, { depth: 3, multipv: 4 }));
        } catch { /* noop */ }
      }
    }
  }

  let evalRequestSeq = 0;

  async function updateEvalFromGame(game) {
    if (!game || game.finished) return;
    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    if (game.stateless && game.eval_locked && !isAdminCheat) return;
    const reqId = ++evalRequestSeq;
    const targetFen = game.fen;
    const isBlackTurn = game.turn === 'black' || String(targetFen || '').split(/\s+/)[1] === 'b';
    try {
      const result = await post('/api/analysis/position', {
        fen: targetFen,
        moves_uci: game.history_uci || [],
        engine: isAdminCheat ? 'stockfish' : activeEngineFor('analysis'),
        depth: isAdminCheat ? 16 : 6,
        movetime_ms: isAdminCheat ? 1500 : 400,
        multipv: isAdminCheat ? 4 : 3,
      });
      if (reqId !== evalRequestSeq) return;
      // Convert engine score (side-to-move perspective) to White's perspective for the vertical bar.
      const rawCp = result.score_cp;
      const rawMate = result.mate_in;
      const whiteCp = rawCp !== null && rawCp !== undefined ? (isBlackTurn ? -Number(rawCp) : Number(rawCp)) : 0;
      const whiteMate = rawMate !== null && rawMate !== undefined ? (isBlackTurn ? -Number(rawMate) : Number(rawMate)) : null;
      updateEval(whiteCp, whiteMate);
      renderEvalLines(result);
      if (isAdminCheat && !state.cheatPaused) applyCheatArrowsFromResult(result);
    } catch {
      // Evaluation bar is best-effort; never block gameplay.
    }
  }

  function renderEvalLines(result) {
    const wrap = qs('#eval-lines-wrap', view);
    const lines = qs('#eval-lines', view);
    if (!wrap || !lines) return;
    if (!result?.lines?.length) {
      wrap.hidden = true;
      return;
    }
    wrap.hidden = false;
    lines.innerHTML = result.lines.map((line) => `
      <div class="eval-line">
        <span class="score">${esc(line.score_text || scoreText(line.score_cp, line.mate_in))}</span>
        <span class="pv">${esc(line.san || line.uci || '')} · ${esc((line.pv || []).slice(0, 5).join(' '))}</span>
      </div>
    `).join('');
  }

  async function handleBoardMove(move) {
    const game = state.game;
    if (!game) return;
    if (move.premove) {
      await handlePremove(move);
      return;
    }
    if (game.finished) return;
    if (game.stateless && store.settings.moveConfirm) {
      const ok = await confirmDialog('Confirm Move', `Play ${move.from} → ${move.to}?`, 'Play Move');
      if (!ok) {
        updateBoardFromGame({ animate: false });
        return;
      }
    }
    if (game.stateless) {
      const clientElapsedMs = state.turnStartedAt
        ? Math.max(0, Math.round(performance.now() - state.turnStartedAt))
        : null;
      playOwnMoveSound(move);
      state.board?.previewMove(move);
      state.board?.setInteractive(false);
      try {
        const res = await post(`/api/online/games/${game.id}/move`, {
          uci: move.uci,
          expected_move_number: game.move_number,
          client_elapsed_ms: clientElapsedMs,
        });
        const updated = res.game;
        state.selectedMoveIndex = updated.history_uci.length - 1;
        applyGame(updated, { animate: false });
      } catch (error) {
        if (error && error.status === 409) {
          const fresh = await api(`/api/online/games/${game.id}`).catch(() => null);
          if (fresh?.game) applyGame(fresh.game, { animate: false });
        } else {
          showError(error);
          updateBoardFromGame({ animate: false });
        }
      }
      return;
    }
    playOwnMoveSound(move);
    state.board?.previewMove(move);
    state.board?.setInteractive(game.mode === 'local');
    try {
      const updated = await post(`/api/games/${game.public_id}/move`, {
        uci: move.uci,
        bot_speed: store.settings.botSpeed || 'human',
        bot_think_ms: Math.round((Number(store.settings.botThinkSeconds) || 2.5) * 1000),
      });
      state.selectedMoveIndex = updated.history_uci.length - 1;
      applyGame(updated, { animate: false });
      if (state.premove) await tryPremove();
    } catch (error) {
      showError(error);
      if (state.board) state.board.setPosition(game.fen, {
        legalMoves: game.legal_moves || [],
        lastMove: game.last_move,
        inCheck: game.in_check,
        animate: false,
      });
    }
  }

  async function handlePremove(move) {
    const game = state.game;
    if (!game) return;
    state.premove = move.uci;
    if (state.board) state.board.premove = move.uci;
    if (game.stateless) {
      toast(`Premove queued: ${move.from} → ${move.to}`, 'info', 1600);
      return;
    }
    try {
      await post(`/api/games/${game.public_id}/premove`, { uci: move.uci });
      toast(`Đã đặt nước đi trước: ${move.from} → ${move.to}`, 'info', 1800);
    } catch (error) {
      showError(error);
    }
  }

  async function tryPremove() {
    const game = state.game;
    if (!game || !state.premove || game.finished) return;
    const premove = state.premove;
    state.premove = null;
    if (state.board) state.board.premove = null;
    const humanTurn = game.turn === game.human_color || !['bot', 'practice'].includes(game.mode);
    if (!humanTurn) return;
    const legal = game.legal_moves || [];
    const match = legal.find((move) => move.uci === premove || `${move.from}${move.to}` === premove);
    if (!match) {
      await post(`/api/games/${game.public_id}/premove`, { uci: null }).catch(() => {});
      return;
    }
    await handleBoardMove({ uci: match.uci, premove: false });
  }

  function connectSocket(publicId) {
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
      state.socket = null;
    }
    const socket = new WebSocket(wsUrl(`/ws/games/${publicId}`));
    state.socket = socket;
    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message.type === 'state' && message.game) {
          if (!state.game || message.game.history_uci?.length >= (state.game.history_uci?.length || 0)) {
            applyGame(message.game);
          }
        } else if (message.type === 'hint') {
          showHint(message.hint);
        } else if (message.type === 'error') {
          toast(message.message, 'error');
        }
      } catch (error) {
        console.error(error);
      }
    };
    socket.onclose = () => {
      if (state.socket === socket) state.socket = null;
    };
  }

  function connectOnlineSocket(gameId) {
    if (state.wsReconnectTimer) {
      window.clearTimeout(state.wsReconnectTimer);
      state.wsReconnectTimer = null;
    }
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
      state.socket = null;
    }
    const socket = new WebSocket(wsUrl(`/ws/online/games/${gameId}`));
    state.socket = socket;
    socket.onopen = async () => {
      state.wsBackoffMs = 1000;
      try {
        const fresh = await api(`/api/online/games/${gameId}`);
        if (fresh?.game) applyGame(fresh.game);
      } catch {
        // Poll timer continues recovery.
      }
    };
    socket.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.data && msg.event === 'game_state') {
          applyGame(msg.data);
          if (state.premove && !msg.data.finished && msg.data.turn === msg.data.viewer_color) {
            tryPremove();
          }
        }
      } catch (err) {
        console.error(err);
      }
    };
    socket.onclose = () => {
      if (state.socket === socket) state.socket = null;
      if (state.game && state.game.stateless && state.game.id === gameId && !state.game.finished) {
        const delay = state.wsBackoffMs;
        state.wsBackoffMs = Math.min(12000, state.wsBackoffMs * 2);
        state.wsReconnectTimer = window.setTimeout(() => connectOnlineSocket(gameId), delay);
      }
    };
  }

  async function pollGame() {
    const game = state.game;
    if (!game || game.finished) return;
    if (game.stateless) {
      try {
        const res = store.user && game.viewer_color
          ? await post(`/api/online/games/${game.id}/heartbeat`, { connected: true })
          : await api(`/api/online/games/${game.id}`);
        const updated = res.game;
        if (!updated) return;
        if (updated.finished || updated.status !== game.status || updated.move_number !== game.move_number || updated.draw_offer_by !== game.draw_offer_by) {
          applyGame(updated);
          if (state.premove && !updated.finished && updated.turn === updated.viewer_color) {
            await tryPremove();
          }
        } else {
          state.game = updated;
          syncClockBase(updated);
          renderOnlineBanners(updated);
          updateClockDisplay();
        }
        await loadChatMessages();
      } catch {
        // Silent backoff; next heartbeat or WS reconnect recovers state from DB.
      }
      return;
    }
    try {
      const updated = await post(`/api/games/${game.public_id}/sync`, {});
      if (updated.finished) {
        applyGame(updated);
      } else {
        state.game = updated;
        syncClockBase(updated);
        if (updated.fen !== state.lastFen) applyGame(updated);
        updateClockDisplay();
      }
    } catch {
      // Silent retry on next tick.
    }
  }

  function startTimers() {
    stopTimers();
    state.tickTimer = window.setInterval(updateClockDisplay, 100);
    state.pollTimer = window.setInterval(pollGame, 1500);
  }

  function stopTimers() {
    if (state.tickTimer) window.clearInterval(state.tickTimer);
    if (state.pollTimer) window.clearInterval(state.pollTimer);
    state.tickTimer = null;
    state.pollTimer = null;
  }

  function renderChat() {
    const panel = qs('#chat-panel', view);
    const list = qs('#chat-messages', view);
    const count = qs('#chat-count', view);
    const input = qs('#chat-input', view);
    const sendBtn = qs('#chat-send', view);
    const game = state.game;
    if (!panel || !list) return;
    const isOnline = Boolean(game && game.stateless && game.id);
    panel.hidden = !isOnline;
    if (!isOnline) return;
    const canSend = Boolean(store.user && (game.viewer_color || ['admin', 'moderator'].includes(store.user.role)));
    if (input) {
      input.disabled = !canSend;
      input.placeholder = canSend ? 'Nhắn tin với đối thủ…' : 'Chỉ người chơi trong trận mới gửi được';
    }
    if (sendBtn) sendBtn.disabled = !canSend;
    if (count) count.textContent = `${state.chatMessages.length} tin`;
    if (!state.chatMessages.length) {
      list.innerHTML = '<div class="chat-empty">Chưa có tin nhắn nào. Hãy gửi lời chào!</div>';
      return;
    }
    const myUid = store.user ? Number(store.user.id) : null;
    list.innerHTML = state.chatMessages.map((msg) => {
      const mine = myUid !== null && msg.user_id !== null && Number(msg.user_id) === myUid;
      const dt = new Date((Number(msg.created_at) || 0) * 1000);
      const hhmm = Number.isNaN(dt.getTime()) ? '' : dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      return `
        <div class="chat-msg ${mine ? 'mine' : ''}">
          <div class="chat-msg-head">
            <strong>${esc(msg.sender_name || 'Player')}</strong>
            <small>${esc(hhmm)}</small>
          </div>
          <div>${esc(msg.body || '')}</div>
        </div>
      `;
    }).join('');
    list.scrollTop = list.scrollHeight;
  }

  async function loadChatMessages({ reset = false } = {}) {
    const game = state.game;
    if (!game || !game.stateless || !game.id) {
      renderChat();
      return;
    }
    if (reset || state.chatGameId !== game.id) {
      state.chatGameId = game.id;
      state.chatMessages = [];
      state.chatLastId = 0;
    }
    try {
      const res = await api(`/api/online/games/${game.id}/chat?after_id=${state.chatLastId}`);
      const incoming = res?.messages || [];
      if (incoming.length) {
        const seen = new Set(state.chatMessages.map((m) => m.id));
        for (const msg of incoming) {
          if (!seen.has(msg.id)) {
            state.chatMessages.push(msg);
            seen.add(msg.id);
          }
          if (Number(msg.id) > state.chatLastId) state.chatLastId = Number(msg.id);
        }
        if (state.chatMessages.length > 200) {
          state.chatMessages = state.chatMessages.slice(-200);
        }
      }
      renderChat();
    } catch {
      renderChat();
    }
  }

  async function sendChatMessage(event) {
    event.preventDefault();
    const game = state.game;
    const input = qs('#chat-input', view);
    if (!game || !game.stateless || !game.id || !input) return;
    const body = input.value.trim();
    if (!body) return;
    const sendBtn = qs('#chat-send', view);
    if (sendBtn) sendBtn.disabled = true;
    try {
      const res = await post(`/api/online/games/${game.id}/chat`, { body });
      input.value = '';
      if (res?.message) {
        const msg = res.message;
        if (!state.chatMessages.some((m) => m.id === msg.id)) {
          state.chatMessages.push(msg);
        }
        if (Number(msg.id) > state.chatLastId) state.chatLastId = Number(msg.id);
        renderChat();
      }
    } catch (error) {
      showError(error);
    } finally {
      if (sendBtn) sendBtn.disabled = false;
      input.focus();
    }
  }

  function showGameOver(game) {
    state.board?.cancelDrag();
    const myColor = game.stateless ? (game.viewer_color || 'white') : (game.human_color || 'white');
    const aborted = game.status === 'aborted' || game.result === '*';
    const won = !aborted && ((game.result === '1-0' && myColor === 'white')
      || (game.result === '0-1' && myColor === 'black'));
    const draw = !aborted && game.result === '1/2-1/2';
    const title = aborted ? 'Match Aborted' : draw ? 'Draw!' : won ? 'Victory!' : 'Game Over';
    const reasonMap = {
      checkmate: 'Checkmate',
      timeout: 'Time expired',
      abandonment: 'Opponent abandoned match',
      afk: 'Opponent AFK timeout',
      no_show: 'Aborted (no first move within timer)',
      abort: 'Aborted before move 2',
      admin_cancelled: 'Cancelled by moderator',
      resignation: 'Resignation',
      agreement: 'Draw by agreement',
      draw_agreement: 'Draw by agreement',
      stalemate: 'Stalemate',
      insufficient_material: 'Insufficient material',
      fifty_move: '50-move rule',
      fifty_move_rule: '50-move rule',
      threefold_repetition: 'Threefold repetition',
      claim: 'Valid draw claim',
    };
    const reason = reasonMap[game.result_reason] || game.result_reason || 'Match ended';
    if (!aborted && !draw && won) confetti(90);
    // Local games have two players on one screen, so any decisive result is a win.
    const celebrate = !aborted && !draw && (won || game.mode === 'local');
    if (celebrate && store.settings.winSound !== false) {
      playSound('win');
    } else if (!aborted && !draw && !won) {
      playSound('lose');
    } else {
      playSound('end');
    }

    let ratingHtml = '';
    const myUid = store.user ? String(store.user.id) : null;
    const myDeltaObj = (game.stateless && myUid && game.rating_changes) ? game.rating_changes[myUid] : null;
    if (game.stateless && game.rated) {
      if (aborted || !myDeltaObj) {
        ratingHtml = `<div style="margin-top:12px"><span class="rating-delta-pill zero">Rating Unchanged (+0)</span></div>`;
      } else {
        const d = Number(myDeltaObj.delta || 0);
        const cls = d > 0 ? 'pos' : d < 0 ? 'neg' : 'zero';
        const sign = d > 0 ? `+${d}` : String(d);
        ratingHtml = `
          <div style="margin-top:14px;display:flex;flex-direction:column;align-items:center;gap:6px">
            <span class="rating-delta-pill ${cls}">${sign}</span>
            <div class="mono" style="font-size:16px">
              <span id="anim-rating-val">${myDeltaObj.old_rating}</span>
              ${myDeltaObj.rank ? rankBadgeHtml(myDeltaObj.rank) : ''}
            </div>
          </div>
        `;
        refreshSession();
      }
    }

    openModal({
      title,
      width: 470,
      body: `
        <div style="text-align:center;padding:10px 0">
          <div style="font-size:42px;margin-bottom:8px">${aborted ? '⏱' : draw ? '½' : won ? '🏆' : '♟'}</div>
          <h3 style="font-size:22px;margin-bottom:5px">${esc(title)}</h3>
          <p class="muted">${esc(reason)} ${aborted ? '' : `· ${esc(game.result)}`}</p>
          ${ratingHtml}
        </div>
      `,
      footer: `
        <button class="btn" type="button" data-modal-close>Close</button>
        ${(game.history_uci?.length || 0) > 0 ? '<button class="btn btn-primary" type="button" id="btn-game-review">Game Review</button>' : ''}
        ${game.stateless ? '<button class="btn btn-primary" type="button" id="btn-mm-again">⚡ Auto-Match Again</button>' : '<button class="btn" type="button" id="btn-new-again">New Game</button>'}
      `,
    });
    const root = document.getElementById('modal-root');
    if (myDeltaObj) {
      const el = root.querySelector('#anim-rating-val');
      if (el) {
        const from = Number(myDeltaObj.old_rating);
        const to = Number(myDeltaObj.new_rating);
        const start = performance.now();
        const dur = 650;
        const step = (now) => {
          const t = Math.min(1, (now - start) / dur);
          el.textContent = String(Math.round(from + (to - from) * (1 - (1 - t) ** 3)));
          if (t < 1) window.requestAnimationFrame(step);
        };
        window.requestAnimationFrame(step);
      }
    }
    root.querySelector('#btn-game-review')?.addEventListener('click', () => {
      closeModal();
      runReview();
    });
    root.querySelector('#btn-new-again')?.addEventListener('click', () => {
      closeModal();
      openNewGameDialog();
    });
    root.querySelector('#btn-mm-again')?.addEventListener('click', () => {
      closeModal();
      startAutoMatch();
    });
  }

  function showHint(hint) {
    if (!hint) return;
    state.hint = hint;
    const engine = hint.engine_label || engineLabel(hint.engine);
    const top = (hint.top_moves || []).slice(0, 3).map((item) => `
      <div class="eval-line">
        <span class="score">${esc(item.score_text || scoreText(item.score, null))}</span>
        <span class="pv">${esc(item.san)}${item.capture ? ' · ăn quân' : ''}${item.check ? ' · chiếu' : ''}${item.defense ? ' · bảo vệ' : ''}${item.threat ? ' · đe dọa' : ''}</span>
      </div>
    `).join('');
    showHintBox(`
      <strong>Gợi ý từ ${esc(engine)}</strong>
      <div>${esc(hint.explanation || `Nước tốt nhất: ${hint.san || ''}`)}</div>
      <div class="eval-lines" style="margin-top:8px">${top}</div>
    `);
    if (state.board) {
      if (state.hintStage === 1 && hint.from) {
        state.board.setHint({ from: hint.from, to: null });
        toast(`Gợi ý: chọn quân ở ô ${hint.from}. Nhấn H lần nữa để xem ô đích.`, 'info', 3200);
      } else {
        state.board.setHint({ from: hint.from, to: hint.to });
      }
    }
    if (hint.fallback_message) toast(hint.fallback_message, 'info', 5000);
  }

  async function requestHint() {
    const game = state.game;
    if (!game || game.finished) return;
    if (!game.hint_enabled) {
      toast('Gợi ý bị khóa trong ván đấu với người.', 'error');
      return;
    }
    const humanTurn = game.turn === game.human_color || game.mode === 'local';
    if (!humanTurn) {
      toast('Hãy chờ máy đi xong.', 'info');
      return;
    }
    if (state.hintStage === 0) {
      try {
        const hint = await post(`/api/games/${game.public_id}/hint`, {});
        state.hintStage = 1;
        showHint(hint);
        if (state.board && hint.from) state.board.setHint({ from: hint.from, to: null });
      } catch (error) {
        showError(error);
      }
    } else if (state.hintStage === 1) {
      state.hintStage = 2;
      if (state.board && state.hint) {
        state.board.setHint({ from: state.hint.from, to: state.hint.to });
        toast(`Nước gợi ý: ${state.hint.from} → ${state.hint.to} (${state.hint.san}).`, 'success', 3000);
      }
    } else {
      state.hintStage = 0;
      state.hint = null;
      state.board?.clearHint();
      hideHintBox();
    }
  }

  function openNewGameDialog() {
    state.board?.cancelDrag();
    const bots = window.__NEON_BOTS__ || [];
    const timeControls = window.__NEON_TIME_CONTROLS__ || {
      bullet: { label: 'Bullet · 1+0' },
      blitz: { label: 'Blitz · 3+2' },
      rapid: { label: 'Rapid · 10+5' },
      daily: { label: 'Daily · 24h' },
    };
    const variants = window.__NEON_VARIANTS__ || [
      { id: 'standard', label: 'Cờ vua tiêu chuẩn' },
      { id: 'chess960', label: 'Chess960' },
      { id: 'solo', label: 'Solo-style' },
      { id: 'king-of-the-hill', label: 'King of the Hill' },
    ];
    const stockfishDisabled = !store.stockfishAvailable;
    const botOptions = (bots.length ? bots : [{ level: 3, name: 'Tượng Bình', elo: 1000, style: 'Tấn công cánh' }])
      .map((bot) => `<option value="${bot.level}" ${bot.level === 3 ? 'selected' : ''}>${esc(bot.name)} · Elo ${bot.elo} · ${esc(bot.style)}</option>`)
      .join('');
    openModal({
      title: 'Ván mới',
      width: 680,
      body: `
        <div class="field">
          <label>Chơi với</label>
          <div class="choice-grid" id="opponent-choices">
            <button class="choice-card active" type="button" data-mode="bot"><strong>Máy</strong><small>Đấu với bot theo cấp độ</small></button>
            <button class="choice-card" type="button" data-mode="friend"><strong>Bạn bè</strong><small>Hai người trên cùng thiết bị</small></button>
            <button class="choice-card" type="button" data-mode="online"><strong>Phòng LAN / trực tuyến</strong><small>Tạo hoặc vào phòng bằng mã</small></button>
          </div>
        </div>
        <div class="field" id="bot-field">
          <label for="new-bot-level">Cấp độ bot</label>
          <select class="select" id="new-bot-level">${botOptions}</select>
        </div>
        <div class="field" id="room-field" hidden>
          <label for="new-room-code">Mã phòng (để trống để tạo phòng mới)</label>
          <input class="input" id="new-room-code" placeholder="Ví dụ: A1B2C3" maxlength="8" autocomplete="off">
        </div>
        <div class="field">
          <label>Engine đối thủ (áp dụng cho ván với máy, gợi ý và phân tích)</label>
          <select class="select" id="new-engine">${engineOptionsHtml(store.defaultEngine)}</select>
          ${stockfishDisabled ? `<div class="engine-warning">${esc(stockfishMessage())} Đang dùng Mô hình gốc.</div>` : ''}
        </div>
        <div class="grid two">
          <div class="field">
            <label for="new-time">Thể thức thời gian</label>
            <select class="select" id="new-time">
              ${Object.entries(timeControls).map(([key, item]) => `<option value="${key}" ${key === 'rapid' ? 'selected' : ''}>${esc(item.label)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label for="new-color">Màu quân</label>
            <select class="select" id="new-color">
              <option value="white" selected>Trắng</option>
              <option value="black">Đen</option>
              <option value="random">Ngẫu nhiên</option>
            </select>
          </div>
        </div>
        <div class="grid two">
          <div class="field">
            <label for="new-variant">Biến thể</label>
            <select class="select" id="new-variant">
              ${variants.map((item) => `<option value="${esc(item.id)}">${esc(item.label)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label for="new-rated">Xếp hạng</label>
            <select class="select" id="new-rated" ${store.user ? '' : 'disabled'}>
              <option value="0">Không xếp hạng</option>
              <option value="1" ${store.user ? '' : 'disabled'}>Có xếp hạng (${store.user ? 'đã đăng nhập' : 'cần đăng nhập'})</option>
            </select>
          </div>
        </div>
        <div class="engine-warning" id="new-engine-note" hidden></div>
      `,
      footer: `
        <button class="btn" type="button" data-modal-close>Hủy</button>
        <button class="btn btn-primary" type="button" id="btn-start-game">Bắt đầu</button>
      `,
    });
    const root = document.getElementById('modal-root');
    let mode = 'bot';
    qsa('[data-mode]', root).forEach((button) => {
      button.addEventListener('click', () => {
        mode = button.dataset.mode;
        qsa('[data-mode]', root).forEach((item) => item.classList.toggle('active', item === button));
        qs('#bot-field', root).hidden = mode !== 'bot';
        qs('#room-field', root).hidden = mode !== 'online';
      });
    });
    root.querySelector('#btn-start-game')?.addEventListener('click', async () => {
      const engine = qs('#new-engine', root).value;
      const color = qs('#new-color', root).value;
      const timeControl = qs('#new-time', root).value;
      const variant = qs('#new-variant', root).value;
      const rated = qs('#new-rated', root).value === '1';
      const botLevel = Number(qs('#new-bot-level', root).value || 3);
      const roomCode = qs('#new-room-code', root).value.trim().toUpperCase();
      const startButton = root.querySelector('#btn-start-game');
      if (startButton) startButton.disabled = true;
      try {
        if (mode === 'online') {
          if (!store.user || store.user.is_guest) {
            closeModal();
            toast('Please sign in or create an account to create or join rooms.', 'info');
            navigate('login');
            return;
          }
          if (roomCode) {
            const joined = await post(`/api/rooms/${encodeURIComponent(roomCode)}/join`, {});
            closeModal();
            await loadGame(joined.game);
          } else {
            const created = await post('/api/rooms', { color, time_control: timeControl, rated });
            closeModal();
            await loadGame(created.game);
            showRoomCode(created.room.code);
          }
          return;
        }
        const payload = {
          mode: mode === 'friend' ? 'friend' : 'bot',
          engine,
          color: mode === 'friend' ? 'white' : color,
          time_control: timeControl,
          variant,
          rated,
          bot_level: botLevel,
          bot_speed: store.settings.botSpeed || 'human',
          bot_think_ms: Math.round((Number(store.settings.botThinkSeconds) || 2.5) * 1000),
        };
        const created = await post('/api/games', payload);
        closeModal();
        await loadGame(created);
        if (created.engine_message) toast(created.engine_message, 'info', 5000);
      } catch (error) {
        showError(error);
        if (startButton) startButton.disabled = false;
      }
    });
  }

  function showRoomCode(code) {
    showHintBox(`
      <strong>Mã phòng trực tuyến</strong>
      <div>Chia sẻ mã <b class="mono">${esc(code)}</b> để bạn bè vào cùng ván.</div>
    `);
  }

  function connectRoomSocket(code, token) {
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    const socket = new WebSocket(wsUrl(`/ws/rooms/${encodeURIComponent(code)}?token=${encodeURIComponent(token)}`));
    state.socket = socket;
    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message.type === 'room' && message.game) applyGame(message.game);
        if (message.type === 'state' && message.game) applyGame(message.game);
        if (message.type === 'error') toast(message.message, 'error');
      } catch (error) {
        console.error(error);
      }
    };
  }

  async function loadGame(game) {
    state.game = null;
    state.selectedMoveIndex = (game.history_uci?.length || 1) - 1;
    state.gameEndShown = Boolean(game.finished);
    state.review = null;
    state.reviewPly = -1;
    qs('#review-panel', view).hidden = true;
    qs('#eval-lines-wrap', view).hidden = true;
    hideHintBox();
    if (state.board) {
      state.board.destroy();
      state.board = null;
    }
    const orientColor = game.stateless ? (game.viewer_color || 'white') : game.human_color;
    game.human_color = orientColor || 'white';
    applyGame(game, { animate: false });
    if (game.stateless) {
      loadChatMessages({ reset: true });
      connectOnlineSocket(game.id);
    } else {
      state.chatGameId = null;
      state.chatMessages = [];
      state.chatLastId = 0;
      renderChat();
      rememberGame(game);
      connectSocket(game.public_id);
    }
    startTimers();
  }

  async function loadOnlineGameById(onlineId) {
    const res = await api(`/api/online/games/${encodeURIComponent(onlineId)}`);
    if (res?.game) await loadGame(res.game);
  }

  function stopMatchmakingPoll() {
    if (state.mmTimer) {
      window.clearInterval(state.mmTimer);
      state.mmTimer = null;
    }
  }

  async function cancelAutoMatch({ silent = false } = {}) {
    stopMatchmakingPoll();
    try {
      await post('/api/online/matchmaking/cancel', {});
      if (!silent) toast('Matchmaking search cancelled.', 'info', 1800);
    } catch {
      // Safe even if already idle.
    }
  }

  function showMatchFoundSplash(matchPayload) {
    const opp = matchPayload.opponent || {};
    const game = matchPayload.game;
    const myColor = matchPayload.color || game?.viewer_color || 'white';
    const exp = game?.expected_rating?.[myColor];
    playSound('castle');
    openModal({
      title: '⚡ Match Found!',
      width: 440,
      body: `
        <div style="text-align:center;padding:8px 0">
          <p class="small mono" style="color:var(--accent)">${game?.rated ? 'RANKED MATCH' : 'CASUAL MATCH'} · ${esc(game?.time_control || 'rapid')}</p>
          <h3 style="font-size:22px;margin:8px 0">${esc(opp.name || 'Opponent')} · ${opp.rating ?? 1200}</h3>
          <div>${opp.rank ? rankBadgeHtml(opp.rank) : ''}</div>
          <p class="muted" style="margin-top:10px">You play <strong>${myColor.toUpperCase()}</strong></p>
          ${exp ? `<p class="small mono" style="margin-top:6px">Expected: Win +${exp.win} · Draw ${exp.draw >= 0 ? `+${exp.draw}` : exp.draw} · Loss ${exp.loss}</p>` : ''}
        </div>
      `,
      footer: '<button class="btn btn-primary" type="button" data-modal-close>Enter Board</button>',
    });
    window.setTimeout(() => closeModal(), 2000);
  }

  async function startAutoMatch() {
    const tc = qs('#mm-tc', view)?.value || 'rapid';
    const ranked = Boolean(state.mmRanked);

    if (!store.user || store.user.is_guest) {
      toast('Please sign in or create an account to play online.', 'info');
      navigate('login');
      return;
    }

    saveSettings({ autoMatchTimeControl: tc, autoMatchRanked: ranked });
    stopMatchmakingPoll();

    let initial;
    try {
      initial = await post('/api/online/matchmaking/join', { time_control: tc, ranked });
    } catch (err) {
      showError(err);
      return;
    }

    if (initial.status === 'matched' && initial.game) {
      await loadGame(initial.game);
      showMatchFoundSplash(initial);
      return;
    }

    let cancelled = false;
    openModal({
      title: ranked ? 'Searching Ranked Match…' : 'Searching Casual Match…',
      width: 450,
      onClose: () => {
        if (!cancelled && state.mmTimer) {
          cancelled = true;
          cancelAutoMatch({ silent: true });
        }
      },
      body: `
        <div id="mm-modal-status" class="stack" style="text-align:center;padding:8px 0">
          <div style="font-size:30px">⚡</div>
          <div><strong id="mm-elapsed" class="mono" style="font-size:24px;color:var(--accent)">0s</strong></div>
          <p class="small muted" id="mm-meta">Time control: ${esc(tc)} · Window ±${initial.rating_window || 100}</p>
          <p class="small faint" id="mm-counts">Players searching: ${initial.searching_count || 1} · Est. wait ~${initial.estimated_wait_seconds || 10}s</p>
          <div id="mm-bot-offer" hidden style="margin-top:8px">
            <button class="btn btn-sm btn-blue" type="button" id="btn-mm-play-bot">🤖 Play a Bot Instead</button>
          </div>
        </div>
      `,
      footer: '<button class="btn btn-danger" type="button" id="btn-mm-cancel">Cancel Search</button>',
    });

    const root = document.getElementById('modal-root');
    root.querySelector('#btn-mm-cancel')?.addEventListener('click', async () => {
      cancelled = true;
      await cancelAutoMatch();
      closeModal();
    });

    state.mmTimer = window.setInterval(async () => {
      try {
        const snap = await post('/api/online/matchmaking/poll', {});
        if (snap.status === 'matched' && snap.game) {
          cancelled = true;
          stopMatchmakingPoll();
          closeModal();
          await loadGame(snap.game);
          showMatchFoundSplash(snap);
          return;
        }
        if (snap.status !== 'searching') {
          cancelled = true;
          stopMatchmakingPoll();
          closeModal();
          return;
        }
        const el = qs('#mm-elapsed', root);
        if (el) el.textContent = `${snap.elapsed_seconds || 0}s`;
        const meta = qs('#mm-meta', root);
        if (meta) meta.textContent = `${snap.ranked ? 'Ranked' : 'Casual'} · ${snap.time_control} · Rating ${snap.rating} (±${snap.rating_window})`;
        const cnt = qs('#mm-counts', root);
        if (cnt) cnt.textContent = `Players searching: ${snap.searching_count || 1} · Est. wait ~${snap.estimated_wait_seconds || 10}s`;
        const offerWrap = qs('#mm-bot-offer', root);
        if (offerWrap && snap.offer_bot && offerWrap.hidden) {
          offerWrap.hidden = false;
          qs('#btn-mm-play-bot', offerWrap)?.addEventListener('click', async () => {
            cancelled = true;
            await cancelAutoMatch({ silent: true });
            closeModal();
            const botTc = tc === 'any' ? 'rapid' : (['bullet', 'blitz', 'rapid', 'daily'].includes(tc) ? tc : 'rapid');
            const created = await post('/api/games', {
              mode: 'bot',
              engine: activeEngineFor('game'),
              color: 'random',
              time_control: botTc,
              variant: 'standard',
              rated: false,
              bot_level: 3,
            });
            await loadGame(created);
          });
        }
      } catch {
        // Keep polling across transient network hiccups.
      }
    }, initial.poll_interval_ms || 1500);
  }

  async function claimOnlineTimeout() {
    const game = state.game;
    if (!game || !game.stateless) return;
    try {
      const res = await post(`/api/online/games/${game.id}/claim-timeout`, {});
      if (res?.game) applyGame(res.game);
    } catch (err) {
      showError(err);
    }
  }

  async function sendOnlineDraw(action) {
    const game = state.game;
    if (!game || !game.stateless) return;
    try {
      const res = await post(`/api/online/games/${game.id}/draw`, { action });
      if (res?.game) applyGame(res.game);
    } catch (err) {
      showError(err);
    }
  }

  async function abortOnlineGame() {
    const game = state.game;
    if (!game || !game.stateless) return;
    const ok = await confirmDialog('Abort Match', 'Abort this game before move 2 with no rating change?', 'Abort');
    if (!ok) return;
    try {
      const res = await post(`/api/online/games/${game.id}/abort`, {});
      if (res?.game) applyGame(res.game);
    } catch (err) {
      showError(err);
    }
  }

  async function reportOnlineOpponent() {
    const game = state.game;
    if (!game || !game.stateless) return;
    const oppId = game.viewer_color === 'white' ? game.black_id : game.white_id;
    if (!oppId) return;
    openModal({
      title: 'Report Opponent',
      width: 440,
      body: `
        <div class="field">
          <label>Category</label>
          <select class="select" id="rep-cat">
            <option value="fair_play">Engine / Fair-Play Suspicion</option>
            <option value="stall">Clock Stalling / AFK</option>
            <option value="abuse">Unsportsmanlike Conduct</option>
          </select>
        </div>
        <div class="field">
          <label>Details</label>
          <textarea class="textarea" id="rep-details" placeholder="Optional context for moderators…"></textarea>
        </div>
      `,
      footer: '<button class="btn" type="button" data-modal-close>Cancel</button><button class="btn btn-primary" type="button" id="btn-rep-send">Submit Report</button>',
    });
    const root = document.getElementById('modal-root');
    root.querySelector('#btn-rep-send')?.addEventListener('click', async () => {
      try {
        await post('/api/online/reports', {
          target_user_id: oppId,
          game_id: game.id,
          category: qs('#rep-cat', root).value,
          details: qs('#rep-details', root).value.trim(),
        });
        closeModal();
        toast('Report submitted for moderator review.', 'success');
      } catch (err) {
        showError(err);
      }
    });
  }

  async function loadResumeGame() {
    const gameId = window.localStorage.getItem('neon_chess:lastGame');
    if (!gameId) return;
    try {
      const game = await api(`/api/games/${encodeURIComponent(gameId)}`);
      if (game && !game.finished) {
        await loadGame(game);
        qs('#btn-resume', view).hidden = true;
      }
    } catch {
      window.localStorage.removeItem('neon_chess:lastGame');
    }
  }

  function rememberGame(game) {
    if (game?.public_id) window.localStorage.setItem('neon_chess:lastGame', game.public_id);
  }

  async function takeback() {
    const game = state.game;
    if (!game) return;
    try {
      const updated = await post(`/api/games/${game.public_id}/takeback`, {});
      applyGame(updated);
      toast('Đã hoàn lại nước đi.', 'info');
    } catch (error) {
      showError(error);
    }
  }

  async function drawAction() {
    const game = state.game;
    if (!game) return;
    if (game.stateless) {
      if (game.draw_available) {
        await sendOnlineDraw('claim');
        return;
      }
      if (game.draw_offer_by && game.draw_offer_by !== game.viewer_color) {
        const accept = await confirmDialog('Draw Offer', 'Your opponent offered a draw. Accept?', 'Accept Draw');
        await sendOnlineDraw(accept ? 'accept' : 'decline');
        return;
      }
      const confirmed = await confirmDialog('Offer Draw', 'Send a draw offer to your opponent?', 'Offer Draw');
      if (confirmed) {
        await sendOnlineDraw('offer');
        toast('Draw offer sent.', 'info');
      }
      return;
    }
    if (game.pending_draw_offer) {
      const accept = await confirmDialog('Đề nghị hòa', 'Đối thủ đã đề nghị hòa. Bạn có đồng ý không?', 'Đồng ý hòa');
      try {
        const updated = await post(`/api/games/${game.public_id}/draw`, { action: accept ? 'accept' : 'decline' });
        applyGame(updated);
      } catch (error) {
        showError(error);
      }
      return;
    }
    const confirmed = await confirmDialog('Đề nghị hòa', 'Gửi đề nghị hòa tới đối thủ?', 'Gửi đề nghị');
    if (!confirmed) return;
    try {
      const updated = await post(`/api/games/${game.public_id}/draw`, { action: 'offer' });
      applyGame(updated);
      toast(updated.finished ? 'Ván đấu kết thúc hòa.' : 'Đã gửi đề nghị hòa.', 'info');
    } catch (error) {
      showError(error);
    }
  }

  async function resign() {
    const game = state.game;
    if (!game) return;
    const confirmed = await confirmDialog('Resign', 'Are you sure you want to resign this game?', 'Resign');
    if (!confirmed) return;
    if (game.stateless) {
      try {
        const res = await post(`/api/online/games/${game.id}/resign`, {});
        if (res?.game) applyGame(res.game);
      } catch (err) {
        showError(err);
      }
      return;
    }
    try {
      const updated = await post(`/api/games/${game.public_id}/resign`, {});
      applyGame(updated);
    } catch (error) {
      showError(error);
    }
  }

  // ---------------- Game Review ----------------
  async function runReview() {
    const game = state.game;
    if (!game || !game.history_uci?.length) {
      toast('Chưa có nước đi để xem lại.', 'info');
      return;
    }
    const engine = activeEngineFor('review');
    toast(`Đang phân tích ván đấu bằng ${engineLabel(engine)}…`, 'info', 2600);
    qs('#review-panel', view).hidden = false;
    const evalWrapOnReview = qs('#eval-bar-wrap', view);
    if (evalWrapOnReview) evalWrapOnReview.hidden = false;
    qs('#review-coach', view).innerHTML = '<strong>Đang phân tích</strong><div>Vui lòng chờ trong giây lát…</div>';
    try {
      const review = await post('/api/analysis/review', {
        start_fen: game.fen_start,
        moves_uci: game.history_uci,
        engine,
        depth: 5,
        movetime_ms: 180,
      });
      state.review = review;
      state.reviewPly = -1;
      renderReview();
      renderMoveList();
      toast(`Phân tích xong bằng ${review.engine_label}.`, 'success');
    } catch (error) {
      showError(error);
    }
  }

  function renderReview() {
    const review = state.review;
    if (!review) return;
    qs('#review-panel', view).hidden = false;
    const evalWrapOnReview = qs('#eval-bar-wrap', view);
    if (evalWrapOnReview) evalWrapOnReview.hidden = false;
    qs('#review-engine', view).textContent = review.engine_label || engineLabel(review.engine);
    qs('#review-summary', view).innerHTML = `
      <div class="accuracy-box white"><strong>${Number(review.white_accuracy || 0).toFixed(1)}%</strong><small>Độ chính xác Trắng</small></div>
      <div class="accuracy-box black"><strong>${Number(review.black_accuracy || 0).toFixed(1)}%</strong><small>Độ chính xác Đen</small></div>
    `;
    const moments = (review.moves || []).filter((move) => ['Blunder', 'Mistake', 'Miss', 'Inaccuracy', 'Brilliant', 'Great'].includes(move.classification));
    const momentsEl = qs('#review-moments', view);
    momentsEl.innerHTML = moments.length ? moments.map((move) => {
      const badge = badgeForClassification(move.classification);
      return `<button class="moment-item" type="button" data-moment-ply="${move.ply}">
        <span class="move-badge ${badge.cls}">${esc(badge.symbol)}</span>
        <strong>${move.move_number}${move.color === 'white' ? '.' : '...'} ${esc(move.san)}</strong>
        <small>${esc(move.classification_vi || move.classification)}</small>
      </button>`;
    }).join('') : '<div class="small faint">Không có khoảnh khắc đáng chú ý.</div>';
    qsa('[data-moment-ply]', momentsEl).forEach((button) => {
      button.addEventListener('click', () => jumpReview(Number(button.dataset.momentPly)));
    });
    if (review.eval_graph?.length) drawEvalGraph(review.eval_graph);
    jumpReview(state.reviewPly >= 0 ? state.reviewPly : (review.moves?.length || 1) - 1);
  }

  function drawEvalGraph(graph) {
    let canvas = qs('#eval-graph', view);
    if (!canvas) {
      canvas = document.createElement('canvas');
      canvas.id = 'eval-graph';
      canvas.className = 'eval-graph';
      qs('#review-panel .panel-body', view)?.insertBefore(canvas, qs('#review-summary', view));
    }
    const width = canvas.clientWidth || 320;
    const height = 110;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const ctx = canvas.getContext('2d');
    ctx.scale(ratio, ratio);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#111713';
    ctx.fillRect(0, 0, width, height);
    ctx.strokeStyle = 'rgba(255,255,255,.12)';
    ctx.beginPath();
    ctx.moveTo(0, height / 2);
    ctx.lineTo(width, height / 2);
    ctx.stroke();
    if (graph.length < 2) return;
    ctx.beginPath();
    graph.forEach((point, index) => {
      const x = (index / (graph.length - 1)) * width;
      const evalCp = Math.max(-800, Math.min(800, Number(point.eval) || 0));
      const y = height / 2 - (evalCp / 800) * (height / 2 - 8);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = '#7ee787';
    ctx.lineWidth = 2;
    ctx.stroke();
    const last = graph[graph.length - 1];
    const lastX = width;
    const lastY = height / 2 - (Math.max(-800, Math.min(800, Number(last.eval) || 0)) / 800) * (height / 2 - 8);
    ctx.fillStyle = '#7ee787';
    ctx.beginPath();
    ctx.arc(lastX - 2, lastY, 3, 0, Math.PI * 2);
    ctx.fill();
  }

  function jumpReview(ply) {
    const review = state.review;
    const game = state.game;
    if (!review || !game || !state.board) return;
    state.reviewPly = ply;
    const parsed = parseFen(game.fen_start);
    const board = parsed.board;
    const moves = review.moves || [];
    for (let index = 0; index <= ply && index < moves.length; index += 1) {
      applyUciToBoard(board, moves[index].uci);
    }
    const fen = boardToFen(board, parsed, ply + 1);
    const move = moves[ply];
    state.board.clearClassifications();
    if (move) {
      const dest = move.uci.slice(2, 4);
      state.board.setClassification(dest, move.classification);
      if (String(move.classification).toLowerCase() === 'brilliant') playSound('brilliant');
      if (move.best_uci) {
        state.board.setHint({ from: move.best_uci.slice(0, 2), to: move.best_uci.slice(2, 4) });
      }
      qs('#review-coach', view).innerHTML = `
        <strong>${esc(move.classification_vi || move.classification)} · ${esc(move.san)}</strong>
        <div>${esc(move.explanation || '')}</div>
      `;
    } else {
      qs('#review-coach', view).innerHTML = '<strong>Bắt đầu ván</strong><div>Chọn một nước đi hoặc khoảnh khắc để xem phân tích.</div>';
    }
    state.board.setPosition(fen, {
      legalMoves: [],
      lastMove: move ? { from: move.uci.slice(0, 2), to: move.uci.slice(2, 4), san: move.san } : null,
      animate: false,
    });
    state.board.setInteractive(false);
    renderMoveList();
  }

  function applyUciToBoard(board, uci) {
    if (!uci || uci.length < 4) return;
    const from = (Number(uci[1]) - 1) * 8 + 'abcdefgh'.indexOf(uci[0]);
    const to = (Number(uci[3]) - 1) * 8 + 'abcdefgh'.indexOf(uci[2]);
    const piece = board[from];
    if (!piece) return;
    const isKing = piece.toUpperCase() === 'K';
    const isRook = piece.toUpperCase() === 'R';
    const promo = uci[4];
    board[to] = promo ? pieceLetterFor(promo.toUpperCase(), piece === piece.toUpperCase() ? 'white' : 'black') : piece;
    board[from] = null;
    if (isKing && Math.abs((to % 8) - (from % 8)) === 2) {
      const rank = Math.floor(from / 8);
      if (to % 8 === 6) {
        board[rank * 8 + 5] = board[rank * 8 + 7];
        board[rank * 8 + 7] = null;
      } else if (to % 8 === 2) {
        board[rank * 8 + 3] = board[rank * 8 + 0];
        board[rank * 8 + 0] = null;
      }
    }
    if (isRook && uci.length >= 5 && uci[4] !== 'q' && uci[4] !== 'r' && uci[4] !== 'b' && uci[4] !== 'n') {
      // Chess960 king-takes-rook castling is rare in review; handle standard only.
    }
  }

  function boardToFen(board, parsed, ply) {
    const rows = [];
    for (let rank = 7; rank >= 0; rank -= 1) {
      let row = '';
      let empty = 0;
      for (let file = 0; file < 8; file += 1) {
        const piece = board[rank * 8 + file];
        if (!piece) {
          empty += 1;
        } else {
          if (empty) { row += String(empty); empty = 0; }
          row += piece;
        }
      }
      if (empty) row += String(empty);
      rows.push(row);
    }
    const turn = ply % 2 === 0 ? parsed.turn : (parsed.turn === 'white' ? 'black' : 'white');
    return `${rows.join('/')} ${turn === 'white' ? 'w' : 'b'} - - 0 ${Math.floor(ply / 2) + 1}`;
  }

  function showReviewFollowup() {
    const move = state.review?.moves?.[state.reviewPly];
    if (!move) return;
    const follow = move.best_uci ? `${move.best_uci.slice(0, 2)} → ${move.best_uci.slice(2, 4)}` : '—';
    toast(`Nước tốt nhất: ${move.best_san || move.best_uci || follow}. ${move.explanation || ''}`, 'info', 5200);
    if (state.board && move.best_uci) {
      state.board.setHint({ from: move.best_uci.slice(0, 2), to: move.best_uci.slice(2, 4) });
    }
  }

  // ---------------- Navigation & keyboard ----------------
  function stepMove(delta) {
    if (state.review) {
      const total = (state.review.moves?.length || 0) - 1;
      jumpReview(Math.max(0, Math.min(total, state.reviewPly + delta)));
      return;
    }
    const game = state.game;
    if (!game || !game.history_uci?.length) return;
    const current = state.selectedMoveIndex < 0 ? game.history_uci.length - 1 : state.selectedMoveIndex;
    state.selectedMoveIndex = Math.max(0, Math.min(game.history_uci.length - 1, current + delta));
    renderMoveList();
    if (state.board) {
      const uci = game.history_uci[state.selectedMoveIndex];
      state.board.setHint(null);
      state.board.setPosition(game.fen, {
        legalMoves: [],
        lastMove: { from: uci.slice(0, 2), to: uci.slice(2, 4) },
        animate: false,
      });
      state.board.setInteractive(false);
    }
  }

  function backToLive() {
    const game = state.game;
    if (!game) return;
    state.selectedMoveIndex = (game.history_uci?.length || 1) - 1;
    if (state.board) {
      updateBoardFromGame({ animate: false });
    }
    renderMoveList();
  }

  function toggleFocusMode() {
    state.focusMode = !state.focusMode;
    boardStage.classList.toggle('focus-mode', state.focusMode);
    focusExit.hidden = !state.focusMode;
  }

  function onKeyDown(event) {
    const target = event.target;
    if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)) return;
    if (document.getElementById('modal-root') && !document.getElementById('modal-root').hidden) return;
    if (event.key === 'x' || event.key === 'X') {
      state.board?.flip();
      renderPlayerBars(state.game || {});
      event.preventDefault();
    } else if (event.key === 'z' || event.key === 'Z') {
      toggleFocusMode();
      event.preventDefault();
    } else if (event.key === 'f' || event.key === 'F') {
      state.board?.setSlam();
      slamEffect(state.board?.boardEl);
      event.preventDefault();
    } else if (event.key === 'h' || event.key === 'H') {
      requestHint();
      event.preventDefault();
    } else if (event.key === 'ArrowLeft') {
      stepMove(-1);
      event.preventDefault();
    } else if (event.key === 'ArrowRight') {
      stepMove(1);
      event.preventDefault();
    } else if (event.key === 'Home') {
      stepMove(-9999);
    } else if (event.key === 'End') {
      backToLive();
    } else if (event.key === 'e' || event.key === 'E' || event.key === 'b' || event.key === 'B') {
      state.pendingReaction = event.key.toLowerCase() === 'e' ? '😀' : '😢';
      toast(`Chọn một ô để gắn cảm xúc ${state.pendingReaction}`, 'info', 1800);
    }
  }

  // ---------------- Event wiring ----------------
  qs('#btn-new-game', view).addEventListener('click', openNewGameDialog);
  qs('#btn-resume', view).addEventListener('click', loadResumeGame);
  qs('#btn-hint', view).addEventListener('click', requestHint);
  qs('#btn-cheat-eval', view)?.addEventListener('click', () => {
    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    if (!isAdminCheat) return;
    state.cheatEvalOn = !state.cheatEvalOn;
    const btn = qs('#btn-cheat-eval', view);
    if (btn) btn.textContent = `Eval Bar: ${state.cheatEvalOn ? 'ON' : 'OFF'}`;
    const evalWrap = qs('#eval-bar-wrap', view);
    if (evalWrap) evalWrap.hidden = !(state.review || state.cheatEvalOn);
    if (state.cheatEvalOn && state.game) updateEvalFromGame(state.game);
    else if (!state.review) qs('#eval-lines-wrap', view).hidden = true;
  });
  qs('#btn-cheat-toggle', view)?.addEventListener('click', () => {
    const isAdminCheat = store.user?.role === 'admin' && Boolean(store.featureFlags?.admin_cheat_mode);
    if (!isAdminCheat) return;
    state.cheatPaused = !state.cheatPaused;
    const btn = qs('#btn-cheat-toggle', view);
    if (btn) {
      btn.textContent = `Cheat: ${state.cheatPaused ? 'OFF' : 'ON'}`;
      btn.classList.toggle('btn-primary', !state.cheatPaused);
    }
    const evalWrap = qs('#eval-bar-wrap', view);
    if (state.cheatPaused) {
      state.cheatArrowsFen = null;
      state.board?.clearCheatArrows();
      if (evalWrap && !state.review) evalWrap.hidden = true;
      if (!state.review) qs('#eval-lines-wrap', view).hidden = true;
      toast('Đã tạm tắt mũi tên cheat.', 'info', 1600);
    } else if (state.game && !state.game.finished) {
      if (evalWrap) evalWrap.hidden = !(state.review || state.cheatEvalOn);
      if (state.cheatEvalOn) updateEvalFromGame(state.game);
      else updateCheatOverlay(state.game);
      toast('Đã bật lại mũi tên cheat (Local CPU).', 'success', 1600);
    }
  });
  qs('#btn-flip', view).addEventListener('click', () => {
    state.board?.flip();
    renderPlayerBars(state.game || {});
  });
  qs('#btn-takeback', view).addEventListener('click', takeback);
  qs('#btn-draw', view).addEventListener('click', drawAction);
  qs('#btn-resign', view).addEventListener('click', resign);
  qs('#btn-abort-online', view).addEventListener('click', abortOnlineGame);
  qs('#btn-report-online', view).addEventListener('click', reportOnlineOpponent);
  qs('#chat-form', view)?.addEventListener('submit', sendChatMessage);
  qs('#btn-auto-match', view).addEventListener('click', startAutoMatch);
  qsa('#mm-mode-tabs button', view).forEach((btn) => {
    btn.addEventListener('click', () => {
      state.mmRanked = btn.dataset.mmRanked === '1';
      qsa('#mm-mode-tabs button', view).forEach((b) => b.classList.toggle('active', b === btn));
    });
  });
  focusExit.addEventListener('click', toggleFocusMode);
  qs('#nav-first', view).addEventListener('click', () => stepMove(-9999));
  qs('#nav-prev', view).addEventListener('click', () => stepMove(-1));
  qs('#nav-next', view).addEventListener('click', () => stepMove(1));
  qs('#nav-last', view).addEventListener('click', backToLive);
  qs('#nav-play', view).addEventListener('click', () => {
    if (state.reviewTimer) {
      window.clearInterval(state.reviewTimer);
      state.reviewTimer = null;
      return;
    }
    state.reviewTimer = window.setInterval(() => {
      const total = (state.review?.moves?.length || 1) - 1;
      if (state.reviewPly >= total) {
        window.clearInterval(state.reviewTimer);
        state.reviewTimer = null;
        return;
      }
      jumpReview(state.reviewPly + 1);
    }, 900);
  });
  qs('#review-best', view).addEventListener('click', () => {
    const move = state.review?.moves?.[state.reviewPly];
    if (!move) return;
    state.board?.setHint(move.best_uci ? { from: move.best_uci.slice(0, 2), to: move.best_uci.slice(2, 4) } : null);
    toast(`Nước tốt nhất: ${move.best_san || move.best_uci || '—'}`, 'success');
  });
  qs('#review-followup', view).addEventListener('click', showReviewFollowup);
  qs('#review-next', view).addEventListener('click', () => jumpReview(Math.min((state.review?.moves?.length || 1) - 1, state.reviewPly + 1)));

  document.addEventListener('keydown', onKeyDown);

  // Load metadata for the New Game dialog and resume a previous local game.
  try {
    const meta = await api('/api/bots');
    window.__NEON_BOTS__ = meta.bots || [];
    window.__NEON_TIME_CONTROLS__ = meta.time_controls || {};
    window.__NEON_VARIANTS__ = meta.variants || [];
  } catch {
    window.__NEON_BOTS__ = [];
  }
  await refreshEngines();
  if (routeParam && /^\d+$/.test(routeParam)) {
    await loadOnlineGameById(Number(routeParam)).catch(() => {});
  } else if (window.__NEON_OPEN_ONLINE_GAME__) {
    const gid = window.__NEON_OPEN_ONLINE_GAME__;
    window.__NEON_OPEN_ONLINE_GAME__ = null;
    await loadOnlineGameById(gid).catch(() => {});
  } else if (store.user) {
    const active = await api('/api/online/games/active').catch(() => null);
    if (active?.game) {
      await loadGame(active.game);
    }
  }
  if (!state.game) {
    await loadResumeGame();
  }
  if (window.__NEON_AUTO_MATCH_REQUEST__) {
    const req = window.__NEON_AUTO_MATCH_REQUEST__;
    window.__NEON_AUTO_MATCH_REQUEST__ = null;
    if (qs('#mm-tc', view) && req.time_control) qs('#mm-tc', view).value = req.time_control;
    state.mmRanked = Boolean(req.ranked);
    qsa('#mm-mode-tabs button', view).forEach((b) => b.classList.toggle('active', (b.dataset.mmRanked === '1') === state.mmRanked));
    if (!state.game || state.game.finished) startAutoMatch();
  }
  if (!state.game) {
    qs('#opening-name', view).textContent = 'Ready to Play';
    qs('#game-engine-note', view).textContent = 'Click Auto Match or Bot / Local Game to begin';
    if (!state.board && boardHost) {
      state.board = new BoardView(boardHost, {
        orientation: 'white',
        pieceSet: store.settings.pieceSet,
        coords: store.settings.showCoordinates,
        interactive: false,
      });
      state.board.setPosition('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', { animate: false });
    }
  }

  function onTabVisible() {
    if (document.hidden) return;
    // Immediately re-paint board & arrows so returning from another tab never looks blank.
    if (state.board) {
      state.board.render();
    }
    const game = state.game;
    if (!game || game.finished) return;
    if (game.stateless) {
      state.wsBackoffMs = 1000;
      if (state.wsReconnectTimer) {
        window.clearTimeout(state.wsReconnectTimer);
        state.wsReconnectTimer = null;
      }
      if (!state.socket || state.socket.readyState !== WebSocket.OPEN) {
        connectOnlineSocket(game.id);
      }
    } else if (game.public_id && (!state.socket || state.socket.readyState !== WebSocket.OPEN)) {
      connectSocket(game.public_id);
    }
    pollGame();
  }

  document.addEventListener('visibilitychange', onTabVisible);
  window.addEventListener('pageshow', onTabVisible);

  setCleanup(() => {
    stopTimers();
    stopMatchmakingPoll();
    focusExit.removeEventListener('click', toggleFocusMode);
    focusExit.hidden = true;
    if (state.wsReconnectTimer) window.clearTimeout(state.wsReconnectTimer);
    if (state.reviewTimer) window.clearInterval(state.reviewTimer);
    if (state.socket) {
      try { state.socket.close(); } catch { /* noop */ }
    }
    document.removeEventListener('visibilitychange', onTabVisible);
    window.removeEventListener('pageshow', onTabVisible);
    document.removeEventListener('keydown', onKeyDown);
    if (state.board) state.board.destroy();
  });
}
