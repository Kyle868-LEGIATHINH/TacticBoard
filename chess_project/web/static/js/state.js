// Global client-side store: session, per-user synced settings, ratings,
// feature flags, announcements, engines and event pub/sub.

import { api, put, setCsrfToken } from './api.js';
import { applyVisualSettings, storageGet, storageSet, setActiveNav } from './core.js';

export const DEFAULT_SETTINGS = {
  theme: 'dark', // 'system' | 'light' | 'dark'
  boardTheme: 'ocean',
  pieceSet: 'classic',
  lightMode: false,
  sound: true,
  soundVolume: 0.6,
  winSound: true,
  animationMode: 'normal',
  particles: true,
  botSpeed: 'human',
  botThinkSeconds: 2.5,
  premove: true,
  autoPromote: false,
  moveConfirm: false,
  showCoordinates: true,
  language: 'en',
  analysisEngine: 'stockfish',
  strengthMode: 'elo',
  strengthElo: 1500,
  strengthSkill: 10,
  kidsMode: false,
  notifications: true,
  autoMatchTimeControl: 'rapid',
  autoMatchRanked: false,
  lastNewGame: {
    mode: 'bot',
    timeControl: 'rapid',
    color: 'white',
    ranked: false,
    botLevel: 3,
  },
};

export const store = {
  user: null,
  csrfToken: null,
  onlineRatings: {},
  cooldown: null,
  announcements: [],
  featureFlags: {
    ranked_enabled: true,
    matchmaking_enabled: true,
    registrations_enabled: true,
    maintenance_mode: false,
  },
  onlineConfig: null,
  engines: [],
  stockfishAvailable: false,
  defaultEngine: 'original',
  settings: { ...DEFAULT_SETTINGS, ...(storageGet('settings', {}) || {}) },
  settingsTimestamps: { ...(storageGet('settings_timestamps', {}) || {}) },
  page: null,
  cleanup: null,
  subscribers: new Set(),
};

if (typeof window !== 'undefined' && window.matchMedia) {
  const media = window.matchMedia('(prefers-color-scheme: light)');
  if (media.addEventListener) {
    media.addEventListener('change', () => {
      if (store.settings.theme === 'system') applyVisualSettings(store.settings);
    });
  }
}

export function subscribe(callback) {
  store.subscribers.add(callback);
  return () => store.subscribers.delete(callback);
}

export function emit(event, detail = {}) {
  for (const callback of store.subscribers) {
    try {
      callback(event, detail);
    } catch (error) {
      console.error(error);
    }
  }
}

export function applyServerSettingsBundle(settingsObj, timestampsObj) {
  if (!settingsObj || typeof settingsObj !== 'object') return;
  const next = { ...DEFAULT_SETTINGS, ...store.settings, ...settingsObj };
  next.lightMode = next.theme === 'light';
  store.settings = next;
  if (timestampsObj && typeof timestampsObj === 'object') {
    store.settingsTimestamps = { ...store.settingsTimestamps, ...timestampsObj };
    storageSet('settings_timestamps', store.settingsTimestamps);
  }
  storageSet('settings', store.settings);
  applyVisualSettings(store.settings);
  emit('settings', store.settings);
}

export async function saveSettings(patch = {}, { syncServer = true } = {}) {
  const normalized = { ...patch };
  if ('lightMode' in normalized && !('theme' in normalized)) {
    normalized.theme = normalized.lightMode ? 'light' : 'dark';
  }
  if ('theme' in normalized) {
    normalized.lightMode = normalized.theme === 'light';
  }
  const nowSec = Date.now() / 1000;
  const patchTimestamps = {};
  for (const key of Object.keys(normalized)) {
    if (key === 'lightMode') continue;
    patchTimestamps[key] = nowSec;
  }
  store.settings = { ...store.settings, ...normalized };
  store.settingsTimestamps = { ...store.settingsTimestamps, ...patchTimestamps };
  storageSet('settings', store.settings);
  storageSet('settings_timestamps', store.settingsTimestamps);
  applyVisualSettings(store.settings);
  renderEngineChip();
  emit('settings', store.settings);

  if (syncServer && store.user) {
    try {
      const serverPayload = { ...normalized };
      delete serverPayload.lightMode;
      const res = await put('/api/settings', {
        settings: serverPayload,
        timestamps: patchTimestamps,
      });
      if (res && res.settings) {
        applyServerSettingsBundle(res.settings, res.timestamps);
      }
    } catch {
      // Keep local update even if offline; will merge on next session refresh.
    }
  }
  return store.settings;
}

export function hydrateSettingsFromUser(user) {
  if (!user) return;
  const patch = {};
  if (user.analysis_engine) patch.analysisEngine = user.analysis_engine;
  if (typeof user.sound === 'boolean') patch.sound = user.sound;
  if (typeof user.show_coordinates === 'boolean') patch.showCoordinates = user.show_coordinates;
  if (typeof user.auto_promote === 'boolean') patch.autoPromote = user.auto_promote;
  if (typeof user.kids_mode === 'boolean') patch.kidsMode = user.kids_mode;
  store.settings = { ...store.settings, ...patch };
  applyVisualSettings(store.settings);
}

