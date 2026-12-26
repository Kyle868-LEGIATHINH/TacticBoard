// Admin & Moderator Panel (/admin and #/admin).
// Every action is enforced on the server (403 for non-staff) and recorded in audit_log.
// Dangerous actions prompt for admin password re-authentication.

import { api, del, post, put } from './api.js';
import {
  closeModal,
  esc,
  openModal,
  qs,
  qsa,
  relativeTime,
  setPageMeta,
  showError,
  spinner,
  toast,
} from './core.js';
import { setCleanup, store } from './state.js';

function promptActionModal({ title, description = '', requirePassword = false, extraFieldsHtml = '', confirmLabel = 'Confirm' }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };
    openModal({
      title,
      width: 480,
      onClose: () => finish(null),
      body: `
        <form id="admin-modal-form" class="stack">
          ${description ? `<p class="small muted">${esc(description)}</p>` : ''}
          ${extraFieldsHtml}
          <div class="field">
            <label for="adm-reason">Mandatory Audit Reason</label>
            <input class="input" id="adm-reason" required minlength="3" maxlength="300" placeholder="Reason recorded in audit_log">
          </div>
          ${requirePassword ? `
            <div class="field">
              <label for="adm-reauth-pw">Re-enter Admin Password</label>
              <input class="input" id="adm-reauth-pw" type="password" required autocomplete="current-password" placeholder="Required for dangerous action">
            </div>
          ` : ''}
        </form>
      `,
      footer: `
        <button class="btn" type="button" data-modal-close>Cancel</button>
        <button class="btn btn-primary" type="button" id="adm-modal-submit">${esc(confirmLabel)}</button>
      `,
    });
    const root = document.getElementById('modal-root');
    const submit = () => {
      const reason = qs('#adm-reason', root)?.value.trim() || '';
      if (reason.length < 3) {
        toast('Please enter a reason (at least 3 characters).', 'error');
        return;
      }
      const admin_password = requirePassword ? (qs('#adm-reauth-pw', root)?.value || '') : '';
      if (requirePassword && !admin_password) {
        toast('Admin password is required.', 'error');
        return;
      }
      const extras = {};
      qsa('[data-extra-field]', root).forEach((el) => {
        extras[el.dataset.extraField] = el.value;
      });
      finish({ reason, admin_password, ...extras });
      closeModal();
    };
    qs('#adm-modal-submit', root)?.addEventListener('click', submit);
    qs('#admin-modal-form', root)?.addEventListener('submit', (e) => {
      e.preventDefault();
      submit();
    });
  });
}

