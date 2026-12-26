// Client-side chess analysis running on the user's own CPU (zero server load).
// Uses Stockfish WASM Web Worker when installed at /static/assets/engine/stockfish.js,
// and provides a fast built-in JS alpha-beta MultiPV + defense-arrow analyzer.

const WORKER_SCRIPT_URL = '/static/assets/engine/stockfish.js';
const FILES = 'abcdefgh';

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

let sharedWorker = null;
let sharedWorkerReady = null;
let activeSearch = null;

function ensureSharedWorker() {
  if (sharedWorker) return sharedWorkerReady;
  sharedWorker = new Worker(WORKER_SCRIPT_URL);
  sharedWorkerReady = new Promise((resolve, reject) => {
    const readyTimer = window.setTimeout(() => {
      reject(new Error('Stockfish WASM worker failed to initialize.'));
    }, 8000);
    sharedWorker.onmessage = (event) => {
      const text = String(event.data || '').trim();
      if (!text) return;
      if (text === 'uciok') {
        sharedWorker.postMessage('isready');
      } else if (text === 'readyok') {
        window.clearTimeout(readyTimer);
        resolve(sharedWorker);
      } else if (activeSearch) {
        activeSearch.onLine(text);
      }
    };
    sharedWorker.onerror = (err) => {
      window.clearTimeout(readyTimer);
      sharedWorker = null;
      sharedWorkerReady = null;
      if (activeSearch) {
        const s = activeSearch;
        activeSearch = null;
        s.reject(new Error(err?.message || 'Stockfish WASM worker error.'));
      }
      reject(new Error(err?.message || 'Stockfish WASM worker failed.'));
    };
    sharedWorker.postMessage('uci');
  });
  return sharedWorkerReady;
}

/**
 * Parse UCI `info ... multipv N depth D score cp/mate V pv ...` lines into
 * the same structured `lines` array used by POST /api/analysis/position.
 */
function parseMultiPvInfoLines(infoLines) {
  const byPv = new Map();
  for (const raw of infoLines) {
    if (!raw.startsWith('info ') || !raw.includes(' pv ')) continue;
    const mpvMatch = raw.match(/\bmultipv (\d+)/);
    const depthMatch = raw.match(/\bdepth (\d+)/);
    const cpMatch = raw.match(/\bscore cp (-?\d+)/);
    const mateMatch = raw.match(/\bscore mate (-?\d+)/);
    const pvIdx = raw.indexOf(' pv ');
    const pv = pvIdx >= 0 ? raw.slice(pvIdx + 4).trim().split(/\s+/).filter(Boolean) : [];
    if (!pv.length) continue;
    const multipv = mpvMatch ? Number(mpvMatch[1]) : 1;
    const depth = depthMatch ? Number(depthMatch[1]) : 0;
    const score_cp = cpMatch ? Number(cpMatch[1]) : (mateMatch ? (Number(mateMatch[1]) > 0 ? 30000 : -30000) : 0);
    const mate_in = mateMatch ? Number(mateMatch[1]) : null;
    const score_text = mate_in !== null
      ? (mate_in >= 0 ? `#${mate_in}` : `#-${Math.abs(mate_in)}`)
      : `${score_cp >= 0 ? '+' : ''}${(score_cp / 100).toFixed(2)}`;
    const prev = byPv.get(multipv);
    if (!prev || depth >= prev.depth) {
      byPv.set(multipv, { multipv, depth, score_cp, mate_in, score_text, uci: pv[0], san: pv[0], pv });
    }
  }
  return Array.from(byPv.values()).sort((a, b) => a.multipv - b.multipv);
}

/**
 * Run Stockfish WASM MultiPV analysis in a persistent Web Worker on the user's own CPU.
 * Rejects cleanly when /static/assets/engine/stockfish.js is not installed.
 */
