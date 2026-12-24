// Watch page: live bot games, in-app tournaments, bot-vs-bot tournaments and
// community vote chess.

import { api, post } from './api.js';
import {
  esc,
  qs,
  qsa,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { BoardView } from './board.js';
import { setCleanup, store } from './state.js';

export async function renderWatch(view) {
  setPageMeta('Xem', 'Theo dõi ván trực tiếp, giải đấu và vote chess cộng đồng');
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Xem &amp; giải đấu</h2>
        <p>Theo dõi bot thi đấu, chạy giải đấu nội bộ hoặc bỏ phiếu nước đi cùng cộng đồng.</p>
      </div>
      <div class="pill-tabs" id="watch-tabs">
        <button type="button" class="active" data-watch-tab="live">Trực tiếp</button>
        <button type="button" data-watch-tab="tournaments">Giải đấu</button>
        <button type="button" data-watch-tab="vote">Vote chess</button>
      </div>
    </div>
    <div id="watch-content"></div>
  `;

  const state = {
    tab: 'live',
    liveGames: [],
    liveId: null,
    board: null,
    advanceTimer: null,
    tournaments: [],
    voteGames: [],
  };
  const content = qs('#watch-content', view);

  function destroyBoard() {
    if (state.advanceTimer) {
      window.clearInterval(state.advanceTimer);
      state.advanceTimer = null;
    }
    if (state.board) {
      state.board.destroy();
      state.board = null;
    }
  }

  async function loadLive() {
    destroyBoard();
    try {
      const data = await api('/api/watch/live');
      state.liveGames = data.games || [];
      if (!state.liveGames.length) {
        const started = await post('/api/watch/live', { white_bot: 2, black_bot: 4, moves_per_tick: 0 });
        state.liveGames = [started];
      }
      state.liveId = state.liveGames[0].id;
      renderLive();
    } catch (error) {
      showError(error);
    }
  }

  function renderLive() {
    const game = state.liveGames.find((item) => item.id === state.liveId) || state.liveGames[0];
    if (!game) {
      content.innerHTML = '<div class="empty-state">Chưa có ván trực tiếp nào.</div>';
      return;
    }
    content.innerHTML = `
      <div class="analysis-layout">
        <section class="analysis-board-col">
          <div class="row wrap between">
            <div>
              <strong>${esc(game.white?.name || 'Trắng')} <span class="muted">(${game.white?.elo || '—'})</span> — ${esc(game.black?.name || 'Đen')} <span class="muted">(${game.black?.elo || '—'})</span></strong>
              <div class="small faint">${game.finished ? `Kết thúc · ${esc(game.result)}` : `Đang diễn ra · ${game.turn === 'white' ? 'Trắng' : 'Đen'} đi`}</div>
            </div>
            <span class="badge accent">Engine: Mô hình gốc</span>
          </div>
          <div id="watch-board-host"></div>
          <div class="row wrap">
            <button class="btn btn-primary" id="btn-watch-advance" type="button">▶ Nước tiếp</button>
            <button class="btn" id="btn-watch-new" type="button">＋ Ván bot mới</button>
            <button class="btn" id="btn-watch-auto" type="button">⏩ Tự động</button>
          </div>
        </section>
        <aside class="panel">
          <div class="panel-head"><h3>Ván đang xem</h3><span class="badge">${state.liveGames.length} ván</span></div>
          <div class="panel-section"><div class="panel-body stack" id="live-list">
            ${state.liveGames.map((item) => `
              <button class="puzzle-row ${item.id === game.id ? 'active' : ''}" type="button" data-live-id="${item.id}">
                <div><strong>${esc(item.white?.name)} vs ${esc(item.black?.name)}</strong><small>${item.finished ? `Kết thúc ${item.result}` : `${item.moves_san?.length || 0} nước`}</small></div>
                <span class="badge ${item.finished ? 'warn' : 'accent'}">${item.finished ? 'Xong' : 'Live'}</span>
              </button>
            `).join('')}
          </div></div>
          <div class="panel-section"><div class="panel-body">
            <span class="card-title">Biên bản</span>
            <div class="move-list" id="live-moves" style="margin-top:8px"></div>
          </div></div>
        </aside>
      </div>
    `;
    const host = qs('#watch-board-host', content);
    const board = new BoardView(host, {
      orientation: 'white',
      pieceSet: store.settings.pieceSet,
      coords: store.settings.showCoordinates,
      interactive: false,
    });
    state.board = board;
    const lastUci = game.moves_uci?.[game.moves_uci.length - 1];
    board.setPosition(game.fen, {
      legalMoves: [],
      lastMove: lastUci ? { from: lastUci.slice(0, 2), to: lastUci.slice(2, 4) } : null,
      animate: true,
    });
    const movesEl = qs('#live-moves', content);
    const sans = game.moves_san || [];
    const rows = [];
    for (let index = 0; index < sans.length; index += 2) {
      rows.push(`<div class="move-row"><span class="move-num">${Math.floor(index / 2) + 1}.</span><span class="move-cell">${esc(sans[index])}</span><span class="move-cell">${esc(sans[index + 1] || '')}</span></div>`);
    }
    movesEl.innerHTML = rows.join('') || '<div class="small faint">Chưa có nước đi.</div>';
    movesEl.scrollTop = movesEl.scrollHeight;

    qsa('[data-live-id]', content).forEach((button) => {
      button.addEventListener('click', () => {
        state.liveId = Number(button.dataset.liveId);
        renderLive();
      });
    });
    qs('#btn-watch-advance', content)?.addEventListener('click', () => advanceLive(1));
    qs('#btn-watch-new', content)?.addEventListener('click', createLive);
    qs('#btn-watch-auto', content)?.addEventListener('click', toggleAutoAdvance);
  }

  async function advanceLive(plies = 1) {
    const game = state.liveGames.find((item) => item.id === state.liveId);
    if (!game || game.finished) return;
    try {
      const updated = await post(`/api/watch/live/${game.id}/advance`, { plies });
      state.liveGames = state.liveGames.map((item) => (item.id === updated.id ? updated : item));
      renderLive();
      if (updated.finished) {
        toast(`Ván kết thúc: ${updated.result}.`, 'success');
      }
    } catch (error) {
      showError(error);
    }
  }

  function toggleAutoAdvance() {
    if (state.advanceTimer) {
      window.clearInterval(state.advanceTimer);
      state.advanceTimer = null;
      toast('Đã tắt tự động.', 'info');
      return;
    }
    state.advanceTimer = window.setInterval(() => advanceLive(1), 1400);
    toast('Đang tự động phát ván.', 'info');
  }

  async function createLive() {
    try {
      const game = await post('/api/watch/live', { white_bot: 3, black_bot: 5, moves_per_tick: 1 });
      state.liveGames.unshift(game);
      state.liveId = game.id;
      renderLive();
      toast('Đã tạo ván bot mới.', 'success');
    } catch (error) {
      showError(error);
    }
  }

  async function loadTournaments() {
    destroyBoard();
    try {
      const data = await api('/api/watch/tournaments');
      state.tournaments = data.tournaments || [];
      content.innerHTML = `
        <div class="row wrap" style="margin-bottom:14px">
          <button class="btn btn-primary" id="btn-run-tournament" type="button">🏁 Chạy giải bot-vs-bot</button>
          <span class="badge">${state.tournaments.length} giải đấu</span>
        </div>
        <div class="grid two" id="tournament-list">
          ${state.tournaments.map((item) => `
            <div class="card">
              <div class="row between">
                <h3>${esc(item.name)}</h3>
                <span class="badge ${item.status === 'live' ? 'accent' : 'blue'}">${esc(item.status)}</span>
              </div>
              <p class="muted small" style="margin:6px 0 10px">Loại: ${esc(item.kind)} · Bắt đầu ${esc(item.starts_at || '')}</p>
              <div class="row wrap">
                <button class="btn btn-sm" type="button" data-join-tournament="${item.id}">Tham gia</button>
                <button class="btn btn-sm" type="button" data-standings="${item.id}">Bảng xếp hạng</button>
              </div>
            </div>
          `).join('')}
        </div>
        <div id="tournament-result" style="margin-top:16px"></div>
      `;
      qs('#btn-run-tournament', content)?.addEventListener('click', runTournament);
      qsa('[data-join-tournament]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          try {
            await post(`/api/watch/tournaments/${button.dataset.joinTournament}/join`, {});
            toast('Đã tham gia giải đấu.', 'success');
          } catch (error) {
            showError(error);
          }
        });
      });
      qsa('[data-standings]', content).forEach((button) => {
        button.addEventListener('click', () => loadStandings(button.dataset.standings));
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadStandings(tournamentId) {
    try {
      const data = await api(`/api/watch/tournaments/${tournamentId}/standings`);
      const box = qs('#tournament-result', content);
      const rows = data.standings || [];
      box.innerHTML = `<div class="card"><div class="card-head"><span class="card-title">Bảng xếp hạng</span></div>${rows.length ? `
        <table class="table"><thead><tr><th>Hạng</th><th>Kỳ thủ</th><th>Điểm</th></tr></thead><tbody>
          ${rows.map((row, index) => `<tr><td>${index + 1}</td><td>${esc(row.display_name || row.username || row.user_id)}</td><td>${row.score}</td></tr>`).join('')}
        </tbody></table>` : '<div class="empty-state">Chưa có người tham gia.</div>'}</div>`;
    } catch (error) {
      showError(error);
    }
  }

  async function runTournament() {
    const box = qs('#tournament-result', content);
    box.innerHTML = '<div class="empty-state"><span class="spinner"></span> Đang chạy giải đấu bot-vs-bot…</div>';
    try {
      const result = await post('/api/watch/tournaments/run', { rounds: 1 });
      const standings = result.standings || [];
      const games = result.games || [];
      box.innerHTML = `
        <div class="card">
          <div class="card-head"><span class="card-title">Kết quả giải bot-vs-bot</span><span class="badge accent">Engine: Mô hình gốc</span></div>
          <table class="table"><thead><tr><th>Hạng</th><th>Bot</th><th>Elo</th><th>Điểm</th></tr></thead><tbody>
            ${standings.map((row, index) => `<tr><td>${index + 1}</td><td>${esc(row.name)}</td><td>${row.elo}</td><td>${row.points}</td></tr>`).join('')}
          </tbody></table>
          <hr class="divider">
          <div class="stack">
            ${games.map((game) => `<div class="list-card"><div class="grow"><strong>${esc(game.white)} — ${esc(game.black)}</strong><small>${esc(game.result)} · ${game.moves_san?.length || 0} nước</small></div><span class="badge">${esc(game.result)}</span></div>`).join('')}
          </div>
        </div>
      `;
    } catch (error) {
      box.innerHTML = '';
      showError(error);
    }
  }

  async function loadVoteChess() {
    destroyBoard();
    try {
      const data = await api('/api/watch/vote-chess');
      state.voteGames = data.games || [];
      content.innerHTML = `
        <div class="row wrap" style="margin-bottom:14px">
          <input class="input" id="vote-title" placeholder="Tên ván vote chess mới" style="max-width:280px">
          <button class="btn btn-primary" id="btn-create-vote" type="button">＋ Tạo ván vote</button>
        </div>
        <div class="grid two" id="vote-list">
          ${state.voteGames.map((game) => `
            <div class="card">
              <div class="row between"><h3>${esc(game.title)}</h3><span class="badge ${game.status === 'open' ? 'accent' : 'warn'}">${esc(game.status)}</span></div>
              <p class="small muted" style="margin:6px 0">${game.moves_uci?.length || 0} nước · ${esc(game.side_to_move)} đi</p>
              <div class="small mono" style="margin-bottom:8px">${esc(game.fen)}</div>
              <div class="row wrap">
                <button class="btn btn-sm" type="button" data-open-vote="${game.id}">Xem &amp; bỏ phiếu</button>
                <button class="btn btn-sm" type="button" data-resolve-vote="${game.id}">Chốt nước đi</button>
              </div>
            </div>
          `).join('') || '<div class="empty-state">Chưa có ván vote chess. Hãy tạo ván đầu tiên.</div>'}
        </div>
        <div id="vote-detail" style="margin-top:16px"></div>
      `;
      qs('#btn-create-vote', content)?.addEventListener('click', async () => {
        const title = qs('#vote-title', content).value.trim() || 'Ván cờ cộng đồng';
        try {
          await post('/api/watch/vote-chess', { title });
          toast('Đã tạo ván vote chess.', 'success');
          loadVoteChess();
        } catch (error) {
          showError(error);
        }
      });
      qsa('[data-open-vote]', content).forEach((button) => {
        button.addEventListener('click', () => openVoteGame(Number(button.dataset.openVote)));
      });
      qsa('[data-resolve-vote]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          try {
            await post(`/api/watch/vote-chess/${button.dataset.resolveVote}/resolve`, {});
            toast('Đã chốt nước đi theo đa số phiếu.', 'success');
            loadVoteChess();
          } catch (error) {
            showError(error);
          }
        });
      });
    } catch (error) {
      showError(error);
    }
  }

  function openVoteGame(gameId) {
    const game = state.voteGames.find((item) => item.id === gameId);
    if (!game) return;
    const detail = qs('#vote-detail', content);
    detail.innerHTML = `
      <div class="card">
        <div class="card-head"><h3>${esc(game.title)}</h3><span class="badge">${game.votes?.length || 0} phiếu</span></div>
        <div class="row wrap" style="margin-bottom:10px">
          ${(game.legal_moves || []).map((move) => `<button class="btn btn-sm" type="button" data-vote-move="${esc(move.uci)}">${esc(move.san)}</button>`).join('')}
        </div>
        <div class="stack">
          ${(game.votes || []).map((vote) => `<div class="list-card"><div class="grow"><strong>${esc(vote.uci)}</strong></div><span class="badge accent">${vote.count} phiếu</span></div>`).join('') || '<div class="small faint">Chưa có phiếu bầu.</div>'}
        </div>
      </div>
    `;
    qsa('[data-vote-move]', detail).forEach((button) => {
      button.addEventListener('click', async () => {
        if (!store.user) {
          toast('Hãy đăng nhập để bỏ phiếu.', 'info');
          return;
        }
        try {
          await post(`/api/watch/vote-chess/${game.id}/vote`, { uci: button.dataset.voteMove });
          toast('Đã ghi nhận phiếu bầu.', 'success');
          await loadVoteChess();
          openVoteGame(game.id);
        } catch (error) {
          showError(error);
        }
      });
    });
  }

  async function switchTab(tab) {
    state.tab = tab;
    qsa('[data-watch-tab]', view).forEach((button) => button.classList.toggle('active', button.dataset.watchTab === tab));
    if (tab === 'live') await loadLive();
    else if (tab === 'tournaments') await loadTournaments();
    else if (tab === 'vote') await loadVoteChess();
  }

  qsa('[data-watch-tab]', view).forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.watchTab));
  });

  await loadLive();
  setCleanup(destroyBoard);
}
