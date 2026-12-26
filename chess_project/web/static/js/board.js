// Interactive chess board component: drag & drop, click-to-move, premove,
// promotion picker, right-click arrows/highlights, legal-move markers and
// classification badges. It never computes chess legality itself — legal moves
// always come from the server/engine rules.

import { esc, pieceUrl, badgeForClassification } from './core.js';

const FILES = 'abcdefgh';
const RANKS = '12345678';

export function squareIndex(square) {
  const file = FILES.indexOf(square[0]);
  const rank = RANKS.indexOf(square[1]);
  if (file < 0 || rank < 0) return -1;
  return rank * 8 + file;
}

export function indexSquare(index) {
  return FILES[index % 8] + RANKS[Math.floor(index / 8)];
}

export function parseFen(fen) {
  const parts = String(fen || '').trim().split(/\s+/);
  const board = new Array(64).fill(null);
  if (parts.length < 2) return { board, turn: 'white', castling: '-', ep: '-', halfmove: 0, fullmove: 1 };
  const rows = parts[0].split('/');
  for (let row = 0; row < 8; row += 1) {
    let file = 0;
    const rank = 7 - row;
    for (const char of rows[row] || '') {
      if (/\d/.test(char)) {
        file += Number(char);
      } else if (file < 8) {
        board[rank * 8 + file] = char;
        file += 1;
      }
    }
  }
  return {
    board,
    turn: parts[1] === 'b' ? 'black' : 'white',
    castling: parts[2] || '-',
    ep: parts[3] || '-',
    halfmove: Number(parts[4] || 0),
    fullmove: Number(parts[5] || 1),
  };
}

export function pieceLetterFor(piece, color) {
  if (!piece) return '';
  const kind = piece.toUpperCase();
  return color === 'white' ? kind : kind.toLowerCase();
}

export function findKing(board, color) {
  const target = color === 'white' ? 'K' : 'k';
  return board.indexOf(target);
}

export function boardSquares(orientation = 'white') {
  const squares = [];
  const ranks = orientation === 'white' ? [7, 6, 5, 4, 3, 2, 1, 0] : [0, 1, 2, 3, 4, 5, 6, 7];
  const files = orientation === 'white' ? [0, 1, 2, 3, 4, 5, 6, 7] : [7, 6, 5, 4, 3, 2, 1, 0];
  for (const rank of ranks) {
    for (const file of files) squares.push(rank * 8 + file);
  }
  return squares;
}

const ARROW_COLORS = {
  none: '#7ee787',
  shift: '#f2c94c',
  ctrl: '#4f9cf9',
  alt: '#eb5757',
};

let activeDrag = null;
let sharedDragListeners = false;

function attachSharedDragListeners() {
  if (sharedDragListeners) return;
  window.addEventListener('pointermove', onSharedPointerMove, true);
  window.addEventListener('pointerup', onSharedPointerUp, true);
  window.addEventListener('pointercancel', onSharedPointerCancel, true);
  window.addEventListener('mouseup', onSharedMouseUp, true);
  window.addEventListener('touchend', onSharedPointerCancel, true);
  window.addEventListener('blur', onSharedWindowBlur);
  window.addEventListener('neon:modal-open', onSharedModalOpen);
  document.addEventListener('visibilitychange', onSharedVisibilityChange);
  sharedDragListeners = true;
}

function detachSharedDragListeners() {
  if (!sharedDragListeners) return;
  window.removeEventListener('pointermove', onSharedPointerMove, true);
  window.removeEventListener('pointerup', onSharedPointerUp, true);
  window.removeEventListener('pointercancel', onSharedPointerCancel, true);
  window.removeEventListener('mouseup', onSharedMouseUp, true);
  window.removeEventListener('touchend', onSharedPointerCancel, true);
  window.removeEventListener('blur', onSharedWindowBlur);
  window.removeEventListener('neon:modal-open', onSharedModalOpen);
  document.removeEventListener('visibilitychange', onSharedVisibilityChange);
  sharedDragListeners = false;
}

