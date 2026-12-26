// Core pages: Home (with Quick Auto-Match), Auth (Remember Me, Guest, 2FA, Password Reset),
// Profile (Rank badges, Rating History Graph, Guest Upgrade), Settings (Synced + Device Sessions),
// and Leaderboards (Global & Friends, Seasons).

import { api, del, patch, post } from './api.js';
import {
  confirmDialog,
  esc,
  qs,
  qsa,
  relativeTime,
  setPageMeta,
  showError,
  spinner,
  toast,
} from './core.js';
import {
  applyServerSettingsBundle,
  engineOptionsHtml,
  navigate,
  refreshSession,
  saveSettings,
  setCleanup,
  store,
} from './state.js';

export function rankBadgeHtml(rank) {
  if (!rank || !rank.name) return '';
  const color = rank.color || '#7ee787';
  return `<span class="badge" style="border-color:${esc(color)}55;color:${esc(color)};background:${esc(color)}18">◆ ${esc(rank.name)}</span>`;
}

// ---------------- Home ----------------

export async function renderHome(view) {
  setPageMeta('Neon Chess', 'Play ranked chess online, solve puzzles, and analyze games');
  setCleanup(null);

  const user = store.user;
  const rapid = store.onlineRatings?.rapid;
  const blitz = store.onlineRatings?.blitz;
  const bullet = store.onlineRatings?.bullet;
  const announcements = (store.announcements || []).map((a) => `
    <div class="card-flat" style="margin-bottom:12px;border-color:${a.level === 'critical' ? 'rgba(235,87,87,.5)' : a.level === 'warning' ? 'rgba(242,201,76,.45)' : 'var(--line-soft)'}">
      <div class="row between wrap">
        <strong>📣 ${esc(a.title)}</strong>
        <span class="badge ${a.level === 'critical' ? 'danger' : a.level === 'warning' ? 'warn' : 'accent'}">${esc(a.level || 'info')}</span>
      </div>
      <p class="small muted" style="margin-top:4px">${esc(a.body)}</p>
    </div>
  `).join('');

  view.innerHTML = `
    ${announcements}
    <div id="active-online-banner"></div>
    <section class="hero">
      <div class="hero-main">
        <div class="hero-kicker">NEON CHESS · WORLDWIDE ONLINE & DESKTOP</div>
        <h2>Ranked matchmaking, live clocks & engine review.</h2>
        <p>Challenge players worldwide in ranked or casual matches with Glicko-2 ratings, or train against human-timed bots, puzzles, and interactive lessons.</p>
        <div class="hero-actions">
          <button class="btn btn-primary btn-lg" type="button" data-quick-match="rapid">⚡ Quick Auto-Match</button>
          <a class="btn btn-lg" href="#/play">♟ Play & Bots</a>
          <a class="btn btn-lg" href="#/leaderboards">🏆 Leaderboards</a>
          ${!user ? '<a class="btn btn-ghost btn-lg" href="#/login">Sign In / Register</a>' : ''}
        </div>
        <div class="row wrap" style="margin-top:16px">
          <span class="small faint">Quick presets:</span>
          <button class="btn btn-sm" type="button" data-quick-match="bullet">Bullet 1+0</button>
          <button class="btn btn-sm" type="button" data-quick-match="blitz">Blitz 3+2</button>
          <button class="btn btn-sm" type="button" data-quick-match="rapid">Rapid 10+0</button>
          <button class="btn btn-sm" type="button" data-quick-match="rapid_10_5">Rapid 10+5</button>
        </div>
      </div>
      <div class="hero-side">
        <div class="stat-tile">
          <div class="row between">
            <span>Rapid Rating</span>
            ${rapid?.rank ? rankBadgeHtml(rapid.rank) : ''}
          </div>
          <strong>${rapid?.rating ?? user?.ratings?.rapid ?? 1200}</strong>
          <span>${user ? esc(user.display_name || user.username) : 'Sign in to track ranked Elo'}</span>
        </div>
        <div class="stat-tile">
          <div class="row between">
            <span>Blitz · Bullet</span>
            ${blitz?.rank ? rankBadgeHtml(blitz.rank) : ''}
          </div>
          <strong>${blitz?.rating ?? 1200} / ${bullet?.rating ?? 1200}</strong>
          <span>Glicko-2 per time control</span>
        </div>
        <div class="stat-tile">
          <strong>${store.stockfishAvailable ? 'Stockfish' : 'Original'}</strong>
          <span>Active analysis & bot engine</span>
        </div>
      </div>
    </section>

    <section class="feature-grid">
      <a class="feature-card" href="#/play">
        <img src="/static/assets/icons/play.svg" alt="">
        <h3>Ranked & Casual Play</h3>
        <p>Auto-matchmaking with widening rating windows, derived clocks, reconnect recovery, and bots.</p>
      </a>
      <a class="feature-card" href="#/puzzles">
        <img src="/static/assets/icons/puzzles.svg" alt="">
        <h3>Tactical Puzzles</h3>
        <p>Daily puzzles, Puzzle Rush, and board vision drills verified by the chess engine.</p>
      </a>
      <a class="feature-card" href="#/analysis">
        <img src="/static/assets/icons/analysis.svg" alt="">
        <h3>Analysis & Review</h3>
        <p>Multi-line evaluation, PGN explorer, accuracy scores, and move classification.</p>
      </a>
      <a class="feature-card" href="#/leaderboards">
        <img src="/static/assets/icons/watch.svg" alt="">
        <h3>Seasons & Ranks</h3>
        <p>Climb from Bronze to Master across Bullet, Blitz, and Rapid global leaderboards.</p>
      </a>
    </section>
  `;

  qsa('[data-quick-match]', view).forEach((btn) => {
    btn.addEventListener('click', () => {
      const tc = btn.dataset.quickMatch || 'rapid';
      window.__NEON_AUTO_MATCH_REQUEST__ = {
        time_control: tc,
        ranked: Boolean(store.user && !store.user.is_guest && store.settings.autoMatchRanked),
      };
      navigate('play');
    });
  });

  if (store.user) {
    try {
      const active = await api('/api/online/games/active');
      if (active?.game) {
        const g = active.game;
        const banner = qs('#active-online-banner', view);
        if (banner) {
          banner.innerHTML = `
            <div class="card" style="margin-bottom:16px;border-color:var(--accent)">
              <div class="row between wrap">
                <div>
                  <strong>Live Match in Progress: ${esc(g.white_name)} vs ${esc(g.black_name)}</strong>
                  <p class="small muted">${g.rated ? 'Ranked' : 'Casual'} · ${esc(g.time_control)} · Move ${g.move_number}</p>
                </div>
                <button class="btn btn-primary" type="button" id="btn-rejoin-live">Rejoin Match</button>
              </div>
            </div>
          `;
          qs('#btn-rejoin-live', banner)?.addEventListener('click', () => {
            window.__NEON_OPEN_ONLINE_GAME__ = g.id;
            navigate('play');
          });
        }
      }
    } catch {
      // Ignore if offline.
    }
  }
}

