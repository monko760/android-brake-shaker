"""Turn a telemetry sample into haptic cues.

The detector is pure: it does not touch the network or the iRacing SDK, so
the unit tests can feed it scripted samples.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import Config
from .protocol import DEFAULT_PATTERN, Cue, Effect, Flags, Pattern

# iRacing track-surface material ids for rumble strips (irsdk TrkSurf).
RUMBLE_SURFACES = frozenset({11, 12, 13, 14})
REV_LIMITER_BIT = 0x0020


@dataclass
class Sample:
    time_s: float
    speed_mps: float = 0.0
    rpm: float = 0.0
    gear: int = 0
    throttle: float = 0.0
    brake: float = 0.0
    lat_accel: float = 0.0
    long_accel: float = 0.0
    vert_accel: float = 9.81
    yaw_rate: float = 0.0
    brake_abs_active: bool | None = None
    engine_warnings: int = 0
    shift_rpm: float | None = None
    blink_rpm: float | None = None
    on_track: bool = True
    track_surface: int | None = None
    rumble_pitch_hz: float = 0.0
    shock_vel_mps: float = 0.0
    vert_samples: tuple[float, ...] = ()
    long_samples: tuple[float, ...] = ()
    lat_samples: tuple[float, ...] = ()
    shock_samples: tuple[float, ...] = ()


@dataclass
class Output:
    oneshots: list[Cue] = field(default_factory=list)
    continuous: dict[int, int] = field(default_factory=dict)


def _cue(effect: int, intensity: int, flags: int, duration_ms: int = 0, pattern: int | None = None) -> Cue:
    chosen = DEFAULT_PATTERN.get(effect, Pattern.DEFAULT) if pattern is None else pattern
    return Cue(effect, max(0, min(255, int(intensity))), flags, duration_ms, chosen)


class Detector:
    def __init__(self, config: Config):
        self.config = config
        self.reset()

    def reset(self) -> None:
        self._prev_gear: int | None = None
        self._prev_time: float | None = None
        self._baseline_vert: float | None = None
        self._prev_horiz: float | None = None
        self._lock_since: float | None = None
        self._last_gear_t = -1e9
        self._last_kerb_t = -1e9
        self._last_impact_t = -1e9
        self._last_shift_t = -1e9
        self._long_hist: list[float] = []

    def update(self, sample: Sample) -> Output:
        if self._prev_time is not None:
            dt = sample.time_s - self._prev_time
            if dt < 0 or dt > 0.5:
                self._baseline_vert = sample.vert_accel
                self._prev_horiz = _horiz(sample)
                self._lock_since = None
                self._long_hist.clear()
                self._prev_gear = sample.gear
                self._prev_time = sample.time_s
                return Output()

        if not sample.on_track:
            self._prev_gear = sample.gear
            self._lock_since = None
            self._prev_time = sample.time_s
            impact = self._impact(sample, allow=True) if self.config.impact.enabled else None
            if not self.config.impact.enabled:
                self._prev_horiz = _horiz(sample)
            return Output(oneshots=[impact] if impact else [])

        oneshots: list[Cue] = []
        continuous: dict[int, int] = {}
        abs_on = self._abs_active(sample)

        if self.config.abs.enabled and abs_on:
            continuous[Effect.ABS] = self.config.abs.intensity

        if self.config.kerb.enabled:
            if self._on_rumble(sample) and sample.speed_mps > 1.0:
                continuous[Effect.KERB] = self.config.kerb.intensity
            elif self._kerb_spike(sample):
                gap = self.config.kerb.min_interval_ms / 1000.0
                if sample.time_s - self._last_kerb_t >= gap:
                    oneshots.append(_cue(Effect.KERB, self.config.kerb.intensity, Flags.ONESHOT, 70))
                    self._last_kerb_t = sample.time_s
        else:
            self._track_vert_baseline(sample)

        if self.config.gear_shift.enabled and self._prev_gear is not None and sample.gear != self._prev_gear:
            gap = self.config.gear_shift.min_interval_ms / 1000.0
            if sample.time_s - self._last_gear_t >= gap:
                oneshots.append(_cue(Effect.GEAR_SHIFT, self.config.gear_shift.intensity, Flags.ONESHOT, 25))
                self._last_gear_t = sample.time_s
        self._prev_gear = sample.gear

        rev = self._rev_limiter(sample)
        if self.config.rev_limiter.enabled and rev:
            continuous[Effect.REV_LIMITER] = self.config.rev_limiter.intensity

        if self.config.shift_light.enabled and not rev:
            shift = self._shift_cue(sample)
            if shift is not None:
                oneshots.append(shift)

        if abs_on:
            self._lock_since = None
        elif self.config.wheel_lock.enabled and self._lock_held(sample):
            continuous[Effect.WHEEL_LOCK] = self.config.wheel_lock.intensity
        elif not self._lock_condition(sample):
            self._lock_since = None

        if self.config.wheelspin.enabled and self._spin(sample):
            continuous[Effect.WHEELSPIN] = self.config.wheelspin.intensity

        if self.config.impact.enabled:
            impact = self._impact(sample, allow=True)
            if impact is not None:
                oneshots.append(impact)
        else:
            self._prev_horiz = _horiz(sample)

        self._prev_time = sample.time_s
        return Output(oneshots, continuous)

    def _abs_active(self, sample: Sample) -> bool:
        settings = self.config.abs
        if sample.speed_mps < settings.min_speed_mps:
            return False
        if sample.brake_abs_active is not None:
            return bool(sample.brake_abs_active) and sample.brake > 0.02
        self._long_hist.append(sample.long_accel)
        if len(self._long_hist) > 8:
            self._long_hist = self._long_hist[-8:]
        if sample.brake < 0.45 or len(self._long_hist) < 6:
            return False
        mean = sum(self._long_hist) / len(self._long_hist)
        variance = sum((value - mean) ** 2 for value in self._long_hist) / len(self._long_hist)
        return math.sqrt(variance) >= settings.fallback_jitter

    def _on_rumble(self, sample: Sample) -> bool:
        if sample.track_surface in RUMBLE_SURFACES:
            return True
        return sample.rumble_pitch_hz >= self.config.kerb.rumble_pitch_hz

    def _track_vert_baseline(self, sample: Sample) -> float:
        if self._baseline_vert is None:
            self._baseline_vert = sample.vert_accel
            return 0.0
        base = self._baseline_vert
        deviation = abs(sample.vert_accel - base)
        for value in sample.vert_samples:
            deviation = max(deviation, abs(value - base))
        self._baseline_vert = base + 0.02 * (sample.vert_accel - base)
        return deviation

    def _kerb_spike(self, sample: Sample) -> bool:
        deviation = self._track_vert_baseline(sample)
        shock = sample.shock_vel_mps
        if sample.shock_samples:
            shock = max(shock, max(abs(value) for value in sample.shock_samples))
        settings = self.config.kerb
        return deviation >= settings.vert_delta_mps2 or shock >= settings.shock_vel_mps

    def _rev_limiter(self, sample: Sample) -> bool:
        if sample.engine_warnings & REV_LIMITER_BIT:
            return True
        redline = self.config.rev_limiter.redline_rpm
        return redline > 0 and sample.rpm >= redline

    def _shift_cue(self, sample: Sample) -> Cue | None:
        settings = self.config.shift_light
        target = sample.shift_rpm if sample.shift_rpm and sample.shift_rpm > 0 else None
        if target is None and self.config.rev_limiter.redline_rpm > 0:
            target = self.config.rev_limiter.redline_rpm
        if not target:
            return None
        start = target * settings.rpm_fraction
        if sample.rpm < start:
            return None
        blink = sample.blink_rpm if sample.blink_rpm and sample.blink_rpm > start else start + 400.0
        span = max(50.0, blink - start)
        over = max(0.0, min(1.0, (sample.rpm - start) / span))
        fastest = settings.min_interval_ms / 1000.0
        interval = 0.40 - (0.40 - fastest) * over
        if sample.time_s - self._last_shift_t < interval:
            return None
        self._last_shift_t = sample.time_s
        intensity = int(settings.intensity * (0.55 + 0.45 * over))
        return _cue(Effect.SHIFT_LIGHT, max(1, intensity), Flags.ONESHOT, 30)

    def _lock_condition(self, sample: Sample) -> bool:
        settings = self.config.wheel_lock
        if sample.brake < settings.brake_threshold or sample.speed_mps < settings.min_speed_mps:
            return False
        decel = max(0.0, -sample.long_accel)
        expected = sample.brake * settings.expected_decel_mps2
        if expected <= 0:
            return False
        return decel < expected * settings.decel_ratio

    def _lock_held(self, sample: Sample) -> bool:
        if not self._lock_condition(sample):
            self._lock_since = None
            return False
        if self._lock_since is None:
            self._lock_since = sample.time_s
            return False
        return sample.time_s - self._lock_since >= self.config.wheel_lock.hold_s

    def _spin(self, sample: Sample) -> bool:
        settings = self.config.wheelspin
        if sample.throttle < settings.throttle_threshold or sample.speed_mps < 2.0:
            return False
        if abs(sample.yaw_rate) >= settings.yaw_rate_rad_s and sample.speed_mps > 8.0:
            return True
        if sample.speed_mps < settings.launch_speed_mps and sample.rpm > 3500:
            expected = sample.throttle * settings.expected_accel_mps2
            if sample.long_accel < expected * 0.35:
                return True
        return False

    def _impact(self, sample: Sample, allow: bool) -> Cue | None:
        current = _horiz(sample)
        previous = self._prev_horiz
        delta = 0.0 if previous is None else abs(current - previous)
        if sample.long_samples and sample.lat_samples and len(sample.long_samples) == len(sample.lat_samples):
            series = [math.hypot(lon, lat) for lon, lat in zip(sample.long_samples, sample.lat_samples)]
            if series:
                steps = [abs(series[0] - (previous if previous is not None else series[0]))]
                steps.extend(abs(series[index] - series[index - 1]) for index in range(1, len(series)))
                delta = max(delta, max(steps))
        self._prev_horiz = current
        if not allow or previous is None:
            return None
        settings = self.config.impact
        if delta < settings.accel_delta_mps2:
            return None
        if sample.time_s - self._last_impact_t < settings.min_interval_ms / 1000.0:
            return None
        self._last_impact_t = sample.time_s
        over = min(1.0, delta / (settings.accel_delta_mps2 * 2.0))
        intensity = int(settings.intensity * (0.6 + 0.4 * over))
        return _cue(Effect.IMPACT, intensity, Flags.ONESHOT, 50)


def _horiz(sample: Sample) -> float:
    return math.hypot(sample.long_accel, sample.lat_accel)