export async function renderAdmin(view) {
  setPageMeta('Admin Panel', 'Moderation, live games, result reversals, feature flags & audit log');
  setCleanup(null);

  const role = store.user?.role || 'user';
  const isAdmin = role === 'admin';

  view.innerHTML = spinner('Verifying staff permissions…');
  let stats;
  try {
    stats = await api('/api/admin/stats');
  } catch (err) {
    view.innerHTML = `
      <div class="card" style="max-width:540px;margin:40px auto;text-align:center">
        <h2 style="margin-bottom:8px">403 · Access Restricted</h2>
        <p class="muted">${esc(err.message || 'Administrator or moderator privileges are required to view /admin.')}</p>
        <div style="margin-top:16px"><a class="btn btn-primary" href="#/home">Return Home</a></div>
      </div>
    `;
    return;
  }

  let tab = 'overview';
  let userQuery = '';

  async function renderTab() {
    const body = qs('#admin-tab-body', view);
    if (!body) return;
    body.innerHTML = spinner('Loading…');

    try {
      if (tab === 'overview') {
        stats = await api('/api/admin/stats');
        const flags = stats.feature_flags || {};
        body.innerHTML = `
          <div class="grid four">
            <div class="stat-tile"><strong>${stats.users_total}</strong><span>Users (${stats.guests_total} guests)</span></div>
            <div class="stat-tile"><strong>${stats.active_online_games}</strong><span>Active Online Games (${stats.games_total} total)</span></div>
            <div class="stat-tile"><strong>${stats.queue_size}</strong><span>Players in Matchmaking Queue</span></div>
            <div class="stat-tile"><strong>${stats.open_reports} / ${stats.flagged_games}</strong><span>Open Reports / Fair-Play Flags</span></div>
          </div>

          <div class="grid two" style="margin-top:16px">
            <div class="card">
              <div class="card-head">
                <span class="card-title">Feature Flags</span>
                <span class="badge">${esc(stats.dialect)} · schema v${stats.schema_version}</span>
              </div>
              ${Object.entries(flags).map(([name, enabled]) => `
                <div class="setting-row">
                  <div>
                    <strong class="mono">${esc(name)}</strong>
                    <p>${name === 'admin_cheat_mode'
                      ? (enabled ? 'ON — Admin-only Cheat/Assist (best move + eval bar) enabled' : 'OFF — Cheat/Assist disabled for everyone')
                      : (enabled ? 'Enabled' : 'Disabled')}</p>
                  </div>
                  <button class="btn btn-sm ${enabled ? 'btn-primary' : ''}" type="button" data-toggle-flag="${esc(name)}" data-current="${enabled ? '1' : '0'}" ${isAdmin ? '' : 'disabled'}>
                    ${enabled ? 'ON' : 'OFF'}
                  </button>
                </div>
              `).join('')}
            </div>

            <div class="card">
              <div class="card-head">
                <span class="card-title">Seasons & Soft Reset</span>
                <span class="badge accent">${esc(stats.active_season?.name || 'Season 1')}</span>
              </div>
              <p class="small muted" style="margin-bottom:12px">Starting a new season archives the current season and applies the configured soft rating reset toward 1200.</p>
              <form id="form-new-season" class="stack">
                <input class="input" id="season-name" placeholder="e.g. Season 2 — Winter" required ${isAdmin ? '' : 'disabled'}>
                <input class="input" id="season-ends" placeholder="Ends ISO (e.g. 2027-04-01T00:00:00Z)" value="2027-04-01T00:00:00+00:00" ${isAdmin ? '' : 'disabled'}>
                <button class="btn btn-primary" type="submit" ${isAdmin ? '' : 'disabled'}>Start New Season</button>
              </form>
            </div>
          </div>
        `;

        qsa('[data-toggle-flag]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const name = btn.dataset.toggleFlag;
            const next = btn.dataset.current !== '1';
            try {
              const res = await put(`/api/admin/feature-flags/${encodeURIComponent(name)}`, {
                enabled: next,
                reason: `Toggled ${name} to ${next} from Admin Panel`,
              });
              if (res?.feature_flags) store.featureFlags = res.feature_flags;
              else store.featureFlags = { ...(store.featureFlags || {}), [name]: next };
              toast(`Updated ${name} = ${next}`, 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qs('#form-new-season', body)?.addEventListener('submit', async (e) => {
          e.preventDefault();
          try {
            await post('/api/admin/seasons', {
              name: qs('#season-name', body).value.trim(),
              ends_at: qs('#season-ends', body).value.trim(),
            });
            toast('New season started and soft reset applied.', 'success');
            renderTab();
          } catch (err) {
            showError(err);
          }
        });
      } else if (tab === 'users') {
        const res = await api(`/api/admin/users?q=${encodeURIComponent(userQuery)}&page=1&page_size=40`);
        const userMap = new Map((res.users || []).map((u) => [Number(u.id), u]));
        body.innerHTML = `
          <div class="card">
            <form id="admin-user-search" class="search-row" style="margin-bottom:14px">
              <input class="input" id="admin-user-q" value="${esc(userQuery)}" placeholder="Search username, display name${isAdmin ? ', or email' : ''}…">
              <button class="btn btn-primary" type="submit">Search</button>
            </form>
            <table class="table">
              <thead>
                <tr><th>ID</th><th>User</th>${isAdmin ? '<th>Email</th>' : ''}<th>Role</th><th>Rapid</th><th>Status</th><th>Actions</th></tr>
              </thead>
              <tbody>
                ${(res.users || []).map((u) => {
                  const statusBadges = [];
                  if (u.banned_until) statusBadges.push('<span class="badge danger">Banned</span>');
                  if (u.suspended_until) statusBadges.push('<span class="badge warn">Suspended</span>');
                  if (u.muted_until) statusBadges.push('<span class="badge">Muted</span>');
                  if (!statusBadges.length) statusBadges.push('<span class="badge accent">Active</span>');
                  const rapidDetail = u.ratings_detail?.rapid;
                  const rapidVal = rapidDetail?.rating ?? u.ratings?.rapid ?? u.elo;
                  const rapidProv = rapidDetail ? Boolean(rapidDetail.provisional) : false;
                  return `
                    <tr>
                      <td class="mono">#${u.id}</td>
                      <td><strong>${esc(u.display_name)}</strong> <span class="small faint">@${esc(u.username)}${u.is_guest ? ' (guest)' : ''}</span></td>
                      ${isAdmin ? `<td class="small mono">${esc(u.email || '—')}</td>` : ''}
                      <td><span class="badge ${u.role === 'admin' ? 'purple' : u.role === 'subadmin' ? 'warn' : u.role === 'moderator' ? 'blue' : ''}">${esc(u.role)}</span></td>
                      <td class="mono">${rapidVal}${rapidProv ? '<span title="Provisional rating (tạm tính)">?</span>' : ''}</td>
                      <td>${statusBadges.join(' ')}</td>
                      <td>
                        <div class="row wrap" style="gap:4px">
                          <button class="btn btn-sm" type="button" data-mod-user="${u.id}" data-mod-kind="${u.suspended_until ? 'unsuspend' : 'suspend'}">${u.suspended_until ? 'Unsuspend' : 'Suspend'}</button>
                          <button class="btn btn-sm btn-danger" type="button" data-mod-user="${u.id}" data-mod-kind="${u.banned_until ? 'unban' : 'ban'}">${u.banned_until ? 'Unban' : 'Ban'}</button>
                          <button class="btn btn-sm" type="button" data-mod-user="${u.id}" data-mod-kind="${u.muted_until ? 'unmute' : 'mute'}">${u.muted_until ? 'Unmute' : 'Mute'}</button>
                          <button class="btn btn-sm" type="button" data-adj-rating="${u.id}">Adjust Elo</button>
                          ${isAdmin ? `
                            <button class="btn btn-sm" type="button" data-reset-rating="${u.id}">Reset Elo</button>
                            <button class="btn btn-sm" type="button" data-role-user="${u.id}" data-cur-role="${esc(u.role)}">Role</button>
                            <button class="btn btn-sm btn-danger" type="button" data-del-user="${u.id}">Delete</button>
                          ` : ''}
                        </div>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
        `;

        qs('#admin-user-search', body)?.addEventListener('submit', (e) => {
          e.preventDefault();
          userQuery = qs('#admin-user-q', body).value.trim();
          renderTab();
        });

        qsa('[data-mod-user]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.modUser);
            const kind = btn.dataset.modKind;
            const needDur = ['suspend', 'mute'].includes(kind);
            const resModal = await promptActionModal({
              title: `${kind.toUpperCase()} User #${uid}`,
              extraFieldsHtml: needDur ? `
                <div class="field">
                  <label>Duration (hours)</label>
                  <input class="input" type="number" value="24" min="1" max="8760" data-extra-field="duration_hours">
                </div>
              ` : '',
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/users/${uid}/moderate`, {
                kind,
                reason: resModal.reason,
                duration_hours: resModal.duration_hours ? Number(resModal.duration_hours) : undefined,
              });
              toast(`Action '${kind}' applied to user #${uid}.`, 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        const RATING_STATUS_INFO = {
          new: { label: 'Tài khoản mới (RD 350)', hint: 'Thắng +40→+140 · Hòa ±20–60 · Thua -40→-140', prov: 'true' },
          unstable: { label: 'Rating chưa ổn định (RD 210)', hint: 'Thắng +20→+70 · Hòa ±10–30 · Thua -20→-70', prov: 'true' },
          moderate: { label: 'Đã chơi tương đối nhiều (RD 100)', hint: 'Thắng +8→+25 · Hòa ±5 · Thua -8→-25', prov: 'false' },
          stable: { label: 'Rating ổn định (RD 60)', hint: 'Thắng +5→+15 · Hòa ±3 · Thua -5→-15', prov: 'false' },
          returning: { label: 'Lâu ngày quay lại (RD 280)', hint: 'Có thể tăng/giảm mạnh và biến động khi hòa', prov: 'true' },
        };

        qsa('[data-adj-rating]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.adjRating);
            const targetUser = userMap.get(uid);
            const detail = targetUser?.ratings_detail || {};
            const rapidInfo = detail.rapid || {
              rating: targetUser?.ratings?.rapid ?? targetUser?.elo ?? 100,
              provisional: true,
              rating_status: 'new',
            };
            const curStatus = rapidInfo.rating_status || (rapidInfo.provisional ? 'new' : 'moderate');
            const modalPromise = promptActionModal({
              title: `Adjust Rating · User #${uid}`,
              description: 'Chỉnh Elo, Tình trạng tài khoản (mức cộng/trừ ELO theo Glicko-2) và dấu tạm tính (?).',
              extraFieldsHtml: `
                <div class="grid two">
                  <div class="field">
                    <label>Pool</label>
                    <select class="select" id="adm-adj-pool" data-extra-field="time_control">
                      <option value="rapid">Rapid</option><option value="blitz">Blitz</option>
                      <option value="bullet">Bullet</option><option value="daily">Daily</option>
                    </select>
                  </div>
                  <div class="field">
                    <label>New Rating</label>
                    <input class="input" id="adm-adj-rating" type="number" value="${rapidInfo.rating}" min="100" max="3500" data-extra-field="new_rating">
                  </div>
                </div>
                <div class="field">
                  <label>Tình trạng tài khoản (mức cộng/trừ ELO)</label>
                  <select class="select" id="adm-adj-status" data-extra-field="rating_status">
                    ${Object.entries(RATING_STATUS_INFO).map(([k, info]) => `
                      <option value="${k}" ${curStatus === k ? 'selected' : ''}>${esc(info.label)}</option>
                    `).join('')}
                  </select>
                  <small class="muted" id="adm-adj-status-hint" style="display:block;margin-top:4px">${esc(RATING_STATUS_INFO[curStatus]?.hint || '')}</small>
                </div>
                <div class="field">
                  <label>Provisional Status (?)</label>
                  <select class="select" id="adm-adj-prov" data-extra-field="provisional">
                    <option value="true" ${rapidInfo.provisional ? 'selected' : ''}>Provisional (?) — Tạm tính (ON)</option>
                    <option value="false" ${!rapidInfo.provisional ? 'selected' : ''}>Confirmed (no ?) — Chính thức (OFF)</option>
                  </select>
                </div>
              `,
            });
            const modalRoot = document.getElementById('modal-root');
            const poolSel = modalRoot?.querySelector('#adm-adj-pool');
            const ratingInp = modalRoot?.querySelector('#adm-adj-rating');
            const statusSel = modalRoot?.querySelector('#adm-adj-status');
            const statusHint = modalRoot?.querySelector('#adm-adj-status-hint');
            const provSel = modalRoot?.querySelector('#adm-adj-prov');
            statusSel?.addEventListener('change', () => {
              const info = RATING_STATUS_INFO[statusSel.value];
              if (statusHint) statusHint.textContent = info?.hint || '';
              if (info && provSel) provSel.value = info.prov;
            });
            poolSel?.addEventListener('change', () => {
              const info = detail[poolSel.value];
              if (info && ratingInp) ratingInp.value = String(info.rating);
              if (info && provSel) provSel.value = info.provisional ? 'true' : 'false';
              if (info && statusSel) {
                const st = info.rating_status || (info.provisional ? 'new' : 'moderate');
                statusSel.value = st;
                if (statusHint) statusHint.textContent = RATING_STATUS_INFO[st]?.hint || '';
              }
            });
            const resModal = await modalPromise;
            if (!resModal) return;
            try {
              const payload = {
                time_control: resModal.time_control,
                new_rating: Number(resModal.new_rating),
                rating_status: resModal.rating_status,
                reason: resModal.reason,
              };
              if (resModal.provisional === 'true') payload.provisional = true;
              else if (resModal.provisional === 'false') payload.provisional = false;
              await post(`/api/admin/users/${uid}/rating/adjust`, payload);
              toast('Rating and account status updated.', 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-reset-rating]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.resetRating);
            const resModal = await promptActionModal({
              title: `Reset Rating · User #${uid}`,
              description: 'Resets rating and RD to initial placement values (1200). Requires admin password.',
              requirePassword: true,
              extraFieldsHtml: `
                <div class="field">
                  <label>Pool</label>
                  <select class="select" data-extra-field="time_control">
                    <option value="rapid">Rapid</option><option value="blitz">Blitz</option>
                    <option value="bullet">Bullet</option><option value="daily">Daily</option>
                  </select>
                </div>
              `,
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/users/${uid}/rating/reset`, resModal);
              toast('Rating reset.', 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-role-user]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.roleUser);
            const cur = btn.dataset.curRole;
            const resModal = await promptActionModal({
              title: `Change Role · User #${uid}`,
              requirePassword: true,
              extraFieldsHtml: `
                <div class="field">
                  <label>New Role</label>
                  <select class="select" data-extra-field="role">
                    <option value="user" ${cur === 'user' ? 'selected' : ''}>user</option>
                    <option value="moderator" ${cur === 'moderator' ? 'selected' : ''}>moderator</option>
                    <option value="subadmin" ${cur === 'subadmin' ? 'selected' : ''}>subadmin (less than admin)</option>
                    <option value="admin" ${cur === 'admin' ? 'selected' : ''}>admin (full access)</option>
                  </select>
                </div>
              `,
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/users/${uid}/role`, resModal);
              toast('Role updated.', 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-del-user]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.delUser);
            const resModal = await promptActionModal({
              title: `Delete Account · User #${uid}`,
              description: 'Permanently deletes this account and revokes all sessions.',
              requirePassword: true,
              confirmLabel: 'Delete Account',
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/users/${uid}/delete`, resModal);
              toast(`User #${uid} deleted.`, 'info');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });
      } else if (tab === 'games') {
        const [liveRes, recentRes] = await Promise.all([
          api('/api/admin/games/live'),
          api('/api/admin/games/recent'),
        ]);
        body.innerHTML = `
          <div class="stack">
            <div class="card">
              <div class="card-head"><span class="card-title">Live Online Games (${liveRes.games?.length || 0})</span></div>
              ${liveRes.games?.length ? `
                <table class="table">
                  <thead><tr><th>ID</th><th>Players</th><th>Control</th><th>Moves</th><th>Action</th></tr></thead>
                  <tbody>
                    ${liveRes.games.map((g) => `
                      <tr>
                        <td class="mono">#${g.id}</td>
                        <td><strong>${esc(g.white_name)}</strong> vs <strong>${esc(g.black_name)}</strong></td>
                        <td>${esc(g.time_control)} · ${g.rated ? 'Ranked' : 'Casual'}</td>
                        <td>${g.move_number}</td>
                        <td><button class="btn btn-sm btn-danger" type="button" data-cancel-game="${g.id}">Cancel Game</button></td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">No live online games right now.</div>'}
            </div>

            <div class="card">
              <div class="card-head"><span class="card-title">Recent & Fair-Play Flagged Games</span></div>
              ${recentRes.games?.length ? `
                <table class="table">
                  <thead><tr><th>ID</th><th>Players</th><th>Result</th><th>Fair-Play Flag</th><th>Actions</th></tr></thead>
                  <tbody>
                    ${recentRes.games.map((g) => `
                      <tr>
                        <td class="mono">#${g.id}</td>
                        <td>${esc(g.white_name)} vs ${esc(g.black_name)} <span class="small faint">(${g.rated ? 'Ranked' : 'Casual'})</span></td>
                        <td><span class="badge">${esc(g.result)}</span> <span class="small faint">${esc(g.result_reason || g.status)}</span></td>
                        <td>${g.fair_play_flag ? `<span class="badge danger">Flagged: ${esc(g.fair_play_reason)}</span>` : '<span class="small faint">—</span>'}</td>
                        <td>
                          <div class="row wrap" style="gap:4px">
                            ${isAdmin && g.status !== 'active' && g.result_reason !== 'reversed' ? `
                              <button class="btn btn-sm btn-danger" type="button" data-reverse-game="${g.id}">Reverse Result</button>
                            ` : ''}
                            ${g.fair_play_flag ? `<button class="btn btn-sm" type="button" data-clear-flag="${g.id}">Clear Flag</button>` : ''}
                          </div>
                        </td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">No online games recorded yet.</div>'}
            </div>
          </div>
        `;

        qsa('[data-cancel-game]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const gid = Number(btn.dataset.cancelGame);
            const resModal = await promptActionModal({
              title: `Cancel Live Game #${gid}`,
              description: 'Aborts the game immediately with no rating change.',
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/games/${gid}/cancel`, { reason: resModal.reason });
              toast(`Game #${gid} cancelled.`, 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-reverse-game]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const gid = Number(btn.dataset.reverseGame);
            const resModal = await promptActionModal({
              title: `Reverse Result & Restore Ratings · Game #${gid}`,
              description: 'Restores both players’ ratings from rating_history and marks the game reversed.',
              requirePassword: true,
              confirmLabel: 'Reverse Result',
            });
            if (!resModal) return;
            try {
              await post(`/api/admin/games/${gid}/reverse`, resModal);
              toast(`Game #${gid} result reversed and ratings restored.`, 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-clear-flag]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const gid = Number(btn.dataset.clearFlag);
            try {
              await post(`/api/admin/games/${gid}/clear-flag`, { reason: 'Reviewed manually by staff' });
              toast('Fair-play flag cleared.', 'info');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });
      } else if (tab === 'moderation') {
        const [queueRes, afkRes, repRes] = await Promise.all([
          api('/api/admin/queue'),
          api('/api/admin/afk'),
          api('/api/admin/reports?status=open'),
        ]);
        body.innerHTML = `
          <div class="stack">
            <div class="card">
              <div class="card-head"><span class="card-title">Matchmaking Queue (${queueRes.queue?.length || 0})</span></div>
              ${queueRes.queue?.length ? `
                <table class="table">
                  <thead><tr><th>User</th><th>Control</th><th>Mode</th><th>Rating</th><th>Wait</th></tr></thead>
                  <tbody>
                    ${queueRes.queue.map((q) => `
                      <tr>
                        <td><strong>${esc(q.display_name)}</strong> <span class="small faint">@${esc(q.username)}</span></td>
                        <td>${esc(q.time_control)}</td>
                        <td>${q.ranked ? 'Ranked' : 'Casual'}</td>
                        <td class="mono">${q.rating}</td>
                        <td>${q.waiting_seconds}s</td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">Queue is currently empty.</div>'}
            </div>

            <div class="card">
              <div class="card-head"><span class="card-title">Open Player Reports (${repRes.reports?.length || 0})</span></div>
              ${repRes.reports?.length ? `
                <table class="table">
                  <thead><tr><th>ID</th><th>Target</th><th>Category</th><th>Details</th><th>Actions</th></tr></thead>
                  <tbody>
                    ${repRes.reports.map((r) => `
                      <tr>
                        <td class="mono">#${r.id}</td>
                        <td>@${esc(r.target_username)} ${r.game_id ? `<span class="small faint">(game #${r.game_id})</span>` : ''}</td>
                        <td><span class="badge warn">${esc(r.category)}</span></td>
                        <td class="small">${esc(r.details || '—')}</td>
                        <td>
                          <div class="row" style="gap:4px">
                            <button class="btn btn-sm btn-primary" type="button" data-resolve-rep="${r.id}" data-rep-status="resolved">Resolve</button>
                            <button class="btn btn-sm" type="button" data-resolve-rep="${r.id}" data-rep-status="dismissed">Dismiss</button>
                          </div>
                        </td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">No open reports.</div>'}
            </div>

            <div class="card">
              <div class="card-head"><span class="card-title">AFK & Abandonment Records (${afkRes.records?.length || 0})</span></div>
              ${afkRes.records?.length ? `
                <table class="table">
                  <thead><tr><th>User</th><th>Kind</th><th>Escalation</th><th>Penalty</th><th>When</th><th>Action</th></tr></thead>
                  <tbody>
                    ${afkRes.records.map((a) => `
                      <tr>
                        <td><strong>@${esc(a.username)}</strong> (#${a.user_id})</td>
                        <td>${esc(a.kind)}</td>
                        <td><span class="badge warn">${esc(a.action_taken)}</span></td>
                        <td>${a.penalty_points ? `-${a.penalty_points}` : '0'}</td>
                        <td class="small faint">${esc(relativeTime(a.created_at))}</td>
                        <td><button class="btn btn-sm" type="button" data-clear-afk="${a.user_id}">Clear User AFK</button></td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">No active AFK records.</div>'}
            </div>
          </div>
        `;

        qsa('[data-resolve-rep]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const rid = Number(btn.dataset.resolveRep);
            const status = btn.dataset.repStatus;
            const resModal = await promptActionModal({ title: `${status.toUpperCase()} Report #${rid}` });
            if (!resModal) return;
            try {
              await post(`/api/admin/reports/${rid}/resolve`, { status, resolution_note: resModal.reason });
              toast(`Report #${rid} ${status}.`, 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });

        qsa('[data-clear-afk]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            const uid = Number(btn.dataset.clearAfk);
            const resModal = await promptActionModal({ title: `Clear AFK Records · User #${uid}` });
            if (!resModal) return;
            try {
              await post(`/api/admin/afk/${uid}/clear`, { reason: resModal.reason });
              toast('AFK records and cooldown cleared.', 'success');
              renderTab();
            } catch (err) {
              showError(err);
            }
          });
        });
      } else if (tab === 'audit') {
        const [annRes, auditRes] = await Promise.all([
          api('/api/admin/announcements?active_only=false'),
          api('/api/admin/audit-log?limit=100'),
        ]);
        body.innerHTML = `
          <div class="stack">
            <div class="card">
              <div class="card-head"><span class="card-title">Site Announcements</span></div>
              <form id="form-new-ann" class="grid four" style="margin-bottom:14px">
                <input class="input" id="ann-title" placeholder="Announcement title" required>
                <input class="input" id="ann-body" placeholder="Message body" required>
                <select class="select" id="ann-level">
                  <option value="info">info</option><option value="warning">warning</option><option value="critical">critical</option>
                </select>
                <button class="btn btn-primary" type="submit">Post Announcement</button>
              </form>
              ${(annRes.announcements || []).map((a) => `
                <div class="list-card">
                  <div class="grow">
                    <strong>${esc(a.title)}</strong> <span class="badge ${a.active ? 'accent' : ''}">${a.active ? 'Active' : 'Inactive'}</span>
                    <div class="small muted">${esc(a.body)}</div>
                  </div>
                  ${a.active ? `<button class="btn btn-sm btn-danger" type="button" data-del-ann="${a.id}">Deactivate</button>` : ''}
                </div>
              `).join('') || '<div class="empty-state">No announcements posted.</div>'}
            </div>

            <div class="card">
              <div class="card-head"><span class="card-title">Append-Only Audit Log (${auditRes.entries?.length || 0})</span></div>
              ${auditRes.entries?.length ? `
                <table class="table">
                  <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Reason</th></tr></thead>
                  <tbody>
                    ${auditRes.entries.map((e) => `
                      <tr>
                        <td class="small faint">${esc(relativeTime(e.created_at))}</td>
                        <td><strong>@${esc(e.actor_username)}</strong> <span class="small faint">(${esc(e.actor_role)})</span></td>
                        <td class="mono">${esc(e.action)}</td>
                        <td class="mono">${esc(e.target_type)}:${esc(e.target_id)}</td>
                        <td class="small">${esc(e.reason)}</td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
              ` : '<div class="empty-state">Audit log is empty.</div>'}
            </div>
          </div>
        `;

        qs('#form-new-ann', body)?.addEventListener('submit', async (e) => {
          e.preventDefault();
          try {
            await post('/api/admin/announcements', {
              title: qs('#ann-title', body).value.trim(),
              body: qs('#ann-body', body).value.trim(),
              level: qs('#ann-level', body).value,
            });
            toast('Announcement published.', 'success');
            renderTab();
          } catch (err) {
            showError(err);
          }
        });

        qsa('[data-del-ann]', body).forEach((btn) => {
          btn.addEventListener('click', async () => {
            await del(`/api/admin/announcements/${btn.dataset.delAnn}`);
            toast('Announcement deactivated.', 'info');
            renderTab();
          });
        });
      }
    } catch (err) {
      body.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  }

  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Admin & Moderation Panel</h2>
        <p>Signed in as <strong>@${esc(store.user?.username)}</strong> (${esc(role)}). All actions are logged permanently.</p>
      </div>
      <div class="pill-tabs" id="admin-tabs">
        <button type="button" class="active" data-adm-tab="overview">Overview & Flags</button>
        <button type="button" data-adm-tab="users">Users</button>
        <button type="button" data-adm-tab="games">Live Games & Reversals</button>
        <button type="button" data-adm-tab="moderation">Queue, AFK & Reports</button>
        <button type="button" data-adm-tab="audit">Announcements & Audit</button>
      </div>
    </div>
    <div id="admin-tab-body"></div>
  `;

  qsa('#admin-tabs button', view).forEach((btn) => {
    btn.addEventListener('click', () => {
      tab = btn.dataset.admTab;
      qsa('#admin-tabs button', view).forEach((b) => b.classList.toggle('active', b === btn));
      renderTab();
    });
  });

  await renderTab();
}
