"""JSON config for which cues fire and how they reach the phone."""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)

APP_DIR_NAME = "AndroidBrakeShaker"
LEGACY_APP_DIR_NAME = "iRacingPhoneHaptics"

LINKS = ("auto", "wifi", "usb", "usb_tether", "bluetooth")

# One primary knob per effect, edited by the small window.
PRIMARY_KNOB = {
    "abs": ("min_speed_mps", "Min speed m/s"),
    "kerb": ("vert_delta_mps2", "Vert spike m/s^2"),
    "gear_shift": ("min_interval_ms", "Min gap ms"),
    "rev_limiter": ("redline_rpm", "Redline RPM, 0=sim only"),
    "shift_light": ("rpm_fraction", "Shift fraction"),
    "wheel_lock": ("brake_threshold", "Brake 0-1"),
    "wheelspin": ("throttle_threshold", "Throttle 0-1"),
    "impact": ("accel_delta_mps2", "Impact delta m/s^2"),
}

EFFECT_ORDER = (
    "abs",
    "kerb",
    "gear_shift",
    "rev_limiter",
    "shift_light",
    "wheel_lock",
    "wheelspin",
    "impact",
)

EFFECT_LABELS = {
    "abs": "ABS",
    "kerb": "Kerb / rumble",
    "gear_shift": "Gear shift",
    "rev_limiter": "Rev limiter",
    "shift_light": "Shift light",
    "wheel_lock": "Wheel lock",
    "wheelspin": "Wheelspin",
    "impact": "Impact",
}


@dataclass
class AbsSettings:
    enabled: bool = True
    intensity: int = 180
    min_speed_mps: float = 3.0
    fallback_jitter: float = 3.5


@dataclass
class KerbSettings:
    enabled: bool = True
    intensity: int = 220
    vert_delta_mps2: float = 8.0
    shock_vel_mps: float = 0.8
    rumble_pitch_hz: float = 1.0
    min_interval_ms: int = 50


@dataclass
class GearSettings:
    enabled: bool = True
    intensity: int = 160
    min_interval_ms: int = 60


@dataclass
class RevSettings:
    enabled: bool = True
    intensity: int = 210
    redline_rpm: float = 0.0


@dataclass
class ShiftSettings:
    enabled: bool = True
    intensity: int = 140
    rpm_fraction: float = 0.98
    min_interval_ms: int = 90


@dataclass
class LockSettings:
    enabled: bool = True
    intensity: int = 200
    brake_threshold: float = 0.55
    min_speed_mps: float = 12.0
    expected_decel_mps2: float = 14.0
    decel_ratio: float = 0.40
    hold_s: float = 0.10


@dataclass
class SpinSettings:
    enabled: bool = True
    intensity: int = 170
    throttle_threshold: float = 0.75
    yaw_rate_rad_s: float = 0.55
    launch_speed_mps: float = 18.0
    expected_accel_mps2: float = 6.0


@dataclass
class ImpactSettings:
    enabled: bool = True
    intensity: int = 255
    accel_delta_mps2: float = 18.0
    min_interval_ms: int = 150


@dataclass
class Config:
    phone_ip: str = ""
    phone_port: int = 47821
    discovery_port: int = 47820
    link: str = "auto"
    adb_path: str = ""
    adb_serial: str = ""
    bt_address: str = ""
    tick_hz: int = 60
    long_accel_sign: float = 1.0
    abs: AbsSettings = field(default_factory=AbsSettings)
    kerb: KerbSettings = field(default_factory=KerbSettings)
    gear_shift: GearSettings = field(default_factory=GearSettings)
    rev_limiter: RevSettings = field(default_factory=RevSettings)
    shift_light: ShiftSettings = field(default_factory=ShiftSettings)
    wheel_lock: LockSettings = field(default_factory=LockSettings)
    wheelspin: SpinSettings = field(default_factory=SpinSettings)
    impact: ImpactSettings = field(default_factory=ImpactSettings)


def _apply(cls, data):
    if not isinstance(data, dict):
        return cls()
    known = {item.name for item in fields(cls)}
    kwargs = {key: value for key, value in data.items() if key in known}
    return cls(**kwargs)


