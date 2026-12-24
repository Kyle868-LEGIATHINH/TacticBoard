// Neon Chess SPA entrypoint: router, sidebar toggle, store initialization and page mounting.

import { renderAdmin } from './admin.js';
import { renderAnalysis } from './analysis.js';
import { renderCommunity } from './community.js';
import { esc, qs, setActiveNav } from './core.js';
import { renderLearn } from './learn.js';
import {
  renderHome,
  renderLeaderboards,
  renderLogin,
  renderProfile,
  renderSettings,
} from './pages_account.js';
import { renderPlay } from './play.js';
import { renderPuzzles } from './puzzles.js';
import { initStore, setCleanup, store } from './state.js';
import { renderWatch } from './watch.js';

function parseRoute() {
  if (window.location.pathname === '/admin' && (!window.location.hash || window.location.hash === '#/')) {
    return { name: 'admin', param: '' };
  }
  const raw = (window.location.hash || '#/home').replace(/^#\/?/, '');
  const [first, ...rest] = raw.split('/');
  const name = (first || 'home').toLowerCase();
  return { name, param: decodeURIComponent(rest.join('/')) };
}

async function dispatchRoute() {
  const view = document.getElementById('view');
  if (!view) return;
  const sidebar = document.getElementById('sidebar');
  if (sidebar) sidebar.classList.remove('open');

  setCleanup(null);
  let { name, param } = parseRoute();
  const isAuthPage = name === 'login' || name === 'auth';
  if ((!store.user || store.user.is_guest) && !isAuthPage) {
    name = 'login';
    param = '';
    if (window.location.hash !== '#/login') {
      window.history.replaceState(null, '', '#/login');
    }
  }
  store.page = name;
  setActiveNav(name);

  try {
    switch (name) {
      case 'home':
        await renderHome(view);
        break;
      case 'play':
        await renderPlay(view, param);
        break;
      case 'puzzles':
        await renderPuzzles(view);
        break;
      case 'learn':
        await renderLearn(view);
        break;
      case 'analysis':
        await renderAnalysis(view);
        break;
      case 'watch':
        await renderWatch(view);
        break;
      case 'community':
        await renderCommunity(view);
        break;
      case 'leaderboards':
        await renderLeaderboards(view);
        break;
      case 'login':
      case 'auth':
        await renderLogin(view);
        break;
      case 'profile':
        await renderProfile(view, param);
        break;
      case 'settings':
        await renderSettings(view);
        break;
      case 'admin':
        await renderAdmin(view);
        break;
      default:
        await renderHome(view);
        break;
    }
  } catch (error) {
    console.error(error);
    view.innerHTML = `<div class="empty-state">Failed to render page: ${esc(error?.message || error)}</div>`;
  }
}

async function boot() {
  const mobileBtn = qs('#mobile-menu');
  const sidebar = qs('#sidebar');
  if (mobileBtn && sidebar) {
    mobileBtn.addEventListener('click', () => sidebar.classList.toggle('open'));
  }

  await initStore();
  window.addEventListener('hashchange', dispatchRoute);
  window.addEventListener('popstate', dispatchRoute);
  await dispatchRoute();
}

boot();