export async function analyzePositionWasm({ fen, depth = 14, movetimeMs = 1200, multipv = 4 } = {}) {
  const available = await isBrowserEngineAvailable();
  if (!available) {
    throw new Error('Stockfish WASM bundle not installed.');
  }
  const worker = await ensureSharedWorker();
  if (activeSearch) {
    worker.postMessage('stop');
    activeSearch.reject(new Error('Superseded by newer search.'));
    activeSearch = null;
  }
  return new Promise((resolve, reject) => {
    const infoLines = [];
    const timer = window.setTimeout(() => {
      try { worker.postMessage('stop'); } catch { /* noop */ }
      if (activeSearch) activeSearch = null;
      const parsed = parseMultiPvInfoLines(infoLines);
      if (parsed.length) {
        const best = parsed[0];
        resolve({
          ok: true,
          engine: 'stockfish_wasm',
          engine_label: 'Stockfish WASM (CPU máy bạn)',
          fen,
          depth: best.depth,
          score_cp: best.score_cp,
          mate_in: best.mate_in,
          score_text: best.score_text,
          best_move: best.uci,
          lines: parsed,
          defenses: [],
        });
      } else {
        reject(new Error('Stockfish WASM timed out.'));
      }
    }, Math.max(3000, movetimeMs + 2500));

    activeSearch = {
      onLine: (text) => {
        if (text.startsWith('info ')) {
          infoLines.push(text);
        } else if (text.startsWith('bestmove ')) {
          window.clearTimeout(timer);
          activeSearch = null;
          const parsed = parseMultiPvInfoLines(infoLines);
          const best = parsed[0] || { depth: 0, score_cp: 0, mate_in: null, score_text: '+0.00', uci: null };
          resolve({
            ok: true,
            engine: 'stockfish_wasm',
            engine_label: 'Stockfish WASM (CPU máy bạn)',
            fen,
            depth: best.depth,
            score_cp: best.score_cp,
            mate_in: best.mate_in,
            score_text: best.score_text,
            best_move: best.uci,
            lines: parsed,
            defenses: [],
          });
        }
      },
      reject: (err) => {
        window.clearTimeout(timer);
        reject(err);
      },
    };
    worker.postMessage(`setoption name MultiPV value ${Math.max(1, Math.min(5, Number(multipv) || 4))}`);
    worker.postMessage(`position fen ${fen}`);
    worker.postMessage(`go depth ${depth} movetime ${movetimeMs}`);
  });
}

// ---------------- Fast Built-in Local CPU Engine ----------------

const PIECE_VAL = { p: 100, n: 320, b: 330, r: 500, q: 900, k: 20000 };

// Piece-square tables from White's perspective (index 0 = a8 .. 63 = h1)
const PST_PAWN = [
  0, 0, 0, 0, 0, 0, 0, 0,
  50, 50, 50, 50, 50, 50, 50, 50,
  10, 10, 20, 30, 30, 20, 10, 10,
  5, 5, 10, 28, 28, 10, 5, 5,
  0, 0, 0, 24, 24, 0, 0, 0,
  5, -5, -10, 0, 0, -10, -5, 5,
  5, 10, 10, -20, -20, 10, 10, 5,
  0, 0, 0, 0, 0, 0, 0, 0,
];
const PST_KNIGHT = [
  -50, -40, -30, -30, -30, -30, -40, -50,
  -40, -20, 0, 0, 0, 0, -20, -40,
  -30, 0, 12, 16, 16, 12, 0, -30,
  -30, 5, 16, 22, 22, 16, 5, -30,
  -30, 0, 16, 22, 22, 16, 0, -30,
  -30, 5, 12, 16, 16, 12, 5, -30,
  -40, -20, 0, 5, 5, 0, -20, -40,
  -50, -40, -30, -30, -30, -30, -40, -50,
];
const PST_BISHOP = [
  -20, -10, -10, -10, -10, -10, -10, -20,
  -10, 0, 0, 0, 0, 0, 0, -10,
  -10, 0, 8, 12, 12, 8, 0, -10,
  -10, 6, 8, 12, 12, 8, 6, -10,
  -10, 0, 12, 12, 12, 12, 0, -10,
  -10, 10, 10, 10, 10, 10, 10, -10,
  -10, 6, 0, 0, 0, 0, 6, -10,
  -20, -10, -10, -10, -10, -10, -10, -20,
];
const PST_ROOK = [
  0, 0, 0, 0, 0, 0, 0, 0,
  5, 10, 10, 10, 10, 10, 10, 5,
  -5, 0, 0, 0, 0, 0, 0, -5,
  -5, 0, 0, 0, 0, 0, 0, -5,
  -5, 0, 0, 0, 0, 0, 0, -5,
  -5, 0, 0, 0, 0, 0, 0, -5,
  -5, 0, 0, 0, 0, 0, 0, -5,
  0, 0, 0, 5, 5, 0, 0, 0,
];
const PST_QUEEN = [
  -20, -10, -10, -5, -5, -10, -10, -20,
  -10, 0, 0, 0, 0, 0, 0, -10,
  -10, 0, 5, 5, 5, 5, 0, -10,
  -5, 0, 5, 5, 5, 5, 0, -5,
  0, 0, 5, 5, 5, 5, 0, -5,
  -10, 5, 5, 5, 5, 5, 0, -10,
  -10, 0, 5, 0, 0, 0, 0, -10,
  -20, -10, -10, -5, -5, -10, -10, -20,
];
const PST_KING = [
  -30, -40, -40, -50, -50, -40, -40, -30,
  -30, -40, -40, -50, -50, -40, -40, -30,
  -30, -40, -40, -50, -50, -40, -40, -30,
  -30, -40, -40, -50, -50, -40, -40, -30,
  -20, -30, -30, -40, -40, -30, -30, -20,
  -10, -20, -20, -20, -20, -20, -20, -10,
  20, 20, 0, 0, 0, 0, 20, 20,
  20, 30, 10, 0, 0, 10, 30, 20,
];
const PST_BY_TYPE = { p: PST_PAWN, n: PST_KNIGHT, b: PST_BISHOP, r: PST_ROOK, q: PST_QUEEN, k: PST_KING };