function startSharedDrag(board) {
  if (activeDrag) {
    const previousBoard = activeDrag.board;
    detachSharedDragListeners();
    activeDrag = null;
    previousBoard.cancelDrag();
  }
  activeDrag = { board };
  attachSharedDragListeners();
}

function clearSharedDrag() {
  const board = activeDrag?.board || null;
  detachSharedDragListeners();
  activeDrag = null;
  return board;
}

function onSharedPointerMove(event) {
  activeDrag?.board._onPointerMove(event);
}

function onSharedPointerUp(event) {
  const board = clearSharedDrag();
  board?._onPointerUp(event);
}

function onSharedMouseUp(event) {
  if (!activeDrag) return;
  const board = clearSharedDrag();
  board?._onPointerUp(event);
}

function onSharedPointerCancel() {
  clearSharedDrag()?.cancelDrag();
}

function onSharedWindowBlur() {
  clearSharedDrag()?.cancelDrag();
}

function onSharedModalOpen() {
  clearSharedDrag()?.cancelDrag();
}

function onSharedVisibilityChange() {
  if (document.hidden) clearSharedDrag()?.cancelDrag();
}

export class BoardView {
  constructor(container, options = {}) {
    this.container = container;
    this.options = {
      interactive: true,
      orientation: 'white',
      pieceSet: 'classic',
      premoveEnabled: false,
      onMove: () => {},
      onPremove: () => {},
      onSelect: () => {},
      onArrowChange: () => {},
      ...options,
    };
    this.fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
    this.board = new Array(64).fill(null);
    this.turn = 'white';
    this.legalMoves = [];
    this.lastMove = null;
    this.selected = null;
    this.hint = null;
    this.classifications = new Map();
    this.arrows = [];
    this.cheatArrows = [];
    this.highlights = new Map();
    this.premove = null;
    this.inCheck = false;
    this.coords = true;
    this.drag = null;
    this.rightDrag = null;
    this.promotionChoice = null;
    this.previousBoard = null;
    this.animatingMove = null;

    this.frame = document.createElement('div');
    this.frame.className = 'board-frame';
    this.boardEl = document.createElement('div');
    this.boardEl.className = 'board';
    this.boardEl.setAttribute('role', 'grid');
    this.boardEl.setAttribute('aria-label', 'Bàn cờ');
    this.frame.appendChild(this.boardEl);

    this.svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    this.svg.setAttribute('class', 'arrows-layer');
    this.svg.setAttribute('viewBox', '0 0 100 100');
    this.svg.setAttribute('preserveAspectRatio', 'none');
    this.frame.appendChild(this.svg);

    this.ghost = null;

    this.container.appendChild(this.frame);
    this._bindEvents();
    this.render();
  }

  setOptions(options = {}) {
    Object.assign(this.options, options);
    if (options.orientation) this.options.orientation = options.orientation;
    if (options.pieceSet) this.options.pieceSet = options.pieceSet;
    if (options.interactive !== undefined) this.options.interactive = Boolean(options.interactive);
    if (options.premoveEnabled !== undefined) this.options.premoveEnabled = Boolean(options.premoveEnabled);
    this.render();
  }

  setPosition(fen, { legalMoves = [], lastMove = null, inCheck = false, premove = null, animate = true } = {}) {
    this.cancelDrag({ render: false });
    const parsed = parseFen(fen);
    this.previousBoard = this.board.slice();
    this.fen = fen;
    this.board = parsed.board;
    this.turn = parsed.turn;
    this.legalMoves = legalMoves || [];
    this.lastMove = lastMove;
    this.inCheck = Boolean(inCheck);
    this.premove = premove;
    this.selected = null;
    this.promotionChoice = null;
    if (animate && lastMove && lastMove.from && lastMove.to) {
      this.animatingMove = { ...lastMove };
    } else {
      this.animatingMove = null;
    }
    this.render();
  }

