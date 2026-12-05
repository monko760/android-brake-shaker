"""Read iRacing live telemetry through pyirsdk.

pyirsdk is MIT-licensed and imported only when a session actually starts.
On a machine where iRacing is not running, startup returns without raising.
Shared memory exists only on Windows while the sim is in a session.
"""

from __future__ import annotations

import logging

from .detector import Sample

log = logging.getLogger(__name__)

_OPTIONAL = (
    "BrakeABSactive",
    "EngineWarnings",
    "PlayerCarSLShiftRPM",
    "PlayerCarSLBlinkRPM",
    "PlayerTrackSurfaceMaterial",
    "TireLF_RumblePitch",
    "TireRF_RumblePitch",
    "TireLR_RumblePitch",
    "TireRR_RumblePitch",
    "LFshockVel",
    "RFshockVel",
    "LRshockVel",
    "RRshockVel",
    "VertAccel_ST",
    "LongAccel_ST",
    "LatAccel_ST",
    "LFshockVel_ST",
    "RFshockVel_ST",
    "LRshockVel_ST",
    "RRshockVel_ST",
)


def _as_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, (list, tuple)):
        if not value:
            return default
        value = value[0]
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_samples(value) -> tuple[float, ...]:
    if isinstance(value, (list, tuple)) and len(value) > 1:
        out = []
        for item in value:
            try:
                out.append(float(item))
            except (TypeError, ValueError):
                continue
        return tuple(out)
    return ()


class TelemetrySession:
    def __init__(self) -> None:
        self.ir = None
        self.status = "iRacing not connected"
        self._logged_missing = False

    def close(self) -> None:
        ir = self.ir
        self.ir = None
        if ir is not None:
            try:
                ir.shutdown()
            except Exception:
                log.debug("telemetry shutdown failed", exc_info=True)

    def poll(self, long_accel_sign: float = 1.0) -> Sample | None:
        if self.ir is None or not self._connected():
            self._open()
            if self.ir is None:
                return None
        try:
            self.ir.freeze_var_buffer_latest()
            sample = self._read(long_accel_sign)
        except Exception as exc:
            self.status = f"telemetry read failed: {exc}"
            log.warning("%s", self.status)
            self.close()
            return None
        self.status = (
            f"iRacing connected  {sample.speed_mps * 3.6:.0f} km/h"
            f"  gear {sample.gear}  {sample.rpm:.0f} rpm"
        )
        return sample

    def _connected(self) -> bool:
        try:
            return bool(self.ir is not None and self.ir.is_initialized and self.ir.is_connected)
        except Exception:
            return False

    def _open(self) -> None:
        self.close()
        try:
            import irsdk
        except ImportError:
            self.status = "pyirsdk is not installed. In this folder run: py -3 -m pip install -r requirements.txt"
            return
        ir = irsdk.IRSDK()
        try:
            ok = ir.startup()
        except Exception as exc:
            self.status = (
                "iRacing shared memory is only available on Windows while the sim is running"
                f" ({exc})"
            )
            return
        if not ok:
            self.status = "Waiting for iRacing. Start a session and get in the car."
            try:
                ir.shutdown()
            except Exception:
                pass
            return
        self.ir = ir
        self.status = "iRacing connected"
        self._log_missing()

    def _log_missing(self) -> None:
        if self._logged_missing or self.ir is None:
            return
        self._logged_missing = True
        try:
            names = set(self.ir.var_headers_names)
        except Exception:
            return
        missing = [name for name in _OPTIONAL if name not in names]
        if missing:
            log.info("Optional telemetry not in this session: %s", ", ".join(missing))

    def _value(self, name: str):
        ir = self.ir
        if ir is None:
            return None
        try:
            if name not in ir.var_headers_names:
                return None
            return ir[name]
        except Exception:
            return None

    def _read(self, long_accel_sign: float) -> Sample:
        warnings = self._value("EngineWarnings")
        abs_active = self._value("BrakeABSactive")
        if abs_active is None:
            abs_norm: bool | None = None
        else:
            abs_norm = bool(abs_active)
        pitches = [
            _as_float(self._value(name))
            for name in (
                "TireLF_RumblePitch",
                "TireRF_RumblePitch",
                "TireLR_RumblePitch",
                "TireRR_RumblePitch",
            )
        ]
        shocks = [
            _as_float(self._value(name))
            for name in ("LFshockVel", "RFshockVel", "LRshockVel", "RRshockVel")
        ]
        shock_samples: list[float] = []
        for name in ("LFshockVel_ST", "RFshockVel_ST", "LRshockVel_ST", "RRshockVel_ST"):
            shock_samples.extend(_as_samples(self._value(name)))
        surface = self._value("PlayerTrackSurfaceMaterial")
        shift = self._value("PlayerCarSLShiftRPM")
        blink = self._value("PlayerCarSLBlinkRPM")
        on_track = self._value("IsOnTrack")
        gear = self._value("Gear")
        return Sample(
            time_s=_as_float(self._value("SessionTime")),
            speed_mps=_as_float(self._value("Speed")),
            rpm=_as_float(self._value("RPM")),
            gear=int(_as_float(gear)),
            throttle=_as_float(self._value("Throttle")),
            brake=_as_float(self._value("Brake")),
            lat_accel=_as_float(self._value("LatAccel")),
            long_accel=_as_float(self._value("LongAccel")) * long_accel_sign,
            vert_accel=_as_float(self._value("VertAccel"), 9.81),
            yaw_rate=_as_float(self._value("YawRate")),
            brake_abs_active=abs_norm,
            engine_warnings=int(_as_float(warnings)) if warnings is not None else 0,
            shift_rpm=_as_float(shift) if shift is not None else None,
            blink_rpm=_as_float(blink) if blink is not None else None,
            on_track=True if on_track is None else bool(on_track),
            track_surface=int(surface) if surface is not None else None,
            rumble_pitch_hz=max(pitches) if pitches else 0.0,
            shock_vel_mps=max((abs(value) for value in shocks), default=0.0),
            vert_samples=_as_samples(self._value("VertAccel_ST")),
            long_samples=_as_samples(self._value("LongAccel_ST")),
            lat_samples=_as_samples(self._value("LatAccel_ST")),
            shock_samples=tuple(shock_samples),
        )