function sqName(r, c) {
  return `${FILES[c]}${8 - r}`;
}

function isWhitePiece(ch) {
  return ch !== null && ch === ch.toUpperCase();
}

function pieceColor(ch) {
  if (!ch) return null;
  return isWhitePiece(ch) ? 'w' : 'b';
}

function parsePosition(fen) {
  const parts = String(fen || '').trim().split(/\s+/);
  const rows = (parts[0] || '').split('/');
  const board = new Array(64).fill(null);
  for (let r = 0; r < 8; r += 1) {
    let c = 0;
    const row = rows[r] || '';
    for (const ch of row) {
      if (ch >= '1' && ch <= '8') c += Number(ch);
      else if (c < 8) {
        board[r * 8 + c] = ch;
        c += 1;
      }
    }
  }
  const turn = parts[1] === 'b' ? 'b' : 'w';
  const castling = parts[2] || '-';
  let ep = -1;
  if (parts[3] && parts[3] !== '-' && parts[3].length >= 2) {
    const ec = FILES.indexOf(parts[3][0]);
    const er = 8 - Number(parts[3][1]);
    if (ec >= 0 && er >= 0 && er < 8) ep = er * 8 + ec;
  }
  return { board, turn, castling, ep };
}

function findKing(board, color) {
  const target = color === 'w' ? 'K' : 'k';
  for (let i = 0; i < 64; i += 1) {
    if (board[i] === target) return i;
  }
  return -1;
}

const KNIGHT_DIRS = [[-2, -1], [-2, 1], [-1, -2], [-1, 2], [1, -2], [1, 2], [2, -1], [2, 1]];
const BISHOP_DIRS = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
const ROOK_DIRS = [[-1, 0], [1, 0], [0, -1], [0, 1]];
const KING_DIRS = [...BISHOP_DIRS, ...ROOK_DIRS];