  /** Optimistically apply a move on the client so pieces respond instantly (0ms latency). */
  previewMove(move) {
    if (!move || !move.from || !move.to) return;
    const fromIdx = squareIndex(move.from);
    const toIdx = squareIndex(move.to);
    if (fromIdx < 0 || toIdx < 0) return;
    const piece = this.board[fromIdx];
    if (!piece) return;
    const isWhite = piece === piece.toUpperCase();
    const lower = piece.toLowerCase();
    const promo = move.promotion ? String(move.promotion) : '';

    // En passant capture
    if (lower === 'p' && Math.abs((fromIdx % 8) - (toIdx % 8)) === 1 && !this.board[toIdx]) {
      const epIdx = Math.floor(fromIdx / 8) * 8 + (toIdx % 8);
      this.board[epIdx] = null;
    }
    // Castling rook shift
    if (lower === 'k' && Math.abs((toIdx % 8) - (fromIdx % 8)) === 2) {
      const rankBase = Math.floor(fromIdx / 8) * 8;
      if (toIdx % 8 === 6) {
        this.board[rankBase + 5] = this.board[rankBase + 7];
        this.board[rankBase + 7] = null;
      } else if (toIdx % 8 === 2) {
        this.board[rankBase + 3] = this.board[rankBase];
        this.board[rankBase] = null;
      }
    }
    this.board[toIdx] = promo ? (isWhite ? promo.toUpperCase() : promo.toLowerCase()) : piece;
    this.board[fromIdx] = null;
    this.lastMove = { from: move.from, to: move.to };
    this.legalMoves = [];
    this.selected = null;
    this.promotionChoice = null;
    this.animatingMove = null;
    this.turn = this.turn === 'white' ? 'black' : 'white';
    this.render();
  }

  setLegalMoves(legalMoves) {
    this.legalMoves = legalMoves || [];
    this.render();
  }

  setOrientation(orientation) {
    this.options.orientation = orientation === 'black' ? 'black' : 'white';
    this.render();
  }

  flip() {
    this.setOrientation(this.options.orientation === 'white' ? 'black' : 'white');
  }

  setPieceSet(pieceSet) {
    this.options.pieceSet = pieceSet === 'neon' ? 'neon' : 'classic';
    this.render();
  }

  setHint(hint) {
    this.hint = hint || null;
    this.render();
  }

  clearHint() {
    this.hint = null;
    this.render();
  }

  setClassification(square, classification) {
    if (!square || !classification) this.classifications.delete(square);
    else this.classifications.set(square, classification);
    this.render();
  }

  clearClassifications() {
    this.classifications.clear();
    this.render();
  }

  setArrows(arrows = []) {
    this.arrows = arrows.filter((arrow) => arrow && arrow.from && arrow.to).map((arrow) => ({
      from: arrow.from,
      to: arrow.to,
      color: arrow.color || ARROW_COLORS.none,
    }));
    this.render();
  }

  setCheatArrows(arrows = []) {
    this.cheatArrows = (arrows || []).filter((arrow) => arrow && arrow.from && arrow.to).map((arrow) => ({
      from: arrow.from,
      to: arrow.to,
      color: arrow.color || '#26a65b',
      dashed: Boolean(arrow.dashed),
      opacity: arrow.opacity !== undefined ? arrow.opacity : 0.88,
      label: arrow.label !== undefined && arrow.label !== null ? String(arrow.label) : '',
      labelBg: arrow.labelBg || arrow.color || '#e67e22',
      width: arrow.width || 2.6,
      isKnight: Boolean(arrow.isKnight),
    }));
    this.render();
  }

  clearCheatArrows() {
    this.cheatArrows = [];
    this.render();
  }

  clearUserAnnotations() {
    this.arrows = [];
    this.cheatArrows = [];
    this.highlights.clear();
    this.render();
  }

  setHighlights(map) {
    this.highlights = new Map(map || []);
    this.render();
  }

