// Synchronous pre-paint theme and board palette bootstrapper to prevent FOUC.
(function () {
  try {
    var raw = window.localStorage.getItem('neon_chess:settings');
    var s = raw ? JSON.parse(raw) : {};
    var mode = s.theme || (s.lightMode ? 'light' : 'dark');
    var resolved = mode;
    if (mode === 'system') {
      resolved = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches
        ? 'light'
        : 'dark';
    }
    var root = document.documentElement;
    root.dataset.theme = resolved === 'light' ? 'light' : 'dark';
    root.dataset.board = s.boardTheme || 'ocean';
    root.dataset.pieces = s.pieceSet || 'classic';
    root.dataset.coords = s.showCoordinates === false ? 'off' : 'on';
  } catch (_e) {
    // Ignore storage access errors in restricted/private contexts.
  }
})();