function attackersTo(board, sq, byColor) {
  const r = Math.floor(sq / 8);
  const c = sq % 8;
  const out = [];

  // Pawns
  const pawnDir = byColor === 'w' ? 1 : -1;
  const pawnCh = byColor === 'w' ? 'P' : 'p';
  const pr = r + pawnDir;
  if (pr >= 0 && pr < 8) {
    if (c - 1 >= 0 && board[pr * 8 + (c - 1)] === pawnCh) out.push(pr * 8 + (c - 1));
    if (c + 1 < 8 && board[pr * 8 + (c + 1)] === pawnCh) out.push(pr * 8 + (c + 1));
  }

  // Knights
  const knightCh = byColor === 'w' ? 'N' : 'n';
  for (const [dr, dc] of KNIGHT_DIRS) {
    const nr = r + dr;
    const nc = c + dc;
    if (nr >= 0 && nr < 8 && nc >= 0 && nc < 8 && board[nr * 8 + nc] === knightCh) out.push(nr * 8 + nc);
  }

  // Kings
  const kingCh = byColor === 'w' ? 'K' : 'k';
  for (const [dr, dc] of KING_DIRS) {
    const nr = r + dr;
    const nc = c + dc;
    if (nr >= 0 && nr < 8 && nc >= 0 && nc < 8 && board[nr * 8 + nc] === kingCh) out.push(nr * 8 + nc);
  }

  // Bishops / Queens
  const bCh = byColor === 'w' ? 'B' : 'b';
  const qCh = byColor === 'w' ? 'Q' : 'q';
  for (const [dr, dc] of BISHOP_DIRS) {
    let nr = r + dr;
    let nc = c + dc;
    while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
      const p = board[nr * 8 + nc];
      if (p) {
        if (p === bCh || p === qCh) out.push(nr * 8 + nc);
        break;
      }
      nr += dr;
      nc += dc;
    }
  }

  // Rooks / Queens
  const rCh = byColor === 'w' ? 'R' : 'r';
  for (const [dr, dc] of ROOK_DIRS) {
    let nr = r + dr;
    let nc = c + dc;
    while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
      const p = board[nr * 8 + nc];
      if (p) {
        if (p === rCh || p === qCh) out.push(nr * 8 + nc);
        break;
      }
      nr += dr;
      nc += dc;
    }
  }
  return out;
}

function isInCheck(board, color) {
  const kSq = findKing(board, color);
  if (kSq < 0) return false;
  return attackersTo(board, kSq, color === 'w' ? 'b' : 'w').length > 0;
}

function applyMoveOnCopy(pos, move) {
  const board = pos.board.slice();
  const piece = board[move.from];
  const lower = piece.toLowerCase();
  const isW = pos.turn === 'w';
  let ep = -1;
  let castling = pos.castling;

  if (move.ep) {
    const capSq = (isW ? Math.floor(move.to / 8) + 1 : Math.floor(move.to / 8) - 1) * 8 + (move.to % 8);
    board[capSq] = null;
  }
  if (move.castle === 'K') {
    board[61] = board[63];
    board[63] = null;
  } else if (move.castle === 'Q') {
    board[59] = board[56];
    board[56] = null;
  } else if (move.castle === 'k') {
    board[5] = board[7];
    board[7] = null;
  } else if (move.castle === 'q') {
    board[3] = board[0];
    board[0] = null;
  }
  board[move.to] = move.promo ? (isW ? move.promo.toUpperCase() : move.promo.toLowerCase()) : piece;
  board[move.from] = null;

  if (lower === 'p' && Math.abs(Math.floor(move.to / 8) - Math.floor(move.from / 8)) === 2) {
    ep = ((move.from + move.to) >> 1);
  }
  if (castling !== '-') {
    if (move.from === 60 || move.to === 60) castling = castling.replace(/[KQ]/g, '');
    if (move.from === 4 || move.to === 4) castling = castling.replace(/[kq]/g, '');
    if (move.from === 63 || move.to === 63) castling = castling.replace('K', '');
    if (move.from === 56 || move.to === 56) castling = castling.replace('Q', '');
    if (move.from === 7 || move.to === 7) castling = castling.replace('k', '');
    if (move.from === 0 || move.to === 0) castling = castling.replace('q', '');
    if (!castling) castling = '-';
  }
  return { board, turn: isW ? 'b' : 'w', castling, ep };
}

