"""Board animation controller for moves, captures and transient effects.

The controller is independent from painting and interaction code. It keeps a
small move queue, runs one QVariantAnimation at a time at Qt's display refresh
rate, and exposes progress values that BoardWidget renders.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from PyQt6.QtCore import QEasingCurve, QObject, QVariantAnimation, pyqtSignal


FILES = "abcdefgh"
RANKS = "12345678"


def _square_index(square: str) -> int:
    if not square or len(square) < 2:
        return -1
    file_index = FILES.find(square[0])
    rank_index = RANKS.find(square[1])
    if file_index < 0 or rank_index < 0:
        return -1
    return rank_index * 8 + file_index


ANIMATION_SPEED_MULTIPLIERS: dict[str, float] = {
    "off": 0.0,
    "fast": 0.62,
    "normal": 1.0,
    "slow": 1.45,
}

MIN_MOVE_DURATION_MS = 120
MAX_MOVE_DURATION_MS = 260


@dataclass(slots=True)
class Particle:
    angle: float
    speed: float
    size: float
    color: str


@dataclass(slots=True)
class MoveAnimation:
    from_square: str
    to_square: str
    piece: str
    before_board: list[str | None]
    after_board: list[str | None]
    captured_piece: str | None = None
    captured_square: str | None = None
    is_castle: bool = False
    rook_from: str | None = None
    rook_to: str | None = None
    rook_piece: str | None = None
    is_en_passant: bool = False
    promotion_piece: str | None = None
    is_knight: bool = False
    is_check: bool = False
    is_checkmate: bool = False
    distance: float = 1.0
    duration_ms: int = 185
    progress: float = 0.0
    sound: str = "move"
    particles: list[Particle] = field(default_factory=list)

    @property
    def is_capture(self) -> bool:
        return bool(self.captured_piece)

    @property
    def moving_piece(self) -> str:
        if self.promotion_piece and self.progress >= 0.86:
            return self.promotion_piece
        return self.piece


def move_duration_ms(distance: float, mode: str = "normal") -> int:
    """Scale move duration with distance and the selected animation mode."""
    normalized = str(mode or "normal").strip().lower()
    multiplier = ANIMATION_SPEED_MULTIPLIERS.get(normalized, 1.0)
    if multiplier <= 0.0:
        return 0
    span = min(1.0, max(0.0, (float(distance) - 1.0) / 6.0))
    base = MIN_MOVE_DURATION_MS + span * (MAX_MOVE_DURATION_MS - MIN_MOVE_DURATION_MS)
    return max(55, int(round(base * multiplier)))


def generate_particles(seed: int, count: int = 12) -> list[Particle]:
    rng = random.Random(seed)
    colors = ("#ffd166", "#f4a261", "#ef476f", "#ffffff", "#ffb703")
    particles: list[Particle] = []
    for index in range(max(4, int(count))):
        angle = (math.tau * index / max(4, int(count))) + rng.uniform(-0.35, 0.35)
        particles.append(
            Particle(
                angle=angle,
                speed=rng.uniform(0.55, 1.45),
                size=rng.uniform(0.035, 0.085),
                color=colors[index % len(colors)],
            )
        )
    return particles


class BoardAnimationController(QObject):
    """Queue and timing controller for board move and feedback animations."""

    updated = pyqtSignal()
    soundCue = pyqtSignal(str)
    animationFinished = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mode = "normal"
        self._particles_enabled = True
        self._queue: list[MoveAnimation] = []
        self._current: MoveAnimation | None = None
        self._move_animation: QVariantAnimation | None = None
        self._check_animation: QVariantAnimation | None = None
        self._shake_animation: QVariantAnimation | None = None
        self._fade_animation: QVariantAnimation | None = None
        self._check_pulse = 0.0
        self._shake_progress = 0.0
        self._last_move_fade = 1.0
        self._check_sound_emitted = False
        self._end_sound_emitted = False

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def particles_enabled(self) -> bool:
        return self._particles_enabled

    @property
    def current(self) -> MoveAnimation | None:
        return self._current

    @property
    def queue_length(self) -> int:
        return len(self._queue)

    @property
    def is_animating(self) -> bool:
        return self._current is not None

    @property
    def move_animation(self) -> QVariantAnimation | None:
        return self._move_animation

    @property
    def check_pulse(self) -> float:
        return self._check_pulse

    @property
    def shake_progress(self) -> float:
        return self._shake_progress

    @property
    def last_move_fade(self) -> float:
        return self._last_move_fade

    def set_mode(self, mode: str) -> None:
        normalized = str(mode or "normal").strip().lower()
        if normalized not in ANIMATION_SPEED_MULTIPLIERS:
            normalized = "normal"
        self._mode = normalized
        if normalized == "off":
            self.finish_all()
            self._last_move_fade = 1.0
            self._check_pulse = 0.0
            self._shake_progress = 0.0
            self.updated.emit()

    def set_particles_enabled(self, enabled: bool) -> None:
        self._particles_enabled = bool(enabled)
        self.updated.emit()

    def prepare(self, animation: MoveAnimation) -> MoveAnimation:
        animation.duration_ms = move_duration_ms(animation.distance, self._mode)
        if animation.is_capture and self._particles_enabled and not animation.particles:
            from_index = max(0, _square_index(animation.from_square))
            to_index = max(0, _square_index(animation.to_square))
            seed = (from_index * 97 + to_index * 31) & 0x7FFFFFFF
            animation.particles = generate_particles(seed)
        if not self._particles_enabled:
            animation.particles = []
        return animation

    def enqueue(self, animation: MoveAnimation, *, skip_active: bool = False) -> None:
        self.prepare(animation)
        if self._mode == "off" or animation.duration_ms <= 0:
            self._emit_immediate_sounds(animation)
            self._last_move_fade = 1.0
            self._check_pulse = 0.0
            self._shake_progress = 0.0
            self.updated.emit()
            return
        if skip_active:
            self.finish_all()
        elif self._current is not None and len(self._queue) >= 3:
            self.finish_all()
        self._queue.append(animation)
        if self._current is None:
            self._start_next()

    def finish_current(self) -> None:
        animation = self._current
        had_animation = animation is not None
        if animation is not None:
            animation.progress = 1.0
        self._stop_move_animation()
        self._current = None
        if had_animation:
            self.animationFinished.emit()
        if self._queue:
            self._start_next()
        else:
            self.updated.emit()

    def finish_all(self) -> None:
        had_animation = self._current is not None or bool(self._queue)
        self._stop_move_animation()
        self._queue.clear()
        self._current = None
        if had_animation:
            self.animationFinished.emit()
        self.updated.emit()

    def reset_effects(self) -> None:
        self._stop_animation("check")
        self._stop_animation("shake")
        self._stop_animation("fade")
        self._check_pulse = 0.0
        self._shake_progress = 0.0
        self._last_move_fade = 1.0
        self.updated.emit()

    def skip_to_latest(self) -> None:
        self.finish_all()

    def start_last_move_fade(self) -> None:
        if self._mode == "off":
            self._last_move_fade = 1.0
            self.updated.emit()
            return
        self._stop_animation("fade")
        self._last_move_fade = 0.0
        duration = max(70, int(round(180 * ANIMATION_SPEED_MULTIPLIERS.get(self._mode, 1.0))))
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._on_fade_value)
        animation.finished.connect(self._on_fade_finished)
        self._fade_animation = animation
        animation.start()

    def start_check_pulse(self) -> None:
        if self._mode == "off":
            self._check_pulse = 0.0
            self.updated.emit()
            return
        self._stop_animation("check")
        duration = max(260, int(round(720 * ANIMATION_SPEED_MULTIPLIERS.get(self._mode, 1.0))))
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        animation.valueChanged.connect(self._on_check_value)
        animation.finished.connect(self._on_check_finished)
        self._check_animation = animation
        animation.start()

    def start_checkmate_shake(self) -> None:
        if self._mode == "off":
            self._shake_progress = 0.0
            self.updated.emit()
            return
        self._stop_animation("shake")
        duration = max(220, int(round(460 * ANIMATION_SPEED_MULTIPLIERS.get(self._mode, 1.0))))
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.OutQuad)
        animation.valueChanged.connect(self._on_shake_value)
        animation.finished.connect(self._on_shake_finished)
        self._shake_animation = animation
        animation.start()

    def _start_next(self) -> None:
        if not self._queue:
            self._current = None
            self.updated.emit()
            return
        animation = self._queue.pop(0)
        self._current = animation
        self._check_sound_emitted = False
        self._end_sound_emitted = False
        self._emit_primary_sound(animation)
        variant = QVariantAnimation(self)
        variant.setStartValue(0.0)
        variant.setEndValue(1.0)
        variant.setDuration(max(1, animation.duration_ms))
        variant.setEasingCurve(QEasingCurve.Type.OutCubic)
        variant.valueChanged.connect(self._on_move_value)
        variant.finished.connect(self._on_move_finished)
        self._move_animation = variant
        self.updated.emit()
        variant.start()

    def _on_move_value(self, value: Any) -> None:
        animation = self._current
        if animation is None:
            return
        animation.progress = max(0.0, min(1.0, float(value)))
        if animation.is_check and not self._check_sound_emitted and animation.progress >= 0.55:
            self._check_sound_emitted = True
            self.soundCue.emit("check")
        if animation.is_checkmate and not self._end_sound_emitted and animation.progress >= 0.86:
            self._end_sound_emitted = True
            self.soundCue.emit("end")
        self.updated.emit()

    def _on_move_finished(self) -> None:
        animation = self._current
        if animation is not None:
            if animation.is_check and not self._check_sound_emitted:
                self._check_sound_emitted = True
                self.soundCue.emit("check")
            if animation.is_checkmate and not self._end_sound_emitted:
                self._end_sound_emitted = True
                self.soundCue.emit("end")
            animation.progress = 1.0
        self._move_animation = None
        self._current = None
        self.animationFinished.emit()
        if self._queue:
            self._start_next()
        else:
            self.updated.emit()

    def _emit_primary_sound(self, animation: MoveAnimation) -> None:
        if animation.is_capture:
            self.soundCue.emit("capture")
        elif animation.is_castle:
            self.soundCue.emit("castle")
        else:
            self.soundCue.emit("move")

    def _emit_immediate_sounds(self, animation: MoveAnimation) -> None:
        self._emit_primary_sound(animation)
        if animation.is_check:
            self.soundCue.emit("check")
        if animation.is_checkmate:
            self.soundCue.emit("end")

    def _on_check_value(self, value: Any) -> None:
        self._check_pulse = max(0.0, min(1.0, float(value)))
        self.updated.emit()

    def _on_check_finished(self) -> None:
        self._check_pulse = 0.0
        self._check_animation = None
        self.updated.emit()

    def _on_shake_value(self, value: Any) -> None:
        self._shake_progress = max(0.0, min(1.0, float(value)))
        self.updated.emit()

    def _on_shake_finished(self) -> None:
        self._shake_progress = 0.0
        self._shake_animation = None
        self.updated.emit()

    def _on_fade_value(self, value: Any) -> None:
        self._last_move_fade = max(0.0, min(1.0, float(value)))
        self.updated.emit()

    def _on_fade_finished(self) -> None:
        self._last_move_fade = 1.0
        self._fade_animation = None
        self.updated.emit()

    def _stop_move_animation(self) -> None:
        animation = self._move_animation
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
        self._move_animation = None

    def _stop_animation(self, name: str) -> None:
        attribute = f"_{name}_animation"
        animation = getattr(self, attribute, None)
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
            setattr(self, attribute, None)


__all__ = [
    "ANIMATION_SPEED_MULTIPLIERS",
    "MIN_MOVE_DURATION_MS",
    "MAX_MOVE_DURATION_MS",
    "Particle",
    "MoveAnimation",
    "move_duration_ms",
    "generate_particles",
    "BoardAnimationController",
]