// ---------------- Auth (Login / Register / Guest / Reset) ----------------

export async function renderLogin(view) {
  setPageMeta('Sign In', 'Sign in or create an account to use Neon Chess');
  setCleanup(null);

  let tab = 'login';
  let needTotp = false;

  function draw() {
    view.innerHTML = `
      <div class="auth-wrap">
        <div class="card">
          <div class="pill-tabs auth-tabs">
            <button type="button" class="${tab === 'login' ? 'active' : ''}" data-auth-tab="login">Sign In</button>
            <button type="button" class="${tab === 'register' ? 'active' : ''}" data-auth-tab="register">Create Account</button>
            <button type="button" class="${tab === 'reset' ? 'active' : ''}" data-auth-tab="reset">Reset Password</button>
          </div>

          ${tab === 'login' ? `
            <form id="form-login" class="stack">
              <div class="field">
                <label for="login-id">Username or Email</label>
                <input class="input" id="login-id" required autocomplete="username">
              </div>
              <div class="field">
                <label for="login-pw">Password</label>
                <input class="input" id="login-pw" type="password" required autocomplete="current-password">
              </div>
              <div class="field" id="totp-wrap" ${needTotp ? '' : 'hidden'}>
                <label for="login-totp">2FA Authenticator Code (6 digits)</label>
                <input class="input mono" id="login-totp" maxlength="6" inputmode="numeric" placeholder="123456">
              </div>
              <label class="check-row">
                <input type="checkbox" id="login-remember" checked>
                <span>Remember me for 30 days (sliding session)</span>
              </label>
              <button class="btn btn-primary btn-block" type="submit">Sign In</button>
              <p class="small muted" style="text-align:center;margin:4px 0 0">Guest mode is disabled. Please create an account to play.</p>
            </form>
          ` : ''}

          ${tab === 'register' ? `
            <form id="form-register" class="stack">
              <div class="field">
                <label for="reg-user">Username (3–24 letters, digits, _)</label>
                <input class="input" id="reg-user" required minlength="3" maxlength="24" autocomplete="username">
              </div>
              <div class="field">
                <label for="reg-display">Display Name</label>
                <input class="input" id="reg-display" maxlength="40">
              </div>
              <div class="field">
                <label for="reg-email">Email</label>
                <input class="input" id="reg-email" type="email" required autocomplete="email">
              </div>
              <div class="field">
                <label for="reg-pw">Password (min 8 characters)</label>
                <input class="input" id="reg-pw" type="password" required minlength="8" autocomplete="new-password">
              </div>
              <label class="check-row">
                <input type="checkbox" id="reg-remember" checked>
                <span>Remember me on this device</span>
              </label>
              <button class="btn btn-primary btn-block" type="submit">Create Account</button>
            </form>
          ` : ''}

          ${tab === 'reset' ? `
            <div class="stack">
              <form id="form-reset-req" class="stack">
                <p class="small muted">Request a single-use password reset token (expires in 60 minutes).</p>
                <div class="field">
                  <label for="reset-id">Username or Email</label>
                  <input class="input" id="reset-id" required>
                </div>
                <button class="btn btn-block" type="submit">Request Reset Token</button>
              </form>
              <hr class="divider">
              <form id="form-reset-confirm" class="stack">
                <div class="field">
                  <label for="reset-token">Reset Token</label>
                  <input class="input mono" id="reset-token" required placeholder="Paste reset token">
                </div>
                <div class="field">
                  <label for="reset-new-pw">New Password</label>
                  <input class="input" id="reset-new-pw" type="password" required minlength="8">
                </div>
                <button class="btn btn-primary btn-block" type="submit">Set New Password</button>
              </form>
            </div>
          ` : ''}
        </div>
      </div>
    `;

    qsa('[data-auth-tab]', view).forEach((b) => {
      b.addEventListener('click', () => {
        tab = b.dataset.authTab;
        draw();
      });
    });

    qs('#form-login', view)?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await post('/api/auth/login', {
          identifier: qs('#login-id', view).value.trim(),
          password: qs('#login-pw', view).value,
          totp_code: qs('#login-totp', view)?.value.trim() || '',
          remember: qs('#login-remember', view).checked,
          local_settings: store.settings,
          local_timestamps: store.settingsTimestamps,
        });
        if (res.settings) applyServerSettingsBundle(res.settings, res.settings_timestamps);
        await refreshSession();
        toast(`Welcome back, ${res.user.display_name || res.user.username}!`, 'success');
        navigate('play');
      } catch (err) {
        if (err?.data?.totp_required) {
          needTotp = true;
          const wrap = qs('#totp-wrap', view);
          if (wrap) wrap.hidden = false;
          qs('#login-totp', view)?.focus();
          toast('Enter your 6-digit authenticator code.', 'info');
          return;
        }
        showError(err);
      }
    });

    qs('#form-register', view)?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await post('/api/auth/register', {
          username: qs('#reg-user', view).value.trim(),
          display_name: qs('#reg-display', view).value.trim(),
          email: qs('#reg-email', view).value.trim(),
          password: qs('#reg-pw', view).value,
          remember: qs('#reg-remember', view).checked,
          local_settings: store.settings,
          local_timestamps: store.settingsTimestamps,
        });
        if (res.settings) applyServerSettingsBundle(res.settings, res.settings_timestamps);
        await refreshSession();
        toast('Account created! Your settings have been synced.', 'success');
        navigate('play');
      } catch (err) {
        showError(err);
      }
    });

    qs('#form-reset-req', view)?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await post('/api/auth/password-reset/request', {
          identifier: qs('#reset-id', view).value.trim(),
        });
        toast(res.message, 'info', 4500);
        if (res.reset_token) {
          qs('#reset-token', view).value = res.reset_token;
        }
      } catch (err) {
        showError(err);
      }
    });

    qs('#form-reset-confirm', view)?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await post('/api/auth/password-reset/confirm', {
          token: qs('#reset-token', view).value.trim(),
          new_password: qs('#reset-new-pw', view).value,
        });
        toast('Password updated and old sessions revoked. Please sign in.', 'success');
        tab = 'login';
        draw();
      } catch (err) {
        showError(err);
      }
    });
  }

  draw();
}