function generateLegalMoves(pos) {
  const { board, turn, castling, ep } = pos;
  const enemy = turn === 'w' ? 'b' : 'w';
  const pseudo = [];
  const push = (from, to, extra = {}) => pseudo.push({ from, to, ...extra });

  for (let i = 0; i < 64; i += 1) {
    const p = board[i];
    if (!p || pieceColor(p) !== turn) continue;
    const r = Math.floor(i / 8);
    const c = i % 8;
    const t = p.toLowerCase();

    if (t === 'p') {
      const dir = turn === 'w' ? -1 : 1;
      const startRow = turn === 'w' ? 6 : 1;
      const promoRow = turn === 'w' ? 0 : 7;
      const nr = r + dir;
      if (nr >= 0 && nr < 8) {
        const fwd = nr * 8 + c;
        if (!board[fwd]) {
          if (nr === promoRow) push(i, fwd, { promo: 'q' });
          else {
            push(i, fwd);
            if (r === startRow) {
              const fwd2 = (r + dir * 2) * 8 + c;
              if (!board[fwd2]) push(i, fwd2);
            }
          }
        }
        for (const dc of [-1, 1]) {
          const nc = c + dc;
          if (nc < 0 || nc >= 8) continue;
          const cap = nr * 8 + nc;
          if (board[cap] && pieceColor(board[cap]) === enemy) {
            if (nr === promoRow) push(i, cap, { promo: 'q', capture: true });
            else push(i, cap, { capture: true });
          } else if (cap === ep) {
            push(i, cap, { ep: true, capture: true });
          }
        }
      }
    } else if (t === 'n') {
      for (const [dr, dc] of KNIGHT_DIRS) {
        const nr = r + dr;
        const nc = c + dc;
        if (nr < 0 || nr >= 8 || nc < 0 || nc >= 8) continue;
        const sq = nr * 8 + nc;
        if (!board[sq] || pieceColor(board[sq]) === enemy) push(i, sq, { capture: Boolean(board[sq]) });
      }
    } else if (t === 'b' || t === 'r' || t === 'q') {
      const dirs = t === 'b' ? BISHOP_DIRS : t === 'r' ? ROOK_DIRS : KING_DIRS;
      for (const [dr, dc] of dirs) {
        let nr = r + dr;
        let nc = c + dc;
        while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
          const sq = nr * 8 + nc;
          if (!board[sq]) push(i, sq);
          else {
            if (pieceColor(board[sq]) === enemy) push(i, sq, { capture: true });
            break;
          }
          nr += dr;
          nc += dc;
        }
      }
    } else if (t === 'k') {
      for (const [dr, dc] of KING_DIRS) {
        const nr = r + dr;
        const nc = c + dc;
        if (nr < 0 || nr >= 8 || nc < 0 || nc >= 8) continue;
        const sq = nr * 8 + nc;
        if (!board[sq] || pieceColor(board[sq]) === enemy) push(i, sq, { capture: Boolean(board[sq]) });
      }
      if (turn === 'w' && i === 60 && !isInCheck(board, 'w')) {
        if (castling.includes('K') && !board[61] && !board[62] && !attackersTo(board, 61, 'b').length && !attackersTo(board, 62, 'b').length) {
          push(60, 62, { castle: 'K' });
        }
        if (castling.includes('Q') && !board[59] && !board[58] && !board[57] && !attackersTo(board, 59, 'b').length && !attackersTo(board, 58, 'b').length) {
          push(60, 58, { castle: 'Q' });
        }
      } else if (turn === 'b' && i === 4 && !isInCheck(board, 'b')) {
        if (castling.includes('k') && !board[5] && !board[6] && !attackersTo(board, 5, 'w').length && !attackersTo(board, 6, 'w').length) {
          push(4, 6, { castle: 'k' });
        }
        if (castling.includes('q') && !board[3] && !board[2] && !board[1] && !attackersTo(board, 3, 'w').length && !attackersTo(board, 2, 'w').length) {
          push(4, 2, { castle: 'q' });
        }
      }
    }
  }

  return pseudo.filter((m) => {
    const next = applyMoveOnCopy(pos, m);
    return !isInCheck(next.board, turn);
  });
}

function evaluateBoard(board, turn) {
  let score = 0; // positive favors White
  for (let i = 0; i < 64; i += 1) {
    const p = board[i];
    if (!p) continue;
    const t = p.toLowerCase();
    const isW = isWhitePiece(p);
    const val = PIECE_VAL[t] || 0;
    const pst = PST_BY_TYPE[t];
    const pstIdx = isW ? i : ((7 - Math.floor(i / 8)) * 8 + (i % 8));
    const bonus = pst ? pst[pstIdx] : 0;
    score += isW ? (val + bonus) : -(val + bonus);
  }
  return turn === 'w' ? score : -score;
}

function orderMoves(board, moves) {
  return moves.sort((a, b) => {
    const score = (m) => {
      let s = 0;
      if (m.capture && board[m.to]) s += 10 * (PIECE_VAL[board[m.to].toLowerCase()] || 100) - (PIECE_VAL[board[m.from].toLowerCase()] || 100);
      if (m.promo) s += 800;
      if (m.castle) s += 60;
      return s;
    };
    return score(b) - score(a);
  });
}

