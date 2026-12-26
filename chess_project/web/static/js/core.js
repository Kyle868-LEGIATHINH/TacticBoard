// Shared UI helpers: escaping, toasts, modals, sounds, effects and shortcuts.

export function esc(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function qs(selector, root = document) {
  return root.querySelector(selector);
}

export function qsa(selector, root = document) {
  return Array.from(root.querySelectorAll(selector));
}

export function on(root, event, selector, handler) {
  root.addEventListener(event, (e) => {
    const target = e.target.closest(selector);
    if (target && root.contains(target)) handler(e, target);
  });
}

export function formatClock(ms) {
  const safe = Math.max(0, Math.floor(Number(ms) || 0));
  if (safe >= 3600000) {
    const hours = Math.floor(safe / 3600000);
    const minutes = Math.floor((safe % 3600000) / 60000);
    const seconds = Math.floor((safe % 60000) / 1000);
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }
  if (safe >= 60000) {
    const minutes = Math.floor(safe / 60000);
    const seconds = Math.floor((safe % 60000) / 1000);
    return `${minutes}:${String(seconds).padStart(2, '0')}`;
  }
  const seconds = Math.floor(safe / 1000);
  const tenths = Math.floor((safe % 1000) / 100);
  return `${seconds}.${tenths}`;
}

export function scoreText(scoreCp, mateIn) {
  if (mateIn !== null && mateIn !== undefined) {
    return mateIn >= 0 ? `#${mateIn}` : `#-${Math.abs(mateIn)}`;
  }
  const value = Number(scoreCp || 0) / 100;
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}`;
}

export function evalPercent(scoreCp, mateIn) {
  if (mateIn !== null && mateIn !== undefined) return mateIn > 0 ? 100 : 0;
  const cp = Math.max(-800, Math.min(800, Number(scoreCp || 0)));
  return Math.round(50 + 50 * (2 / (1 + Math.exp(-cp / 280)) - 1));
}

export function relativeTime(iso) {
  if (!iso) return '';
  const date = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return String(iso);
  const diff = Math.max(0, Date.now() - date.getTime());
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return 'vừa xong';
  if (minutes < 60) return `${minutes} phút trước`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} giờ trước`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} ngày trước`;
  return date.toLocaleDateString('vi-VN');
}

export function pieceUrl(piece, set = 'classic') {
  // FEN chars: uppercase = white, lowercase = black.
  const color = piece === piece.toUpperCase() ? 'w' : 'b';
  const kind = piece.toUpperCase();
  return `/static/assets/pieces/${set === 'neon' ? 'neon' : 'classic'}/${color}${kind}.svg`;
}

export function pieceImg(piece, set = 'classic', className = '') {
  return `<img class="${className}" src="${pieceUrl(piece, set)}" alt="${esc(piece)}" draggable="false">`;
}

export function toast(message, type = 'info', timeout = 3600) {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const node = document.createElement('div');
  node.className = `toast ${type}`;
  node.textContent = String(message);
  root.appendChild(node);
  window.setTimeout(() => {
    node.style.opacity = '0';
    node.style.transform = 'translateY(8px)';
    node.style.transition = 'opacity .2s ease, transform .2s ease';
    window.setTimeout(() => node.remove(), 240);
  }, timeout);
}

export function showError(error) {
  toast(error && error.message ? error.message : String(error || 'Đã xảy ra lỗi.'), 'error', 4600);
}

let modalOnClose = null;

export function openModal({ title, body = '', footer = '', width = 640, onClose = null, dismissible = true }) {
  const root = document.getElementById('modal-root');
  if (!root) return;
  window.dispatchEvent(new CustomEvent('neon:modal-open'));
  modalOnClose = onClose;
  root.innerHTML = `
    <div class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}" style="width:min(${width}px, 100%)">
      <div class="modal-head">
        <h3>${esc(title)}</h3>
        ${dismissible ? '<button class="icon-btn" type="button" data-modal-close aria-label="Đóng">✕</button>' : ''}
      </div>
      <div class="modal-body">${body}</div>
      ${footer ? `<div class="modal-foot">${footer}</div>` : ''}
    </div>
  `;
  root.hidden = false;
  root.onclick = (event) => {
    if (event.target === root && dismissible) closeModal();
    const close = event.target.closest('[data-modal-close]');
    if (close) closeModal();
  };
  const first = root.querySelector('input, select, textarea, button');
  if (first) first.focus();
}

export function closeModal() {
  const root = document.getElementById('modal-root');
  if (!root) return;
  root.hidden = true;
  root.innerHTML = '';
  if (modalOnClose) {
    const callback = modalOnClose;
    modalOnClose = null;
    callback();
  }
}

export function modalBody() {
  return document.querySelector('#modal-root .modal-body');
}

export function modalFooter() {
  return document.querySelector('#modal-root .modal-foot');
}

export function confirmDialog(title, message, confirmLabel = 'Xác nhận') {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    openModal({
      title,
      body: `<p class="muted">${esc(message)}</p>`,
      footer: `
        <button class="btn" type="button" data-confirm-no>Hủy</button>
        <button class="btn btn-primary" type="button" data-confirm-yes>${esc(confirmLabel)}</button>
      `,
      width: 430,
      onClose: () => finish(false),
    });
    const root = document.getElementById('modal-root');
    root.querySelector('[data-confirm-no]')?.addEventListener('click', () => {
      finish(false);
      closeModal();
    });
    root.querySelector('[data-confirm-yes]')?.addEventListener('click', () => {
      finish(true);
      closeModal();
    });
  });
}

// Web Audio keeps decoded sounds in memory, so they start without delay.
const SOUND_NAMES = ['move', 'capture', 'check', 'castle', 'click', 'end', 'lose', 'win1', 'win2', 'brilliant'];
// Used when neither <name>.mp3 nor <name>.wav exists.
const SOUND_FALLBACKS = { win1: 'end', win2: 'end' };
const soundBuffers = new Map();
let audioContext = null;
let soundEnabled = true;
let soundVolume = 0.6;

export function setSoundEnabled(value, volume = null) {
  soundEnabled = Boolean(value);
  if (volume !== null && !Number.isNaN(Number(volume))) {
    soundVolume = Math.max(0, Math.min(1, Number(volume)));
  }
}

function getAudioContext() {
  const Context = window.AudioContext || window.webkitAudioContext;
  if (!audioContext && Context) audioContext = new Context();
  return audioContext;
}

async function fetchBuffer(name) {
  for (const ext of ['mp3', 'wav']) {
    try {
      const response = await fetch(`/static/assets/sounds/${name}.${ext}`);
      if (response.ok) return await getAudioContext().decodeAudioData(await response.arrayBuffer());
    } catch {
      // Try the next format.
    }
  }
  return SOUND_FALLBACKS[name] ? loadSound(SOUND_FALLBACKS[name]) : null;
}

function loadSound(name) {
  if (!soundBuffers.has(name)) soundBuffers.set(name, fetchBuffer(name));
  return soundBuffers.get(name);
}

function playBufferAt(buffer, delaySec = 0, { rate = 1.0, volumeScale = 1.0 } = {}) {
  if (!buffer || !audioContext) return;
  const source = audioContext.createBufferSource();
  const gain = audioContext.createGain();
  source.buffer = buffer;
  source.playbackRate.value = rate;
  gain.gain.value = Math.max(0, Math.min(1, soundVolume * volumeScale));
  source.connect(gain).connect(audioContext.destination);
  source.start(audioContext.currentTime + delaySec);
}

function playToneAt(freq, delaySec, durationSec, { type = 'triangle', gainScale = 0.22, slideTo = null } = {}) {
  if (!audioContext) return;
  const now = audioContext.currentTime + delaySec;
  const osc = audioContext.createOscillator();
  const gain = audioContext.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, now);
  if (slideTo !== null) {
    osc.frequency.exponentialRampToValueAtTime(slideTo, now + durationSec);
  }
  const peak = Math.max(0.001, Math.min(0.6, soundVolume * gainScale));
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.exponentialRampToValueAtTime(peak, now + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + durationSec);
  osc.connect(gain).connect(audioContext.destination);
  osc.start(now);
  osc.stop(now + durationSec + 0.02);
}

function playChessComWinChime() {
  // Bright ascending C-major arpeggio chime similar to Chess.com victory sound.
  playToneAt(523.25, 0.00, 0.22, { type: 'triangle', gainScale: 0.22 }); // C5
  playToneAt(659.25, 0.09, 0.24, { type: 'triangle', gainScale: 0.24 }); // E5
  playToneAt(783.99, 0.18, 0.28, { type: 'triangle', gainScale: 0.26 }); // G5
  playToneAt(1046.50, 0.28, 0.48, { type: 'sine', gainScale: 0.28 });    // C6
}

function playChessComLoseChime() {
  // Descending minor two-step defeat tone similar to Chess.com loss sound.
  playToneAt(392.00, 0.00, 0.24, { type: 'triangle', gainScale: 0.22 }); // G4
  playToneAt(329.63, 0.16, 0.26, { type: 'triangle', gainScale: 0.22 }); // E4
  playToneAt(261.63, 0.34, 0.45, { type: 'sine', gainScale: 0.24, slideTo: 246.94 }); // C4 -> B3
}

export function playSound(name) {
  if (!soundEnabled || !getAudioContext()) return;
  if (audioContext.state !== 'running') audioContext.resume().catch(() => {});
  if (name === 'castle') {
    // Chess.com-style crisp double wooden clack: King lands, then Rook lands ~135ms later.
    loadSound('move').then((buffer) => {
      if (buffer) {
        playBufferAt(buffer, 0, { rate: 0.98, volumeScale: 1.0 });
        playBufferAt(buffer, 0.135, { rate: 1.07, volumeScale: 0.92 });
      } else {
        loadSound('castle').then((fallback) => playBufferAt(fallback)).catch(() => {});
      }
    }).catch(() => {});
    return;
  }
  if (name === 'lose') {
    loadSound('lose').then((buffer) => {
      if (buffer) playBufferAt(buffer);
      else playChessComLoseChime();
    }).catch(() => playChessComLoseChime());
    return;
  }
  if (name === 'win' || name === 'win1' || name === 'win2') {
    const key = name === 'win' ? (Math.random() < 0.5 ? 'win1' : 'win2') : name;
    loadSound(key).then((buffer) => {
      if (buffer) playBufferAt(buffer);
      else playChessComWinChime();
    }).catch(() => playChessComWinChime());
    return;
  }
  loadSound(name).then((buffer) => playBufferAt(buffer)).catch(() => {});
}

// Browsers keep audio locked until a user gesture: unlock and preload then.
function unlockAudio() {
  if (!getAudioContext()) return;
  audioContext.resume().catch(() => {});
  SOUND_NAMES.forEach(loadSound);
}
['pointerdown', 'keydown', 'touchend'].forEach((type) => window.addEventListener(type, unlockAudio, { capture: true }));

export function slamEffect(boardElement) {
  if (!boardElement) return;
  boardElement.classList.remove('slam');
  void boardElement.offsetWidth;
  boardElement.classList.add('slam');
  window.setTimeout(() => boardElement.classList.remove('slam'), 480);
  playSound('click');
}

export function confetti(count = 70) {
  const layer = document.getElementById('confetti-layer');
  if (!layer) return;
  const colors = ['#7ee787', '#4f9cf9', '#f2c94c', '#eb5757', '#b99cff', '#f2994a'];
  for (let index = 0; index < count; index += 1) {
    const piece = document.createElement('i');
    piece.className = 'confetti-piece';
    piece.style.left = `${Math.random() * 100}vw`;
    piece.style.background = colors[index % colors.length];
    piece.style.setProperty('--drift', `${(Math.random() - 0.5) * 260}px`);
    piece.style.setProperty('--spin', `${(Math.random() - 0.5) * 1080}deg`);
    piece.style.animationDelay = `${Math.random() * 0.35}s`;
    piece.style.animationDuration = `${1.3 + Math.random() * 0.9}s`;
    layer.appendChild(piece);
    window.setTimeout(() => piece.remove(), 2600);
  }
}

export function isTypingTarget(target) {
  if (!target || !(target instanceof Element)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.closest('[contenteditable="true"]'));
}

export function reactionBubble(square, emoji) {
  const squareEl = document.querySelector(`.square[data-square="${square}"]`);
  if (!squareEl) return;
  const bubble = document.createElement('span');
  bubble.className = 'reaction-bubble';
  bubble.textContent = emoji;
  bubble.style.cssText = 'position:absolute;z-index:9;top:-6px;left:50%;transform:translateX(-50%);font-size:24px;animation:reaction-pop .35s ease;pointer-events:none;';
  squareEl.appendChild(bubble);
  window.setTimeout(() => bubble.remove(), 2200);
}

export function setActiveNav(route) {
  qsa('#nav-list .nav-item').forEach((item) => {
    item.classList.toggle('active', item.dataset.route === route);
  });
}

export function setPageMeta(title, subtitle) {
  const titleEl = document.getElementById('page-title');
  const subtitleEl = document.getElementById('page-subtitle');
  if (titleEl) titleEl.textContent = title;
  if (subtitleEl) subtitleEl.textContent = subtitle;
  document.title = `${title} · Neon Chess`;
}

export function storageGet(key, fallback = null) {
  try {
    const raw = window.localStorage.getItem(`neon_chess:${key}`);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function storageSet(key, value) {
  try {
    window.localStorage.setItem(`neon_chess:${key}`, JSON.stringify(value));
  } catch {
    // Private mode or storage disabled: settings still work for this session.
  }
}

export function resolveThemeMode(settings = {}) {
  const mode = settings.theme || (settings.lightMode ? 'light' : 'dark');
  if (mode === 'system') {
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches
      ? 'light'
      : 'dark';
  }
  return mode === 'light' ? 'light' : 'dark';
}

export function applyVisualSettings(settings) {
  const root = document.documentElement;
  root.dataset.theme = resolveThemeMode(settings);
  root.dataset.board = settings.boardTheme || 'ocean';
  root.dataset.pieces = settings.pieceSet || 'classic';
  root.dataset.coords = settings.showCoordinates === false ? 'off' : 'on';
  root.dataset.anim = settings.animationMode || 'normal';
  setSoundEnabled(settings.sound !== false, settings.soundVolume ?? 0.6);
}

export function spinner(label = 'Đang tải…') {
  return `<div class="empty-state"><span class="spinner"></span> ${esc(label)}</div>`;
}

export function badgeForClassification(classification) {
  const map = {
    Brilliant: { symbol: '!!', cls: 'brilliant' },
    Great: { symbol: '!', cls: 'great' },
    Best: { symbol: '★', cls: 'best' },
    Excellent: { symbol: '✓', cls: 'excellent' },
    Good: { symbol: '✓', cls: 'good' },
    Book: { symbol: '📖', cls: 'book' },
    Inaccuracy: { symbol: '?!', cls: 'inaccuracy' },
    Mistake: { symbol: '?', cls: 'mistake' },
    Miss: { symbol: '✗', cls: 'miss' },
    Blunder: { symbol: '??', cls: 'blunder' },
  };
  return map[classification] || { symbol: '', cls: 'good' };
}

export function sanitizeFen(fen) {
  const text = String(fen || '').trim();
  return text.split(/\s+/).length === 6 ? text : '';
}
