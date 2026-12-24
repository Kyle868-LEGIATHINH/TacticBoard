// Browser Stockfish WASM Web Worker loader (ENGINE_MODE=browser).
// Expects the Stockfish WASM worker bundle at /static/assets/engine/stockfish.js.
// Server never trusts browser engine output for ratings or leaderboards.

const WORKER_SCRIPT_URL = '/static/assets/engine/stockfish.js';

let availabilityPromise = null;

export async function isBrowserEngineAvailable() {
  if (typeof Worker === 'undefined') return false;
  if (!availabilityPromise) {
    availabilityPromise = fetch(WORKER_SCRIPT_URL, { method: 'HEAD' })
      .then((res) => res.ok)
      .catch(() => false);
  }
  return availabilityPromise;
}

export async function runBrowserUciSearch({ fen, movetimeMs = 500, depth = 12, skillLevel = null } = {}) {
  const available = await isBrowserEngineAvailable();
  if (!available) {
    throw new Error(
      'Browser Stockfish WASM bundle is not installed at /static/assets/engine/stockfish.js.'
    );
  }
  return new Promise((resolve, reject) => {
    const worker = new Worker(WORKER_SCRIPT_URL);
    const lines = [];
    const timer = window.setTimeout(() => {
      worker.terminate();
      reject(new Error('Browser engine timed out.'));
    }, Math.max(3000, movetimeMs + 2500));

    worker.onmessage = (event) => {
      const text = String(event.data || '').trim();
      if (!text) return;
      if (text === 'uciok') {
        if (skillLevel !== null) {
          worker.postMessage(`setoption name Skill Level value ${Math.max(0, Math.min(20, Number(skillLevel)))}`);
        }
        worker.postMessage('isready');
      } else if (text === 'readyok') {
        worker.postMessage(`position fen ${fen}`);
        worker.postMessage(`go depth ${depth} movetime ${movetimeMs}`);
      } else if (text.startsWith('info ')) {
        lines.push(text);
      } else if (text.startsWith('bestmove ')) {
        window.clearTimeout(timer);
        const parts = text.split(/\s+/);
        worker.terminate();
        resolve({ best_uci: parts[1] || null, info_lines: lines, engine: 'stockfish_wasm' });
      }
    };
    worker.onerror = (err) => {
      window.clearTimeout(timer);
      worker.terminate();
      reject(new Error(err?.message || 'Browser engine worker failed.'));
    };
    worker.postMessage('uci');
  });
}