export async function refreshSession() {
  try {
    const data = await api('/api/auth/me');
    store.user = data.user || null;
    store.csrfToken = data.csrf_token || null;
    setCsrfToken(store.csrfToken || '');
    store.onlineRatings = data.online_ratings || {};
    store.cooldown = data.cooldown || null;
    store.announcements = data.announcements || [];
    if (data.feature_flags) store.featureFlags = data.feature_flags;
    if (data.settings) {
      applyServerSettingsBundle(data.settings, data.settings_timestamps);
    } else if (store.user) {
      hydrateSettingsFromUser(store.user);
    }
  } catch {
    store.user = null;
    store.csrfToken = null;
  }
  renderUserChip();
  renderAdminNav();
  emit('session', store.user);
  return store.user;
}

export async function refreshOnlineConfig() {
  try {
    const cfg = await api('/api/online/config');
    store.onlineConfig = cfg;
    if (cfg.feature_flags) store.featureFlags = cfg.feature_flags;
    if (cfg.announcements) store.announcements = cfg.announcements;
  } catch {
    // Non-fatal fallback.
  }
  return store.onlineConfig;
}

export async function refreshEngines() {
  try {
    const data = await api('/api/engines');
    store.engines = data.engines || [];
    store.stockfishAvailable = Boolean(data.stockfish_available);
    store.defaultEngine = data.default || 'original';
  } catch {
    store.engines = [
      { id: 'original', label: 'Original Model', label_vi: 'Mô hình gốc', available: true },
      { id: 'stockfish', label: 'Stockfish', label_vi: 'Stockfish', available: false, message: 'Unable to check Stockfish.' },
    ];
    store.stockfishAvailable = false;
    store.defaultEngine = 'original';
  }
  renderEngineChip();
  return store.engines;
}

export function renderEngineChip() {
  const chip = document.getElementById('sidebar-engine');
  const text = document.getElementById('sidebar-engine-text');
  if (!chip || !text) return;
  const selected = store.settings.analysisEngine || store.defaultEngine;
  const label = selected === 'original' ? 'Original' : 'Stockfish';
  text.textContent = store.stockfishAvailable
    ? `Engine: ${label}`
    : 'Engine: Original (Stockfish fallback)';
  chip.classList.toggle('unavailable', !store.stockfishAvailable);
}

export function renderAdminNav() {
  const nav = document.getElementById('nav-admin');
  if (!nav) return;
  const role = store.user?.role || 'user';
  nav.hidden = !(role === 'admin' || role === 'subadmin' || role === 'moderator');
}

export function renderUserChip() {
  const chip = document.getElementById('user-chip');
  const avatar = document.getElementById('user-avatar');
  const name = document.getElementById('user-name');
  const meta = document.getElementById('user-meta');
  if (!avatar || !name || !meta) return;
  if (store.user) {
    if (chip) chip.setAttribute('href', '#/profile');
    avatar.src = '/static/assets/avatars/player.svg';
    const rapid = store.onlineRatings?.rapid;
    const ratingVal = rapid?.rating ?? store.user.elo ?? 1200;
    const tier = rapid?.rank?.name || '';
    const guestTag = store.user.is_guest ? ' · Guest' : '';
    name.textContent = store.user.display_name || store.user.username;
    meta.textContent = `${tier ? `${tier} · ` : ''}${ratingVal}${guestTag}`;
  } else {
    if (chip) chip.setAttribute('href', '#/login');
    avatar.src = '/static/assets/avatars/guest.svg';
    name.textContent = 'Guest';
    meta.textContent = 'Sign in to play ranked';
  }
}

export function navigate(route) {
  const clean = route.replace(/^#?\/?/, '');
  if (window.location.pathname === '/admin' && clean !== 'admin') {
    window.history.pushState({}, '', `/#/${clean}`);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    return;
  }
  window.location.hash = `#/${clean}`;
}

export function activeEngineFor() {
  const preferred = store.settings.analysisEngine || store.defaultEngine;
  if ((preferred === 'stockfish' || preferred === 'auto') && !store.stockfishAvailable) return 'original';
  return preferred === 'auto' ? 'stockfish' : preferred;
}

export function engineLabel(id) {
  return id === 'stockfish' ? 'Stockfish' : 'Original Model';
}

export function engineOptionsHtml(selected = null, { includeUnavailable = true } = {}) {
  const engines = store.engines.length ? store.engines : [
    { id: 'original', label_vi: 'Original Model', available: true },
    { id: 'stockfish', label_vi: 'Stockfish', available: false },
  ];
  const current = selected || activeEngineFor();
  return engines.map((engine) => {
    const disabled = !engine.available;
    if (disabled && !includeUnavailable) return '';
    const label = engine.id === 'stockfish' ? 'Stockfish' : 'Original Model';
    return `<option value="${engine.id}" ${engine.id === current ? 'selected' : ''} ${disabled ? 'disabled' : ''}>${label}${disabled ? ' (unavailable)' : ''}</option>`;
  }).join('');
}

export function stockfishMessage() {
  const stockfish = store.engines.find((engine) => engine.id === 'stockfish');
  return stockfish?.message
    || 'Stockfish binary not found on server; falling back to Original Model.';
}

export async function initStore() {
  applyVisualSettings(store.settings);
  await Promise.all([refreshSession(), refreshEngines(), refreshOnlineConfig()]);
  renderEngineChip();
  renderUserChip();
  renderAdminNav();
  setActiveNav('');
}

export function setCleanup(fn) {
  if (store.cleanup && typeof store.cleanup === 'function') {
    try {
      store.cleanup();
    } catch (error) {
      console.error(error);
    }
  }
  store.cleanup = fn || null;
}
