"""16-byte haptic cue packets shared with the Android app.

See protocol/PROTOCOL.md. The CRC and layout are defined here and mirrored
in the Kotlin app; neither side depends on the other at runtime.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

MAGIC = b"IHAP"
DISC_MAGIC = b"IHPD"
VERSION = 1
PACKET_SIZE = 16
DISCOVERY_PORT = 47820
CUE_PORT = 47821


class Effect:
    STOP_ALL = 0
    ABS = 1
    KERB = 2
    GEAR_SHIFT = 3
    REV_LIMITER = 4
    SHIFT_LIGHT = 5
    WHEEL_LOCK = 6
    WHEELSPIN = 7
    IMPACT = 8

    NAMES = {
        STOP_ALL: "stop",
        ABS: "abs",
        KERB: "kerb",
        GEAR_SHIFT: "gear_shift",
        REV_LIMITER: "rev_limiter",
        SHIFT_LIGHT: "shift_light",
        WHEEL_LOCK: "wheel_lock",
        WHEELSPIN: "wheelspin",
        IMPACT: "impact",
    }

    ALL = (
        ABS,
        KERB,
        GEAR_SHIFT,
        REV_LIMITER,
        SHIFT_LIGHT,
        WHEEL_LOCK,
        WHEELSPIN,
        IMPACT,
    )


class Flags:
    CONTINUOUS = 0x01
    STOP = 0x02
    ONESHOT = 0x04
    TEST = 0x08


class Pattern:
    DEFAULT = 0
    CLICK = 1
    BUZZ = 2
    RUMBLE = 3
    THUD = 4
    TICK = 5
    PULSE = 6


DEFAULT_PATTERN = {
    Effect.ABS: Pattern.RUMBLE,
    Effect.KERB: Pattern.PULSE,
    Effect.GEAR_SHIFT: Pattern.CLICK,
    Effect.REV_LIMITER: Pattern.BUZZ,
    Effect.SHIFT_LIGHT: Pattern.TICK,
    Effect.WHEEL_LOCK: Pattern.RUMBLE,
    Effect.WHEELSPIN: Pattern.BUZZ,
    Effect.IMPACT: Pattern.THUD,
}


class DiscType:
    ANNOUNCE = 1
    SEEK = 2


class Caps:
    AMPLITUDE = 0x01
    PRIMITIVES = 0x02
    KEEP_AWAKE = 0x04


@dataclass(frozen=True)
class Cue:
    effect: int
    intensity: int
    flags: int
    duration_ms: int = 0
    pattern: int = 0
    sequence: int = 0

    def name(self) -> str:
        return Effect.NAMES.get(self.effect, f"effect_{self.effect}")


@dataclass(frozen=True)
class Announce:
    port: int
    caps: int
    name: str


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode(cue: Cue) -> bytes:
    body = struct.pack(
        "<4sBBBBHHH",
        MAGIC,
        VERSION,
        cue.effect & 0xFF,
        cue.intensity & 0xFF,
        cue.flags & 0xFF,
        cue.duration_ms & 0xFFFF,
        cue.pattern & 0xFFFF,
        cue.sequence & 0xFFFF,
    )
    return body + struct.pack("<H", crc16(body))


def decode(data: bytes) -> Cue | None:
    if len(data) < PACKET_SIZE:
        return None
    body = data[:14]
    magic, version, effect, intensity, flags, duration, pattern, seq = struct.unpack(
        "<4sBBBBHHH", body
    )
    if magic != MAGIC or version != VERSION:
        return None
    (crc,) = struct.unpack("<H", data[14:16])
    if crc != crc16(body):
        return None
    return Cue(effect, intensity, flags, duration, pattern, seq)


def feed_tcp(buffer: bytes, data: bytes) -> tuple[bytes, list[Cue]]:
    """Pull aligned 16-byte cues out of a TCP byte stream.

    A failed CRC drops a single byte so a lost boundary can resync.
    """
    buffer = buffer + data
    cues: list[Cue] = []
    while len(buffer) >= PACKET_SIZE:
        cue = decode(buffer[:PACKET_SIZE])
        if cue is None:
            buffer = buffer[1:]
            continue
        cues.append(cue)
        buffer = buffer[PACKET_SIZE:]
    return buffer, cues


def encode_discovery(msg_type: int, port: int, caps: int, name: str) -> bytes:
    raw = name.encode("utf-8")[:32]
    body = struct.pack(
        "<4sBBHHB",
        DISC_MAGIC,
        VERSION,
        msg_type & 0xFF,
        port & 0xFFFF,
        caps & 0xFFFF,
        len(raw),
    ) + raw
    return body + struct.pack("<H", crc16(body))


def decode_discovery(data: bytes) -> tuple[int, Announce] | None:
    if len(data) < 13:
        return None
    magic, version, msg_type, port, caps, name_len = struct.unpack_from("<4sBBHHB", data)
    if magic != DISC_MAGIC or version != VERSION:
        return None
    if name_len > 32 or len(data) < 11 + name_len + 2:
        return None
    name_bytes = data[11 : 11 + name_len]
    crc_at = 11 + name_len
    (crc,) = struct.unpack_from("<H", data, crc_at)
    if crc != crc16(data[:crc_at]):
        return None
    name = name_bytes.decode("utf-8", errors="replace")
    return msg_type, Announce(port, caps, name)