  setInteractive(value) {
    this.options.interactive = Boolean(value);
    if (!this.options.interactive) this.cancelDrag({ render: false });
    this.render();
  }

  setPremoveEnabled(value) {
    this.options.premoveEnabled = Boolean(value);
  }

  setCoords(visible) {
    this.coords = Boolean(visible);
    this.render();
  }

  get orientation() {
    return this.options.orientation;
  }

  setSlam() {
    this.boardEl.classList.remove('slam');
    void this.boardEl.offsetWidth;
    this.boardEl.classList.add('slam');
    window.setTimeout(() => this.boardEl.classList.remove('slam'), 480);
  }

  _bindEvents() {
    this.boardEl.addEventListener('contextmenu', (event) => event.preventDefault());
    this.boardEl.addEventListener('pointerdown', (event) => this._onPointerDown(event));
    this.boardEl.addEventListener('dragstart', (event) => event.preventDefault());
  }

  _squareFromPoint(clientX, clientY) {
    const element = document.elementFromPoint(clientX, clientY);
    const squareEl = element ? element.closest('.square') : null;
    if (!squareEl || !this.boardEl.contains(squareEl)) return null;
    return squareEl.dataset.square || null;
  }

  _isHumanTurnForPremove() {
    if (!this.options.premoveEnabled) return false;
    return this.turn !== this.options.humanColor;
  }

  _onPointerDown(event) {
    const squareEl = event.target.closest('.square');
    if (!squareEl) return;
    const square = squareEl.dataset.square;
    if (event.button === 2) {
      event.preventDefault();
      this.rightDrag = {
        from: square,
        x: event.clientX,
        y: event.clientY,
        color: this._arrowColor(event),
        current: square,
      };
      startSharedDrag(this);
      return;
    }
    if (event.button !== 0) return;
    event.preventDefault();

    if (!this.options.interactive) return;

    const piece = this.board[squareIndex(square)];
    const myTurn = !this.options.humanColor || this.options.humanColor === this.turn;
    const allowPremove = this.options.premoveEnabled && !myTurn;

    if (!myTurn && !allowPremove) return;

    if (this.selected && this._canMove(this.selected, square)) {
      this._attemptMove(this.selected, square);
      return;
    }

    if (piece && this._pieceBelongsToMover(piece, allowPremove)) {
      this.selected = square;
      this.options.onSelect(square);
      this.render();
      this.drag = {
        from: square,
        piece,
        x: event.clientX,
        y: event.clientY,
        pointerId: event.pointerId,
        moved: false,
        premove: allowPremove,
      };
      startSharedDrag(this);
      return;
    }

    this.selected = null;
    this.render();
  }

  _arrowColor(event) {
    if (event.shiftKey) return ARROW_COLORS.shift;
    if (event.ctrlKey) return ARROW_COLORS.ctrl;
    if (event.altKey) return ARROW_COLORS.alt;
    return ARROW_COLORS.none;
  }

  _pieceBelongsToMover(piece, allowPremove) {
    if (!piece) return false;
    const whitePiece = piece === piece.toUpperCase();
    const moverIsWhite = allowPremove
      ? this.options.humanColor !== this.turn
      : this.turn === 'white';
    return whitePiece === moverIsWhite;
  }

  _canMove(from, to) {
    if (!this.legalMoves.length) return false;
    return this.legalMoves.some((move) => move.from === from && move.to === to);
  }

  _movesFromTo(from, to) {
    return this.legalMoves.filter((move) => move.from === from && move.to === to);
  }

  _attemptMove(from, to) {
    const candidates = this._movesFromTo(from, to);
    const isPremove = this.options.premoveEnabled && this.options.humanColor && this.turn !== this.options.humanColor;

    if (!candidates.length) {
      if (isPremove) {
        // Premoves are validated by the server when the turn arrives.
        this.selected = null;
        this.options.onPremove?.({ from, to, uci: `${from}${to}` });
        this.render();
      }
      return;
    }

    const needsPromotion = candidates.some((move) => move.promotion) || candidates.length > 1;
    if (needsPromotion) {
      this.promotionChoice = { from, to, candidates, isPremove };
      this.render();
      return;
    }
    this._emitMove(candidates[0], isPremove);
  }

