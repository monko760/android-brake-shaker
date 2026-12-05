"""Coalesce detector output into cue packets.

Continuous effects are repeated on a heartbeat so a dropped packet cannot
leave the phone buzzing. One-shots go out immediately.
"""

from __future__ import annotations

import time

from .detector import Output
from .protocol import DEFAULT_PATTERN, Cue, Flags, Pattern, encode


class CueSender:
    def __init__(self, transport, heartbeat_s: float = 0.10, clock=None) -> None:
        self.transport = transport
        self.heartbeat_s = heartbeat_s
        self.clock = clock or time.monotonic
        self._seq = 0
        self._cont: dict[int, tuple[int, float]] = {}

    def close(self) -> None:
        for effect in list(self._cont):
            try:
                self._emit(effect, 0, Flags.STOP, 0, Pattern.DEFAULT, test=False)
            except Exception:
                break
        self._cont.clear()
        self.transport.close()

    def send_output(self, output: Output, test: bool = False) -> list[bytes]:
        now = self.clock()
        sent: list[bytes] = []
        for effect in list(self._cont):
            if effect not in output.continuous:
                sent.append(self._emit(effect, 0, Flags.STOP, 0, Pattern.DEFAULT, test))
                del self._cont[effect]
        for effect, intensity in output.continuous.items():
            previous = self._cont.get(effect)
            intensity = max(0, min(255, int(intensity)))
            due = previous is None or abs(previous[0] - intensity) >= 8 or now - previous[1] >= self.heartbeat_s
            if due:
                sent.append(
                    self._emit(effect, intensity, Flags.CONTINUOUS, 0, DEFAULT_PATTERN.get(effect, 0), test)
                )
                self._cont[effect] = (intensity, now)
        for cue in output.oneshots:
            flags = cue.flags | (Flags.TEST if test else 0)
            sent.append(self._emit(cue.effect, cue.intensity, flags, cue.duration_ms, cue.pattern, test=False))
        return sent

    def send_cue(self, cue: Cue) -> bytes:
        return self._emit(cue.effect, cue.intensity, cue.flags, cue.duration_ms, cue.pattern, test=False)

    def _emit(self, effect: int, intensity: int, flags: int, duration_ms: int, pattern: int, test: bool) -> bytes:
        if test:
            flags |= Flags.TEST
        self._seq = (self._seq + 1) & 0xFFFF
        packet = encode(
            Cue(
                effect=effect,
                intensity=intensity & 0xFF,
                flags=flags,
                duration_ms=duration_ms & 0xFFFF,
                pattern=pattern,
                sequence=self._seq,
            )
        )
        self.transport.send(packet)
        return packet
