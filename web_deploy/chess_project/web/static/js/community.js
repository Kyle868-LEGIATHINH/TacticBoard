// Community page: leaderboard, friends, clubs and classes.

import { api, post, del } from './api.js';
import {
  esc,
  openModal,
  closeModal,
  qs,
  qsa,
  setPageMeta,
  showError,
  toast,
} from './core.js';
import { setCleanup, store } from './state.js';

export async function renderCommunity(view) {
  setPageMeta('Cộng đồng', 'Bạn bè, câu lạc bộ, lớp học và bảng xếp hạng');
  view.innerHTML = `
    <div class="page-head">
      <div>
        <h2>Cộng đồng</h2>
        <p>Kết bạn, tham gia câu lạc bộ, lớp học và theo dõi bảng xếp hạng Elo.</p>
      </div>
      <div class="pill-tabs" id="community-tabs">
        <button type="button" class="active" data-community-tab="overview">Tổng quan</button>
        <button type="button" data-community-tab="friends">Bạn bè</button>
        <button type="button" data-community-tab="clubs">Câu lạc bộ</button>
        <button type="button" data-community-tab="classes">Lớp học</button>
      </div>
    </div>
    <div id="community-content"></div>
  `;

  const content = qs('#community-content', view);
  let overview = null;

  async function loadOverview() {
    try {
      overview = await api('/api/community/overview');
      const leaderboard = overview.leaderboard || [];
      const clubs = overview.clubs || [];
      content.innerHTML = `
        <div class="grid two">
          <div class="card">
            <div class="card-head"><span class="card-title">Bảng xếp hạng Elo</span><span class="badge">${leaderboard.length} kỳ thủ</span></div>
            ${leaderboard.length ? `
              <table class="table">
                <thead><tr><th>#</th><th>Kỳ thủ</th><th>Elo</th><th>Mô hình gốc</th><th>Stockfish</th></tr></thead>
                <tbody>${leaderboard.map((user, index) => `
                  <tr>
                    <td>${index + 1}</td>
                    <td><a href="#/profile/${encodeURIComponent(user.username)}" style="color:var(--accent)">${esc(user.display_name || user.username)}</a></td>
                    <td class="mono">${user.elo}</td>
                    <td class="mono">${user.elo_original}</td>
                    <td class="mono">${user.elo_stockfish}</td>
                  </tr>
                `).join('')}</tbody>
              </table>
            ` : '<div class="empty-state">Chưa có kỳ thủ nào. Hãy đăng ký tài khoản đầu tiên.</div>'}
          </div>
          <div class="stack">
            <div class="card">
              <div class="card-head"><span class="card-title">Tìm kỳ thủ</span></div>
              <div class="search-row">
                <input class="input" id="user-search" placeholder="Tên đăng nhập hoặc tên hiển thị…">
                <button class="btn btn-sm" id="btn-user-search" type="button">Tìm</button>
              </div>
              <div id="user-search-results" style="margin-top:10px"></div>
            </div>
            <div class="card">
              <div class="card-head"><span class="card-title">Câu lạc bộ nổi bật</span><span class="badge">${clubs.length}</span></div>
              ${clubs.slice(0, 4).map((club) => `
                <div class="list-card"><div class="grow"><strong>${esc(club.name)}</strong><small>${esc(club.description || '')}</small></div><span class="badge">${club.members?.length || 0} thành viên</span></div>
              `).join('') || '<p class="small muted">Chưa có câu lạc bộ.</p>'}
            </div>
          </div>
        </div>
      `;
      qs('#btn-user-search', content)?.addEventListener('click', searchUsers);
      qs('#user-search', content)?.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') searchUsers();
      });
    } catch (error) {
      showError(error);
    }
  }

  async function searchUsers() {
    const query = qs('#user-search', content).value.trim();
    const box = qs('#user-search-results', content);
    try {
      const data = await api(`/api/community/users?q=${encodeURIComponent(query)}`);
      const users = data.users || [];
      box.innerHTML = users.map((user) => `
        <div class="list-card">
          <div class="grow"><strong>${esc(user.display_name || user.username)}</strong><small>@${esc(user.username)} · Elo ${user.elo}</small></div>
          <button class="btn btn-sm" type="button" data-add-friend="${user.id}">Kết bạn</button>
        </div>
      `).join('') || '<p class="small muted">Không tìm thấy người dùng.</p>';
      qsa('[data-add-friend]', box).forEach((button) => {
        button.addEventListener('click', async () => {
          if (!store.user) {
            toast('Hãy đăng nhập để kết bạn.', 'info');
            return;
          }
          try {
            const result = await post(`/api/community/friends/${button.dataset.addFriend}`, {});
            toast(result.message || 'Đã gửi lời mời kết bạn.', 'success');
          } catch (error) {
            showError(error);
          }
        });
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadFriends() {
    if (!store.user) {
      content.innerHTML = '<div class="empty-state">Đăng nhập để quản lý bạn bè.</div>';
      return;
    }
    try {
      const data = await api('/api/community/overview');
      overview = data;
      const friends = data.friends || [];
      const pending = data.pending_requests || [];
      content.innerHTML = `
        <div class="grid two">
          <div class="card">
            <div class="card-head"><span class="card-title">Bạn bè</span><span class="badge accent">${friends.length}</span></div>
            ${friends.length ? friends.map((friend) => `
              <div class="list-card">
                <div class="grow"><strong>${esc(friend.display_name || friend.username)}</strong><small>@${esc(friend.username)} · Elo ${friend.elo || '—'}</small></div>
                <button class="btn btn-sm btn-danger" type="button" data-remove-friend="${friend.id}">Xóa</button>
              </div>
            `).join('') : '<div class="empty-state">Chưa có bạn bè. Hãy tìm kỳ thủ ở tab Tổng quan.</div>'}
          </div>
          <div class="card">
            <div class="card-head"><span class="card-title">Lời mời kết bạn</span><span class="badge warn">${pending.length}</span></div>
            ${pending.length ? pending.map((request) => `
              <div class="list-card">
                <div class="grow"><strong>${esc(request.display_name || request.username || request.user_id)}</strong><small>Muốn kết bạn với bạn</small></div>
                <button class="btn btn-sm btn-primary" type="button" data-respond-friend="${request.user_id || request.id}" data-accept="1">Đồng ý</button>
                <button class="btn btn-sm" type="button" data-respond-friend="${request.user_id || request.id}" data-accept="0">Từ chối</button>
              </div>
            `).join('') : '<div class="empty-state">Không có lời mời nào.</div>'}
          </div>
        </div>
      `;
      qsa('[data-remove-friend]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          try {
            await del(`/api/community/friends/${button.dataset.removeFriend}`);
            toast('Đã xóa bạn.', 'info');
            loadFriends();
          } catch (error) {
            showError(error);
          }
        });
      });
      qsa('[data-respond-friend]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          try {
            await post(`/api/community/friends/${button.dataset.respondFriend}/respond`, { accept: button.dataset.accept === '1' });
            toast(button.dataset.accept === '1' ? 'Đã chấp nhận lời mời.' : 'Đã từ chối lời mời.', 'info');
            loadFriends();
          } catch (error) {
            showError(error);
          }
        });
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadClubs() {
    try {
      const data = await api('/api/community/clubs');
      const clubs = data.clubs || [];
      content.innerHTML = `
        <div class="row wrap" style="margin-bottom:14px">
          <input class="input" id="club-name" placeholder="Tên câu lạc bộ" style="max-width:230px">
          <input class="input" id="club-desc" placeholder="Mô tả ngắn" style="max-width:320px">
          <button class="btn btn-primary" id="btn-create-club" type="button">＋ Tạo câu lạc bộ</button>
        </div>
        <div class="grid two">
          ${clubs.map((club) => `
            <div class="card">
              <div class="row between"><h3>${esc(club.name)}</h3><span class="badge">${club.members?.length || 0} thành viên</span></div>
              <p class="muted small" style="margin:7px 0 10px">${esc(club.description || '')}</p>
              <div class="row wrap">
                <button class="btn btn-sm" type="button" data-join-club="${club.id}">Tham gia</button>
                <button class="btn btn-sm" type="button" data-leave-club="${club.id}">Rời câu lạc bộ</button>
              </div>
            </div>
          `).join('') || '<div class="empty-state">Chưa có câu lạc bộ nào.</div>'}
        </div>
      `;
      qs('#btn-create-club', content)?.addEventListener('click', async () => {
        if (!store.user) {
          toast('Hãy đăng nhập để tạo câu lạc bộ.', 'info');
          return;
        }
        try {
          await post('/api/community/clubs', {
            name: qs('#club-name', content).value.trim(),
            description: qs('#club-desc', content).value.trim(),
          });
          toast('Đã tạo câu lạc bộ.', 'success');
          loadClubs();
        } catch (error) {
          showError(error);
        }
      });
      qsa('[data-join-club]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          if (!store.user) return toast('Hãy đăng nhập để tham gia câu lạc bộ.', 'info');
          try {
            await post(`/api/community/clubs/${button.dataset.joinClub}/join`, {});
            toast('Đã tham gia câu lạc bộ.', 'success');
            loadClubs();
          } catch (error) {
            showError(error);
          }
        });
      });
      qsa('[data-leave-club]', content).forEach((button) => {
        button.addEventListener('click', async () => {
          if (!store.user) return;
          try {
            await post(`/api/community/clubs/${button.dataset.leaveClub}/leave`, {});
            toast('Đã rời câu lạc bộ.', 'info');
            loadClubs();
          } catch (error) {
            showError(error);
          }
        });
      });
    } catch (error) {
      showError(error);
    }
  }

  async function loadClasses() {
    if (!store.user) {
      content.innerHTML = '<div class="empty-state">Đăng nhập để xem lớp học của bạn.</div>';
      return;
    }
    try {
      const data = await api('/api/community/classes');
      const classes = data.classes || [];
      content.innerHTML = `
        <div class="grid two">
          <div class="card">
            <div class="card-head"><span class="card-title">Tạo lớp học</span></div>
            <div class="stack">
              <input class="input" id="class-name" placeholder="Tên lớp">
              <input class="input" id="class-desc" placeholder="Mô tả">
              <button class="btn btn-primary" id="btn-create-class" type="button">Tạo lớp</button>
            </div>
          </div>
          <div class="card">
            <div class="card-head"><span class="card-title">Tham gia bằng mã</span></div>
            <div class="stack">
              <input class="input" id="class-code" placeholder="Mã lớp (ví dụ ABC123)" maxlength="12">
              <button class="btn btn-blue" id="btn-join-class" type="button">Vào lớp</button>
            </div>
          </div>
        </div>
        <div style="margin-top:16px">
          ${classes.map((item) => `
            <div class="card" style="margin-bottom:10px">
              <div class="row between"><h3>${esc(item.name)}</h3><span class="badge accent">Mã: ${esc(item.join_code)}</span></div>
              <p class="muted small" style="margin-top:6px">${esc(item.description || '')}</p>
              <div class="small faint" style="margin-top:6px">${item.members?.length || 0} thành viên</div>
            </div>
          `).join('') || '<div class="empty-state">Bạn chưa tham gia lớp học nào.</div>'}
        </div>
      `;
      qs('#btn-create-class', content)?.addEventListener('click', async () => {
        try {
          const created = await post('/api/community/classes', {
            name: qs('#class-name', content).value.trim(),
            description: qs('#class-desc', content).value.trim(),
          });
          toast(`Đã tạo lớp. Mã tham gia: ${created.join_code}`, 'success', 6000);
          loadClasses();
        } catch (error) {
          showError(error);
        }
      });
      qs('#btn-join-class', content)?.addEventListener('click', async () => {
        try {
          await post('/api/community/classes/join', { join_code: qs('#class-code', content).value.trim() });
          toast('Đã tham gia lớp học.', 'success');
          loadClasses();
        } catch (error) {
          showError(error);
        }
      });
    } catch (error) {
      showError(error);
    }
  }

  async function switchTab(tab) {
    qsa('[data-community-tab]', view).forEach((button) => button.classList.toggle('active', button.dataset.communityTab === tab));
    if (tab === 'overview') await loadOverview();
    else if (tab === 'friends') await loadFriends();
    else if (tab === 'clubs') await loadClubs();
    else if (tab === 'classes') await loadClasses();
  }

  qsa('[data-community-tab]', view).forEach((button) => {
    button.addEventListener('click', () => switchTab(button.dataset.communityTab));
  });

  await loadOverview();
  setCleanup(() => {});
}