  _emitMove(move, isPremove) {
    this.selected = null;
    this.promotionChoice = null;
    const payload = {
      from: move.from,
      to: move.to,
      uci: move.uci || `${move.from}${move.to}${move.promotion || ''}`,
      promotion: move.promotion || null,
      premove: Boolean(isPremove),
    };
    this.options.onMove(payload);
  }

  _choosePromotion(pieceKind) {
    const choice = this.promotionChoice;
    if (!choice) return;
    const promotion = pieceKind.toLowerCase();
    const match = choice.candidates.find((move) => (move.promotion || '').toLowerCase() === promotion)
      || { ...choice.candidates[0], promotion, uci: `${choice.from}${choice.to}${promotion}` };
    this._emitMove({ ...match, promotion, uci: `${choice.from}${choice.to}${promotion}` }, choice.isPremove);
  }

  _onPointerMove(event) {
    if (this.rightDrag) {
      const square = this._squareFromPoint(event.clientX, event.clientY);
      this.rightDrag.current = square || this.rightDrag.from;
      this._drawArrows([...this.arrows, { from: this.rightDrag.from, to: this.rightDrag.current, color: this.rightDrag.color }]);
      return;
    }
    if (!this.drag) return;
    const dx = event.clientX - this.drag.x;
    const dy = event.clientY - this.drag.y;
    if (!this.drag.moved && Math.hypot(dx, dy) > 6) {
      this.drag.moved = true;
      this._showDragGhost(event.clientX, event.clientY);
      const sourceEl = this.boardEl.querySelector(`.square[data-square="${this.drag.from}"] .piece`);
      if (sourceEl) sourceEl.classList.add('dragging');
    }
    if (this.drag.moved) {
      this.ghost.style.left = `${event.clientX}px`;
      this.ghost.style.top = `${event.clientY}px`;
    }
  }

  _onPointerUp(event) {
    if (this.rightDrag) {
      const target = this._squareFromPoint(event.clientX, event.clientY) || this.rightDrag.from;
      const from = this.rightDrag.from;
      const color = this.rightDrag.color;
      this.rightDrag = null;
      if (target === from) {
        if (this.highlights.has(from)) this.highlights.delete(from);
        else this.highlights.set(from, color);
        this.options.onArrowChange?.();
      } else {
        const existing = this.arrows.findIndex((arrow) => arrow.from === from && arrow.to === target && arrow.color === color);
        if (existing >= 0) this.arrows.splice(existing, 1);
        else this.arrows.push({ from, to: target, color });
        this.options.onArrowChange?.();
      }
      this.render();
      return;
    }

    if (!this.drag) return;
    const drag = this.drag;
    this.drag = null;
    this._clearDragVisual();
    const target = this._squareFromPoint(event.clientX, event.clientY);
    if (!drag.moved) {
      return; // Click selection already handled in pointerdown.
    }
    if (!target || target === drag.from) {
      this.selected = null;
      this.render();
      return;
    }
    if (drag.premove) {
      const moves = this._movesFromTo(drag.from, target);
      if (moves.length) {
        this._attemptMove(drag.from, target);
      } else {
        this.options.onPremove?.({ from: drag.from, to: target, uci: `${drag.from}${target}` });
        this.selected = null;
        this.render();
      }
      return;
    }
    if (!this._movesFromTo(drag.from, target).length) {
      this.selected = null;
      this.render();
      return;
    }
    this._attemptMove(drag.from, target);
  }