// ---------------- Profile (with Rating Graph & Guest Upgrade) ----------------

function drawRatingChart(canvas, history, pool) {
  if (!canvas) return;
  const filtered = (history || [])
    .filter((h) => !pool || pool === 'all' || h.time_control === pool)
    .slice()
    .reverse();
  const width = canvas.clientWidth || 560;
  const height = 160;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  ctx.clearRect(0, 0, width, height);

  if (filtered.length === 0) {
    ctx.fillStyle = '#8ea397';
    ctx.font = '12px Inter, sans-serif';
    ctx.fillText('Play ranked games to build your rating graph.', 18, height / 2);
    return;
  }

  const points = [filtered[0].old_rating, ...filtered.map((item) => item.new_rating)];
  const minVal = Math.min(...points) - 25;
  const maxVal = Math.max(...points) + 25;
  const span = Math.max(40, maxVal - minVal);

  ctx.strokeStyle = 'rgba(126, 231, 135, 0.14)';
  ctx.lineWidth = 1;
  for (let i = 1; i <= 3; i += 1) {
    const y = (height / 4) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  ctx.beginPath();
  points.forEach((val, idx) => {
    const x = points.length === 1 ? width / 2 : 16 + (idx / (points.length - 1)) * (width - 32);
    const y = height - 18 - ((val - minVal) / span) * (height - 36);
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = '#7ee787';
  ctx.lineWidth = 2.4;
  ctx.stroke();

  points.forEach((val, idx) => {
    const x = points.length === 1 ? width / 2 : 16 + (idx / (points.length - 1)) * (width - 32);
    const y = height - 18 - ((val - minVal) / span) * (height - 36);
    ctx.fillStyle = '#7ee787';
    ctx.beginPath();
    ctx.arc(x, y, 3, 0, Math.PI * 2);
    ctx.fill();
  });
}

export async function renderProfile(view, usernameParam = '') {
  setPageMeta('Profile', 'Ratings, rank badges, rating graph, and game history');
  setCleanup(null);

  if (!usernameParam && !store.user) {
    navigate('login');
    return;
  }

  view.innerHTML = spinner('Loading profile…');
  try {
    const isSelf = !usernameParam || (store.user && usernameParam.toLowerCase() === store.user.username.toLowerCase());
    const profileData = isSelf
      ? await api('/api/profile')
      : await api(`/api/profile/${encodeURIComponent(usernameParam)}`);
    const targetUser = profileData.user;
    const ratingBundle = await api(`/api/online/ratings/user/${targetUser.id}`);
    const ratings = ratingBundle.ratings || {};
    const history = ratingBundle.history || [];
    const games = profileData.games || [];
    const achievements = profileData.achievements || [];

    let selectedPool = 'rapid';

    view.innerHTML = `
      <div class="page-head">
        <div>
          <h2>${esc(targetUser.display_name || targetUser.username)}</h2>
          <p class="mono">@${esc(targetUser.username)} ${targetUser.is_guest ? '· Guest Session' : ''} ${targetUser.role && targetUser.role !== 'user' ? `· ${esc(targetUser.role.toUpperCase())}` : ''}</p>
        </div>
        ${isSelf ? `
          <div class="row wrap">
            <a class="btn" href="#/settings">⚙ Settings & Sessions</a>
            ${['admin', 'subadmin', 'moderator'].includes(targetUser.role) ? '<a class="btn btn-blue" href="#/admin">🛡 Admin Panel</a>' : ''}
            <button class="btn btn-danger" type="button" id="btn-profile-logout">Sign Out</button>
          </div>
        ` : ''}
      </div>

      ${isSelf && targetUser.is_guest ? `
        <div class="card" style="margin-bottom:18px;border-color:var(--accent)">
          <div class="card-head">
            <span class="card-title">Upgrade Guest Account</span>
            <span class="badge accent">Keep all history & settings</span>
          </div>
          <form id="form-upgrade-guest" class="grid four">
            <input class="input" id="upg-user" placeholder="Username" required minlength="3" maxlength="24">
            <input class="input" id="upg-email" type="email" placeholder="Email" required>
            <input class="input" id="upg-pw" type="password" placeholder="Password (min 8)" required minlength="8">
            <button class="btn btn-primary" type="submit">Upgrade to Full Account</button>
          </form>
        </div>
      ` : ''}

      <div class="profile-grid">
        <div class="card profile-card">
          <img class="avatar" src="/static/assets/avatars/player.svg" alt="">
          <h3>${esc(targetUser.display_name || targetUser.username)}</h3>
          <p class="small muted" style="margin-top:4px">${ratings.rapid?.rank ? rankBadgeHtml(ratings.rapid.rank) : ''}</p>
          <div class="rating-grid">
            ${['bullet', 'blitz', 'rapid', 'daily'].map((pool) => {
              const r = ratings[pool] || { rating: 1200, games_played: 0, provisional: true, rank: { name: 'Gold' } };
              return `
                <div class="rating-box">
                  <strong>${r.rating}${r.provisional ? '<span title="Rating tạm tính (provisional)">?</span>' : ''}</strong>
                  <small>${pool.toUpperCase()} · ${esc(r.rank?.name || '')}</small>
                  <div class="small faint">${r.wins || 0}W / ${r.losses || 0}L / ${r.draws || 0}D</div>
                </div>
              `;
            }).join('')}
          </div>
        </div>

        <div class="stack">
          <div class="card">
            <div class="card-head">
              <span class="card-title">Rating Progression</span>
              <div class="pill-tabs" id="graph-tabs">
                <button type="button" class="active" data-pool="rapid">Rapid</button>
                <button type="button" data-pool="blitz">Blitz</button>
                <button type="button" data-pool="bullet">Bullet</button>
                <button type="button" data-pool="all">All</button>
              </div>
            </div>
            <canvas id="profile-rating-canvas" class="eval-graph" style="height:160px"></canvas>
            ${history.length ? `
              <div class="row wrap" style="margin-top:10px">
                ${history.slice(0, 6).map((item) => `
                  <span class="badge ${item.delta > 0 ? 'accent' : item.delta < 0 ? 'danger' : ''}">
                    ${esc(item.time_control)} ${item.delta >= 0 ? `+${item.delta}` : item.delta} (${esc(item.reason || item.kind)})
                  </span>
                `).join('')}
              </div>
            ` : ''}
          </div>

          <div class="card">
            <div class="card-head">
              <span class="card-title">Recent Games</span>
              <span class="small faint">${games.length} recorded</span>
            </div>
            ${games.length ? `
              <table class="table">
                <thead><tr><th>Opponent</th><th>Control</th><th>Result</th><th>Played</th><th></th></tr></thead>
                <tbody>
                  ${games.map((g, idx) => `
                    <tr>
                      <td><strong>${esc(g.opponent)}</strong> <span class="small faint">(${g.opponent_elo})</span></td>
                      <td>${esc(g.time_control || 'rapid')} · ${esc(g.mode || 'bot')}</td>
                      <td><span class="badge ${g.result === 'win' ? 'accent' : g.result === 'loss' ? 'danger' : ''}">${esc(g.result)}</span></td>
                      <td class="small faint">${esc(relativeTime(g.played_at))}</td>
                      <td><button class="btn btn-sm" type="button" data-analyze-game="${idx}">Analyze</button></td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            ` : '<div class="empty-state">No completed games yet.</div>'}
          </div>

          ${achievements.length ? `
            <div class="card">
              <div class="card-head"><span class="card-title">Achievements</span></div>
              <div class="achievement-grid">
                ${achievements.map((a) => `
                  <div class="achievement ${a.unlocked ? 'unlocked' : ''}">
                    <strong>${esc(a.title || a.code)}</strong>
                    <small>${esc(a.description || '')}</small>
                  </div>
                `).join('')}
              </div>
            </div>
          ` : ''}
        </div>
      </div>
    `;

    const canvas = qs('#profile-rating-canvas', view);
    drawRatingChart(canvas, history, selectedPool);

    qsa('#graph-tabs button', view).forEach((btn) => {
      btn.addEventListener('click', () => {
        selectedPool = btn.dataset.pool;
        qsa('#graph-tabs button', view).forEach((b) => b.classList.toggle('active', b === btn));
        drawRatingChart(canvas, history, selectedPool);
      });
    });

    qs('#btn-profile-logout', view)?.addEventListener('click', async () => {
      await post('/api/auth/logout', {});
      await refreshSession();
      toast('Signed out.', 'info');
      navigate('home');
    });

    qsa('[data-analyze-game]', view).forEach((btn) => {
      btn.addEventListener('click', () => {
        const g = games[Number(btn.dataset.analyzeGame)];
        if (!g) return;
        let movesUci = g.moves_uci;
        if (typeof movesUci === 'string') {
          try { movesUci = JSON.parse(movesUci); } catch { movesUci = []; }
        }
        window.__NEON_ANALYSIS_GAME__ = {
          game_id: g.game_id,
          start_fen: g.start_fen || 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
          moves_uci: Array.isArray(movesUci) ? movesUci : [],
          opponent: g.opponent,
          result: g.result,
          time_control: g.time_control,
          autoReview: true,
        };
        navigate('analysis');
      });
    });

    qs('#form-upgrade-guest', view)?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await post('/api/auth/upgrade-guest', {
          username: qs('#upg-user', view).value.trim(),
          email: qs('#upg-email', view).value.trim(),
          password: qs('#upg-pw', view).value,
        });
        await refreshSession();
        toast('Guest account upgraded! Ranked mode is now unlocked.', 'success');
        renderProfile(view);
      } catch (err) {
        showError(err);
      }
    });
  } catch (err) {
    view.innerHTML = `<div class="empty-state">${esc(err.message || 'Unable to load profile.')}</div>`;
  }
}

// ---------------- Leaderboards ----------------

export async function renderLeaderboards(view) {
  setPageMeta('Leaderboards', 'Global & friends rankings across Bullet, Blitz, Rapid, and Seasons');
  setCleanup(null);

  let pool = 'rapid';
  let scope = 'global';
  let page = 1;

  async function load() {
    view.innerHTML = spinner('Loading leaderboard…');
    try {
      const [board, seasonsData] = await Promise.all([
        api(`/api/online/leaderboards?time_control=${encodeURIComponent(pool)}&scope=${encodeURIComponent(scope)}&page=${page}&page_size=25`),
        api('/api/online/seasons'),
      ]);
      const seasons = seasonsData.seasons || [];
      const activeSeason = seasons.find((s) => s.active);

      view.innerHTML = `
        <div class="page-head">
          <div>
            <h2>Leaderboards ${activeSeason ? `· ${esc(activeSeason.name)}` : ''}</h2>
            <p>Rankings update atomically when ranked games complete.</p>
          </div>
          <div class="row wrap">
            <div class="pill-tabs" id="lb-pools">
              ${['bullet', 'blitz', 'rapid', 'daily'].map((tc) => `
                <button type="button" class="${pool === tc ? 'active' : ''}" data-pool="${tc}">${tc.toUpperCase()}</button>
              `).join('')}
            </div>
            <div class="pill-tabs" id="lb-scopes">
              <button type="button" class="${scope === 'global' ? 'active' : ''}" data-scope="global">Global</button>
              <button type="button" class="${scope === 'friends' ? 'active' : ''}" data-scope="friends" ${store.user ? '' : 'disabled'}>Friends</button>
            </div>
          </div>
        </div>

        <div class="row wrap" style="margin-bottom:14px">
          ${(board.ranks || []).map((r) => `
            <span class="badge" style="border-color:${esc(r.color)}55;color:${esc(r.color)}">◆ ${esc(r.name)} (${r.min_rating}${r.max_rating < 9000 ? `–${r.max_rating}` : '+'})</span>
          `).join('')}
        </div>

        <div class="card">
          ${board.entries?.length ? `
            <table class="table">
              <thead>
                <tr><th>#</th><th>Player</th><th>Tier</th><th>Rating</th><th>Games</th><th>W / L / D</th></tr>
              </thead>
              <tbody>
                ${board.entries.map((row) => `
                  <tr>
                    <td class="mono"><strong>#${row.position}</strong></td>
                    <td><a href="#/profile/${encodeURIComponent(row.username)}"><strong>${esc(row.display_name)}</strong> <span class="small faint">@${esc(row.username)}</span></a></td>
                    <td>${rankBadgeHtml(row.rank)}</td>
                    <td class="mono"><strong>${row.rating}${row.provisional ? '<span title="Rating tạm tính (provisional)">?</span>' : ''}</strong></td>
                    <td>${row.games_played}</td>
                    <td class="small muted">${row.wins} / ${row.losses} / ${row.draws}</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          ` : '<div class="empty-state">No ranked players recorded in this bracket yet. Be the first!</div>'}

          <div class="row between" style="margin-top:14px">
            <span class="small faint">Total players: ${board.total || 0}</span>
            <div class="row">
              <button class="btn btn-sm" type="button" id="lb-prev" ${page <= 1 ? 'disabled' : ''}>← Previous</button>
              <span class="small mono">Page ${board.page}</span>
              <button class="btn btn-sm" type="button" id="lb-next" ${(board.page * board.page_size) >= (board.total || 0) ? 'disabled' : ''}>Next →</button>
            </div>
          </div>
        </div>

        ${seasons.length > 1 ? `
          <div class="card" style="margin-top:16px">
            <div class="card-head"><span class="card-title">Season Archive</span></div>
            <div class="row wrap">
              ${seasons.map((s) => `<span class="badge ${s.active ? 'accent' : ''}">${esc(s.name)} (${s.active ? 'Active' : `Ended ${esc(String(s.ends_at).slice(0, 10))}`})</span>`).join('')}
            </div>
          </div>
        ` : ''}
      `;

      qsa('#lb-pools button', view).forEach((b) => b.addEventListener('click', () => { pool = b.dataset.pool; page = 1; load(); }));
      qsa('#lb-scopes button', view).forEach((b) => b.addEventListener('click', () => { scope = b.dataset.scope; page = 1; load(); }));
      qs('#lb-prev', view)?.addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
      qs('#lb-next', view)?.addEventListener('click', () => { page += 1; load(); });
    } catch (err) {
      view.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  }

  await load();
}

// ---------------- Settings & Active Device Sessions ----------------

const BOARD_SWATCHES = [
  { id: 'ocean', label: 'Ocean', light: '#edf1f6', dark: '#6f9bd1' },
  { id: 'forest', label: 'Forest', light: '#eeeed2', dark: '#769656' },
  { id: 'walnut', label: 'Walnut', light: '#f0d9b5', dark: '#b58863' },
  { id: 'neon', label: 'Neon', light: '#d9f7e2', dark: '#245b3c' },
  { id: 'midnight', label: 'Midnight', light: '#cfd8e8', dark: '#3b4a68' },
];

export async function renderSettings(view) {
  setPageMeta('Settings', 'Synced across devices, theme before first paint, and active sessions');
  setCleanup(null);

  const s = store.settings;
  let sessions = [];
  if (store.user) {
    try {
      const res = await api('/api/auth/sessions');
      sessions = res.sessions || [];
    } catch {
      sessions = [];
    }
  }

  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Settings</h2>
        <p>${store.user ? `Synced to your account (@${esc(store.user.username)}) across devices.` : 'Saved in this browser. Sign in to sync across devices.'}</p>
      </div>
      <button class="btn btn-danger" type="button" id="btn-reset-settings">Reset to Defaults</button>
    </div>

    <div class="grid two">
      <div class="card">
        <div class="card-head"><span class="card-title">Appearance & Board</span></div>
        <div class="setting-row">
          <div><strong>Color Theme</strong><p>Applied before first paint with zero flash</p></div>
          <select class="select" id="set-theme" style="width:160px">
            <option value="system" ${s.theme === 'system' ? 'selected' : ''}>System</option>
            <option value="dark" ${s.theme === 'dark' ? 'selected' : ''}>Dark</option>
            <option value="light" ${s.theme === 'light' ? 'selected' : ''}>Light</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Board Colors</strong><p>Choose square palette</p></div>
          <div class="row">
            ${BOARD_SWATCHES.map((sw) => `
              <button type="button" class="theme-swatch ${s.boardTheme === sw.id ? 'active' : ''}" data-board-swatch="${sw.id}" title="${sw.label}">
                <i style="background:${sw.light}"></i><i style="background:${sw.dark}"></i>
              </button>
            `).join('')}
          </div>
        </div>
        <div class="setting-row">
          <div><strong>Piece Set</strong><p>Classic or Neon vector pieces</p></div>
          <select class="select" id="set-pieces" style="width:160px">
            <option value="classic" ${s.pieceSet === 'classic' ? 'selected' : ''}>Classic</option>
            <option value="neon" ${s.pieceSet === 'neon' ? 'selected' : ''}>Neon</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Animations</strong><p>Piece movement speed</p></div>
          <select class="select" id="set-anim" style="width:160px">
            <option value="off" ${s.animationMode === 'off' ? 'selected' : ''}>Off</option>
            <option value="fast" ${s.animationMode === 'fast' ? 'selected' : ''}>Fast</option>
            <option value="normal" ${s.animationMode === 'normal' ? 'selected' : ''}>Normal</option>
            <option value="slow" ${s.animationMode === 'slow' ? 'selected' : ''}>Slow</option>
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Show Coordinates</strong><p>Rank & file labels on board edges</p></div>
          <input type="checkbox" id="set-coords" ${s.showCoordinates !== false ? 'checked' : ''}>
        </div>
        <div class="setting-row">
          <div><strong>Sound & Volume</strong><p>Move, capture, check, and clock alerts</p></div>
          <div class="row">
            <input type="checkbox" id="set-sound" ${s.sound !== false ? 'checked' : ''}>
            <input type="range" id="set-volume" min="0" max="1" step="0.05" value="${Number(s.soundVolume ?? 0.6)}">
          </div>
        </div>
        <div class="setting-row">
          <div><strong>Victory Sound</strong><p>Play a random celebration sound when you win</p></div>
          <input type="checkbox" id="set-win-sound" ${s.winSound !== false ? 'checked' : ''}>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><span class="card-title">Gameplay, Engine & Auto-Match</span></div>
        <div class="setting-row">
          <div><strong>Auto-Queen Promotion</strong><p>Promote pawns to Queen immediately</p></div>
          <input type="checkbox" id="set-autopromote" ${s.autoPromote ? 'checked' : ''}>
        </div>
        <div class="setting-row">
          <div><strong>Premoves</strong><p>Queue a reply during opponent's turn</p></div>
          <input type="checkbox" id="set-premove" ${s.premove !== false ? 'checked' : ''}>
        </div>
        <div class="setting-row">
          <div><strong>Move Confirmation</strong><p>Confirm moves before submitting online</p></div>
          <input type="checkbox" id="set-confirm" ${s.moveConfirm ? 'checked' : ''}>
        </div>
        <div class="setting-row">
          <div><strong>Bot Thinking Speed</strong><p>Human-like thinking rhythm vs instant replies</p></div>
          <select class="select" id="set-botspeed" style="width:175px">
            <option value="instant" ${s.botSpeed === 'instant' ? 'selected' : ''}>Instant (0s)</option>
            <option value="fast" ${s.botSpeed === 'fast' ? 'selected' : ''}>Fast (~0.8s)</option>
            <option value="human" ${s.botSpeed === 'human' ? 'selected' : ''}>Human (0.5–3.5s)</option>
            <option value="slow" ${s.botSpeed === 'slow' ? 'selected' : ''}>Slow (~2–5s)</option>
            <option value="custom" ${s.botSpeed === 'custom' ? 'selected' : ''}>Custom (seconds)</option>
          </select>
        </div>
        <div class="setting-row" id="set-botthink-row" ${s.botSpeed === 'custom' ? '' : 'hidden'}>
          <div><strong>Custom Bot Think Time</strong><p>Target seconds per bot move (±15% natural jitter)</p></div>
          <div class="row">
            <input type="range" id="set-botthink" min="0.5" max="15" step="0.5" value="${Number(s.botThinkSeconds ?? 2.5)}">
            <span class="mono small" id="set-botthink-val" style="min-width:42px;text-align:right">${Number(s.botThinkSeconds ?? 2.5).toFixed(1)}s</span>
          </div>
        </div>
        <div class="setting-row">
          <div><strong>Default Analysis Engine</strong><p>Used for review, hints & puzzles</p></div>
          <select class="select" id="set-engine" style="width:175px">
            <option value="auto" ${s.analysisEngine === 'auto' ? 'selected' : ''}>Auto (Stockfish)</option>
            ${engineOptionsHtml(s.analysisEngine)}
          </select>
        </div>
        <div class="setting-row">
          <div><strong>Auto-Match Defaults</strong><p>Pre-selected queue options</p></div>
          <div class="row">
            <select class="select" id="set-mm-tc" style="width:130px">
              ${['any', 'bullet', 'blitz', 'rapid', 'rapid_10_5', 'daily'].map((tc) => `
                <option value="${tc}" ${s.autoMatchTimeControl === tc ? 'selected' : ''}>${tc}</option>
              `).join('')}
            </select>
            <label class="check-row" style="padding:0">
              <input type="checkbox" id="set-mm-ranked" ${s.autoMatchRanked ? 'checked' : ''}>
              <span class="small">Ranked</span>
            </label>
          </div>
        </div>
      </div>
    </div>

    ${store.user ? `
      <div class="grid two" style="margin-top:16px">
        <div class="card">
          <div class="card-head">
            <span class="card-title">Active Login Sessions (${sessions.length})</span>
            <div class="row">
              <button class="btn btn-sm" type="button" id="btn-logout-others">Sign Out Other Devices</button>
              <button class="btn btn-sm btn-danger" type="button" id="btn-logout-all">Sign Out All</button>
            </div>
          </div>
          ${sessions.map((sess) => `
            <div class="list-card">
              <div class="grow">
                <strong>${esc(sess.device)} ${sess.current ? '<span class="badge accent">This Device</span>' : ''}</strong>
                <div class="small faint">Last active ${esc(relativeTime(sess.last_seen_at))} · ${sess.remember ? 'Remembered (30d)' : 'Browser session'}</div>
              </div>
              ${!sess.current ? `<button class="btn btn-sm btn-danger" type="button" data-revoke-session="${esc(sess.id)}">Revoke</button>` : ''}
            </div>
          `).join('') || '<div class="empty-state">No active sessions.</div>'}
        </div>

        <div class="card">
          <div class="card-head"><span class="card-title">Account & Password</span></div>
          <form id="form-display-name" class="row" style="margin-bottom:14px">
            <input class="input" id="set-display-name" value="${esc(store.user.display_name || '')}" maxlength="40" placeholder="Display name">
            <button class="btn" type="submit">Save Name</button>
          </form>
          <hr class="divider">
          <form id="form-change-pw" class="stack">
            <div class="field">
              <label for="pw-cur">Current Password</label>
              <input class="input" id="pw-cur" type="password" required>
            </div>
            <div class="field">
              <label for="pw-new">New Password (revokes other sessions)</label>
              <input class="input" id="pw-new" type="password" required minlength="8">
            </div>
            <button class="btn btn-primary" type="submit">Change Password</button>
          </form>
        </div>
      </div>
    ` : ''}
  `;

  const bind = (sel, evt, fn) => qs(sel, view)?.addEventListener(evt, fn);
  bind('#set-theme', 'change', (e) => saveSettings({ theme: e.target.value }));
  bind('#set-pieces', 'change', (e) => saveSettings({ pieceSet: e.target.value }));
  bind('#set-anim', 'change', (e) => saveSettings({ animationMode: e.target.value }));
  bind('#set-coords', 'change', (e) => saveSettings({ showCoordinates: e.target.checked }));
  bind('#set-sound', 'change', (e) => saveSettings({ sound: e.target.checked }));
  bind('#set-win-sound', 'change', (e) => saveSettings({ winSound: e.target.checked }));
  bind('#set-volume', 'input', (e) => saveSettings({ soundVolume: Number(e.target.value) }));
  bind('#set-autopromote', 'change', (e) => saveSettings({ autoPromote: e.target.checked }));
  bind('#set-premove', 'change', (e) => saveSettings({ premove: e.target.checked }));
  bind('#set-confirm', 'change', (e) => saveSettings({ moveConfirm: e.target.checked }));
  bind('#set-botspeed', 'change', (e) => {
    const val = e.target.value;
    const customRow = qs('#set-botthink-row', view);
    if (customRow) customRow.hidden = val !== 'custom';
    saveSettings({ botSpeed: val });
  });
  bind('#set-botthink', 'input', (e) => {
    const secs = Number(e.target.value);
    const label = qs('#set-botthink-val', view);
    if (label) label.textContent = `${secs.toFixed(1)}s`;
    saveSettings({ botThinkSeconds: secs });
  });
  bind('#set-engine', 'change', (e) => saveSettings({ analysisEngine: e.target.value }));
  bind('#set-mm-tc', 'change', (e) => saveSettings({ autoMatchTimeControl: e.target.value }));
  bind('#set-mm-ranked', 'change', (e) => saveSettings({ autoMatchRanked: e.target.checked }));

  qsa('[data-board-swatch]', view).forEach((btn) => {
    btn.addEventListener('click', () => {
      qsa('[data-board-swatch]', view).forEach((b) => b.classList.toggle('active', b === btn));
      saveSettings({ boardTheme: btn.dataset.boardSwatch });
    });
  });

  bind('#btn-reset-settings', 'click', async () => {
    const ok = await confirmDialog('Reset Settings', 'Restore all appearance, board, and matchmaking preferences to defaults?', 'Reset');
    if (!ok) return;
    if (store.user) {
      const res = await post('/api/settings/reset', {});
      applyServerSettingsBundle(res.settings, res.timestamps);
    } else {
      window.localStorage.removeItem('neon_chess:settings');
      window.localStorage.removeItem('neon_chess:settings_timestamps');
      window.location.reload();
      return;
    }
    toast('Settings reset to defaults.', 'success');
    renderSettings(view);
  });

  qsa('[data-revoke-session]', view).forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        await del(`/api/auth/sessions/${encodeURIComponent(btn.dataset.revokeSession)}`);
        toast('Session revoked.', 'info');
        renderSettings(view);
      } catch (err) {
        showError(err);
      }
    });
  });

  bind('#btn-logout-others', 'click', async () => {
    try {
      const res = await post('/api/auth/logout-all', { keep_current: true });
      toast(`Signed out ${res.revoked} other session(s).`, 'success');
      renderSettings(view);
    } catch (err) {
      showError(err);
    }
  });

  bind('#btn-logout-all', 'click', async () => {
    const ok = await confirmDialog('Sign Out Everywhere', 'Sign out all active devices including this browser?', 'Sign Out All');
    if (!ok) return;
    await post('/api/auth/logout-all', { keep_current: false });
    await refreshSession();
    navigate('login');
  });

  bind('#form-display-name', 'submit', async (e) => {
    e.preventDefault();
    try {
      await patch('/api/auth/profile', { display_name: qs('#set-display-name', view).value.trim() });
      await refreshSession();
      toast('Display name updated.', 'success');
    } catch (err) {
      showError(err);
    }
  });

  bind('#form-change-pw', 'submit', async (e) => {
    e.preventDefault();
    try {
      const res = await post('/api/auth/change-password', {
        current_password: qs('#pw-cur', view).value,
        new_password: qs('#pw-new', view).value,
        keep_current: true,
      });
      qs('#pw-cur', view).value = '';
      qs('#pw-new', view).value = '';
      toast(res.message || 'Password updated.', 'success');
      renderSettings(view);
    } catch (err) {
      showError(err);
    }
  });
}