def _clamp_intensity(value: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(255, number))


def sanitize(config: Config) -> Config:
    if config.link not in LINKS:
        config.link = "auto"
    config.phone_port = int(config.phone_port) if int(config.phone_port) > 0 else 47821
    config.discovery_port = int(config.discovery_port) if int(config.discovery_port) > 0 else 47820
    config.tick_hz = max(10, min(120, int(config.tick_hz)))
    try:
        sign = float(config.long_accel_sign)
    except (TypeError, ValueError):
        sign = 1.0
    config.long_accel_sign = -1.0 if sign < 0 else 1.0
    for name in EFFECT_ORDER:
        effect = getattr(config, name)
        effect.intensity = _clamp_intensity(effect.intensity)
        effect.enabled = bool(effect.enabled)
    return config


def from_dict(data: dict) -> Config:
    if not isinstance(data, dict):
        data = {}
    config = Config(
        phone_ip=str(data.get("phone_ip", "") or ""),
        phone_port=data.get("phone_port", 47821),
        discovery_port=data.get("discovery_port", 47820),
        link=str(data.get("link", "auto") or "auto"),
        adb_path=str(data.get("adb_path", "") or ""),
        adb_serial=str(data.get("adb_serial", "") or ""),
        bt_address=str(data.get("bt_address", "") or ""),
        tick_hz=data.get("tick_hz", 60),
        long_accel_sign=data.get("long_accel_sign", 1.0),
        abs=_apply(AbsSettings, data.get("abs")),
        kerb=_apply(KerbSettings, data.get("kerb")),
        gear_shift=_apply(GearSettings, data.get("gear_shift")),
        rev_limiter=_apply(RevSettings, data.get("rev_limiter")),
        shift_light=_apply(ShiftSettings, data.get("shift_light")),
        wheel_lock=_apply(LockSettings, data.get("wheel_lock")),
        wheelspin=_apply(SpinSettings, data.get("wheelspin")),
        impact=_apply(ImpactSettings, data.get("impact")),
    )
    return sanitize(config)


def load(path: Path) -> Config:
    if not path.exists():
        return Config()
    return from_dict(json.loads(path.read_text(encoding="utf-8")))


def save(path: Path, config: Config) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")


def app_data_dir() -> Path:
    """Prefer %APPDATA%\\AndroidBrakeShaker; fall back to ~/.config on non-Windows."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_DIR_NAME
    return Path.home() / ".config" / APP_DIR_NAME


def legacy_app_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / LEGACY_APP_DIR_NAME
    return Path.home() / ".config" / LEGACY_APP_DIR_NAME


def _legacy_config_candidates() -> list[Path]:
    """Older config locations, highest priority first."""
    candidates: list[Path] = []
    legacy_dir = legacy_app_data_dir() / "config.json"
    candidates.append(legacy_dir)
    # Bundled / working-directory configs from the old layout.
    candidates.append(Path.cwd() / "config.json")
    candidates.append(Path(__file__).resolve().parent.parent / "config.json")
    return candidates


def migrate_config_if_needed(dest: Path | None = None) -> Path:
    """Copy settings once from legacy AppData or an old config.json.

    Returns the destination config path (created if a migration ran).
    """
    target = dest or (app_data_dir() / "config.json")
    if target.exists():
        return target
    for source in _legacy_config_candidates():
        if not source.exists():
            continue
        if source.resolve() == target.resolve():
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            log.info("Migrated settings from %s to %s", source, target)
            return target
        except OSError as exc:
            log.warning("Could not migrate config from %s: %s", source, exc)
    return target


def default_config_path() -> Path:
    """Resolve config path, migrating from legacy locations when needed."""
    # Explicit local override still wins when the user dropped a config next to cwd.
    local = Path.cwd() / "config.json"
    app_config = app_data_dir() / "config.json"
    if local.exists() and not app_config.exists():
        # Prefer migrating into AppData once rather than forever reading cwd.
        migrate_config_if_needed(app_config)
        if app_config.exists():
            return app_config
        return local
    migrate_config_if_needed(app_config)
    return app_config