  cancelDrag({ render = true } = {}) {
    if (activeDrag?.board === this) {
      detachSharedDragListeners();
      activeDrag = null;
    }
    const hadInteraction = Boolean(this.drag || this.rightDrag || this.ghost);
    this.rightDrag = null;
    this.drag = null;
    this.selected = null;
    this.promotionChoice = null;
    this._clearDragVisual();
    if (render && hadInteraction) this.render();
  }

  _showDragGhost(clientX, clientY) {
    this._removeDragGhost();
    const sqEl = this.boardEl.querySelector(`.square[data-square="${this.drag.from}"]`);
    const size = sqEl ? Math.max(40, Math.round(sqEl.getBoundingClientRect().width * 0.88)) : 72;
    const ghost = document.createElement('img');
    ghost.className = 'drag-ghost';
    ghost.alt = '';
    ghost.draggable = false;
    ghost.src = pieceUrl(this.drag.piece, this.options.pieceSet);
    ghost.style.cssText = `position:fixed;z-index:250;width:${size}px;height:${size}px;pointer-events:none;transform:translate(-50%,-50%);filter:drop-shadow(0 6px 10px rgba(0,0,0,.45));`;
    ghost.style.left = `${clientX}px`;
    ghost.style.top = `${clientY}px`;
    document.body.appendChild(ghost);
    this.ghost = ghost;
  }

  _removeDragGhost() {
    this.ghost?.remove();
    this.ghost = null;
    document.querySelectorAll('.drag-ghost').forEach((el) => el.remove());
  }

  _clearDragVisual() {
    this._removeDragGhost();
    this.boardEl.querySelectorAll('.piece.dragging').forEach((piece) => piece.classList.remove('dragging'));
  }

  render() {
    if (!this.drag) this._removeDragGhost();
    const squares = boardSquares(this.options.orientation);
    const legalByFrom = new Map();
    for (const move of this.legalMoves) {
      if (!legalByFrom.has(move.from)) legalByFrom.set(move.from, []);
      legalByFrom.get(move.from).push(move);
    }
    const selectedTargets = this.selected ? legalByFrom.get(this.selected) || [] : [];
    const targetMap = new Map();
    for (const move of selectedTargets) targetMap.set(move.to, move);

    const lastFrom = this.lastMove?.from;
    const lastTo = this.lastMove?.to;
    const kingSquare = this.inCheck ? findKing(this.board, this.turn) : -1;

    const html = squares.map((index) => {
      const square = indexSquare(index);
      const file = index % 8;
      const rank = Math.floor(index / 8);
      const isLight = (file + rank) % 2 === 1;
      const piece = this.board[index];
      const classes = ['square', isLight ? 'light' : 'dark'];
      if (square === lastFrom || square === lastTo) classes.push('last-move');
      if (square === this.selected) classes.push('selected');
      if (this.hint?.from === square) classes.push('hint-source');
      if (this.hint?.to === square) classes.push('hint-target');
      if (this.highlights.has(square)) classes.push('arrow-highlight');
      if (index === kingSquare) classes.push('in-check');
      if (this.premove && (this.premove.startsWith(square) || this.premove.slice(2, 4) === square)) classes.push('premove-square');

      const target = targetMap.get(square);
      let marker = '';
      if (target) {
        marker = piece ? '<span class="capture-ring"></span>' : '<span class="legal-dot"></span>';
      }
      if (this.premove && this.premove.slice(2, 4) === square) marker = '<span class="premove-dot"></span>';

      let badge = '';
      const classification = this.classifications.get(square);
      if (classification) {
        const info = badgeForClassification(classification);
        badge = `<span class="class-badge ${info.cls}" title="${esc(classification)}">${esc(info.symbol)}</span>`;
      }

      const showRank = this._shouldShowRank(file);
      const showFile = this._shouldShowFile(rank);
      const highlightStyle = this.highlights.has(square) ? `style="--highlight-color:${this.highlights.get(square)}"` : '';

      const pieceHtml = piece
        ? `<img class="piece" src="${pieceUrl(piece, this.options.pieceSet)}" alt="${esc(piece)}" draggable="false">`
        : '';
      return `
        <div class="${classes.join(' ')}" data-square="${square}" role="gridcell" ${highlightStyle}>
          ${showRank ? `<span class="coord-rank">${square[1]}</span>` : ''}
          ${showFile ? `<span class="coord-file">${square[0]}</span>` : ''}
          ${pieceHtml}
          ${marker}
          ${badge}
        </div>
      `;
    }).join('');

    this.boardEl.innerHTML = html;
    this._drawArrows(this._allVisibleArrows());
    this._renderPromotionPicker();

    if (this.animatingMove) {
      const move = this.animatingMove;
      this.animatingMove = null;
      this._animateLastMove(move);
    }
  }