function negamax(pos, depth, alpha, beta) {
  if (depth <= 0) return evaluateBoard(pos.board, pos.turn);
  const moves = orderMoves(pos.board, generateLegalMoves(pos));
  if (!moves.length) {
    if (isInCheck(pos.board, pos.turn)) return -19000 - depth;
    return 0;
  }
  let best = -999999;
  for (const m of moves) {
    const next = applyMoveOnCopy(pos, m);
    const val = -negamax(next, depth - 1, -beta, -alpha);
    if (val > best) best = val;
    if (val > alpha) alpha = val;
    if (alpha >= beta) break;
  }
  return best;
}

function moveToUci(m) {
  const fr = Math.floor(m.from / 8);
  const fc = m.from % 8;
  const tr = Math.floor(m.to / 8);
  const tc = m.to % 8;
  return `${sqName(fr, fc)}${sqName(tr, tc)}${m.promo || ''}`;
}

function computeDefenses(pos) {
  const { board, turn } = pos;
  const enemy = turn === 'w' ? 'b' : 'w';
  const defenses = [];
  const seen = new Set();
  for (let sq = 0; sq < 64; sq += 1) {
    const p = board[sq];
    if (!p || pieceColor(p) !== turn || p.toLowerCase() === 'k') continue;
    const attackers = attackersTo(board, sq, enemy);
    if (!attackers.length) continue;
    const defenders = attackersTo(board, sq, turn);
    if (!defenders.length) continue;
    const targetName = sqName(Math.floor(sq / 8), sq % 8);
    for (const defSq of defenders) {
      if (defSq === sq) continue;
      const defName = sqName(Math.floor(defSq / 8), defSq % 8);
      const key = `${defName}->${targetName}`;
      if (seen.has(key)) continue;
      seen.add(key);
      defenses.push({ from: defName, to: targetName });
      if (defenses.length >= 6) return defenses;
    }
  }
  return defenses;
}

function formatCp(cp) {
  if (Math.abs(cp) >= 18000) return cp > 0 ? '#+' : '#-';
  const v = cp / 100;
  return `${v >= 0 ? '+' : ''}${v.toFixed(2)}`;
}

/**
 * Analyze a chess position 100% locally on the user's own CPU (no server call).
 * Returns the same payload shape as POST /api/analysis/position.
 */
export function analyzePositionLocalCpu(fen, { depth = 2, multipv = 4 } = {}) {
  const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
  const pos = parsePosition(fen);
  const legal = orderMoves(pos.board, generateLegalMoves(pos));
  const safeDepth = Math.max(1, Math.min(3, Number(depth) || 2));
  const results = [];

  for (const m of legal) {
    const next = applyMoveOnCopy(pos, m);
    const score = -negamax(next, safeDepth - 1, -999999, 999999);
    results.push({ move: m, score });
  }
  results.sort((a, b) => b.score - a.score);

  const lines = results.slice(0, Math.max(1, multipv)).map((item, idx) => {
    const uci = moveToUci(item.move);
    const piece = pos.board[item.move.from];
    const pType = piece ? piece.toLowerCase().toUpperCase() : '';
    const prefix = pType === 'P' ? (item.move.capture ? uci[0] : '') : pType;
    const capMark = item.move.capture ? 'x' : '';
    const san = item.move.castle === 'K' || item.move.castle === 'k'
      ? 'O-O'
      : item.move.castle === 'Q' || item.move.castle === 'q'
        ? 'O-O-O'
        : `${prefix}${capMark}${uci.slice(2, 4)}${item.move.promo ? `=${item.move.promo.toUpperCase()}` : ''}`;
    return {
      multipv: idx + 1,
      depth: safeDepth,
      score_cp: Math.round(item.score),
      mate_in: null,
      score_text: formatCp(item.score),
      uci,
      san,
      pv: [uci],
    };
  });

  const best = lines[0] || { score_cp: 0, score_text: '+0.00', uci: null };
  const t1 = typeof performance !== 'undefined' ? performance.now() : Date.now();
  return {
    ok: true,
    engine: 'local_cpu',
    engine_label: `Local CPU (${Math.round(t1 - t0)}ms)`,
    fen,
    depth: safeDepth,
    score_cp: best.score_cp,
    mate_in: null,
    score_text: best.score_text,
    best_move: best.uci,
    lines,
    defenses: computeDefenses(pos),
  };
}