  _shouldShowRank(file) {
    return this.options.orientation === 'white' ? file === 0 : file === 7;
  }

  _shouldShowFile(rank) {
    return this.options.orientation === 'white' ? rank === 0 : rank === 7;
  }

  _allVisibleArrows() {
    const list = this.cheatArrows.slice();
    if (this.hint?.from && this.hint?.to) {
      list.push({ from: this.hint.from, to: this.hint.to, color: '#26a65b', width: 2.8, opacity: 0.9 });
    }
    return list.concat(this.arrows.slice());
  }

  _pointForSquare(square) {
    const index = squareIndex(square);
    if (index < 0) return { x: 50, y: 50 };
    const file = index % 8;
    const rank = Math.floor(index / 8);
    const col = this.options.orientation === 'white' ? file : 7 - file;
    const row = this.options.orientation === 'white' ? 7 - rank : rank;
    return { x: (col + 0.5) * 12.5, y: (row + 0.5) * 12.5 };
  }

  _drawArrows(list) {
    const markerIds = new Map();
    const defsParts = [];
    const markerFor = (color) => {
      const safe = String(color || '#2ea043').trim();
      if (!markerIds.has(safe)) {
        const id = `arrow-head-${safe.replace(/[^a-zA-Z0-9]/g, '') || 'default'}`;
        markerIds.set(safe, id);
        defsParts.push(
          `<marker id="${id}" viewBox="0 0 10 10" refX="7.2" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto-start-reverse">`
          + `<path d="M 0 0 L 10 5 L 0 10 z" fill="${safe}"/>`
          + `</marker>`
        );
      }
      return markerIds.get(safe);
    };

    const items = list.map((arrow) => {
      if (arrow.from === arrow.to) return '';
      const from = this._pointForSquare(arrow.from);
      const to = this._pointForSquare(arrow.to);
      const dx = to.x - from.x;
      const dy = to.y - from.y;
      const colFrom = FILES.indexOf(arrow.from[0]);
      const rankFrom = Number(arrow.from[1]) - 1;
      const colTo = FILES.indexOf(arrow.to[0]);
      const rankTo = Number(arrow.to[1]) - 1;
      const df = Math.abs(colTo - colFrom);
      const dr = Math.abs(rankTo - rankFrom);
      const isKnight = arrow.isKnight || ((df === 1 && dr === 2) || (df === 2 && dr === 1));
      const color = arrow.color || '#2ea043';
      const markerId = markerFor(color);
      const width = Number(arrow.width || 2.6);
      const opacity = arrow.opacity !== undefined ? Number(arrow.opacity) : 0.88;
      const dashAttr = arrow.dashed ? 'stroke-dasharray="4.2 2.5"' : '';
      const trim = 2.6;

      let shapeHtml = '';
      if (isKnight) {
        let corner;
        if (Math.abs(dy) >= Math.abs(dx)) {
          corner = { x: from.x, y: to.y };
        } else {
          corner = { x: to.x, y: from.y };
        }
        const legDx = to.x - corner.x;
        const legDy = to.y - corner.y;
        const legLen = Math.hypot(legDx, legDy) || 1;
        const endX = to.x - (legDx / legLen) * trim;
        const endY = to.y - (legDy / legLen) * trim;
        const d = `M ${from.x} ${from.y} L ${corner.x} ${corner.y} L ${endX} ${endY}`;
        shapeHtml = `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" ${dashAttr} marker-end="url(#${markerId})" opacity="${opacity}"/>`;
      } else {
        const length = Math.hypot(dx, dy) || 1;
        const x1 = from.x + (dx / length) * 1.7;
        const y1 = from.y + (dy / length) * 1.7;
        const x2 = to.x - (dx / length) * trim;
        const y2 = to.y - (dy / length) * trim;
        shapeHtml = `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${width}" stroke-linecap="round" ${dashAttr} marker-end="url(#${markerId})" opacity="${opacity}"/>`;
      }

      let badgeHtml = '';
      if (arrow.label) {
        const labelBg = arrow.labelBg || color;
        badgeHtml = `
          <g opacity="0.96">
            <circle cx="${to.x}" cy="${to.y}" r="3.45" fill="${labelBg}"/>
            <text x="${to.x}" y="${to.y + 0.15}" text-anchor="middle" dominant-baseline="central" fill="#ffffff" font-size="3.9" font-weight="800" font-family="system-ui, -apple-system, sans-serif">${arrow.label}</text>
          </g>
        `;
      }
      return shapeHtml + badgeHtml;
    }).join('');
    this.svg.innerHTML = `<defs>${defsParts.join('')}</defs>` + items;
  }

  _renderPromotionPicker() {
    this.frame.querySelector('.promotion-picker')?.remove();
    if (!this.promotionChoice) return;
    const { from, to } = this.promotionChoice;
    const color = this.turn === 'white' ? 'white' : 'black';
    const picker = document.createElement('div');
    picker.className = 'promotion-picker';
    const file = FILES.indexOf(to[0]);
    const rank = Number(to[1]) - 1;
    const col = this.options.orientation === 'white' ? file : 7 - file;
    const row = this.options.orientation === 'white' ? 7 - rank : rank;
    picker.style.left = `calc(8px + ${col} * ((100% - 16px) / 8))`;
    picker.style.top = row > 3 ? '8px' : 'auto';
    if (row <= 3) {
      const offset = (7 - row) * 12.5;
      picker.style.bottom = `calc(8px + ${offset}%)`;
    }
    const order = ['q', 'r', 'b', 'n'];
    for (const kind of order) {
      const button = document.createElement('button');
      button.type = 'button';
      button.title = { q: 'Hậu', r: 'Xe', b: 'Tượng', n: 'Mã' }[kind];
      const letter = color === 'white' ? kind.toUpperCase() : kind;
      button.innerHTML = `<img src="${pieceUrl(letter, this.options.pieceSet)}" alt="${button.title}">`;
      button.addEventListener('click', (event) => {
        event.stopPropagation();
        this._choosePromotion(kind);
      });
      picker.appendChild(button);
    }
    this.frame.appendChild(picker);
  }

  _animateLastMove(move) {
    const fromEl = this.boardEl.querySelector(`.square[data-square="${move.from}"]`);
    const toEl = this.boardEl.querySelector(`.square[data-square="${move.to}"]`);
    const pieceEl = toEl?.querySelector('.piece');
    if (!fromEl || !toEl || !pieceEl) return;
    const fromRect = fromEl.getBoundingClientRect();
    const toRect = toEl.getBoundingClientRect();
    const dx = fromRect.left - toRect.left;
    const dy = fromRect.top - toRect.top;
    if (!dx && !dy) return;
    pieceEl.style.transition = 'none';
    pieceEl.style.transform = `translate(${dx}px, ${dy}px)`;
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        pieceEl.style.transition = 'transform .22s cubic-bezier(.22,1,.36,1)';
        pieceEl.style.transform = 'translate(0, 0)';
      });
    });
  }

  destroy() {
    this.cancelDrag({ render: false });
    this.container.innerHTML = '';
  }
}

export default BoardView;
