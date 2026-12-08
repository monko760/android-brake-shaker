"""Background loop: read telemetry, detect cues, send them on the active link."""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, replace

from .config import Config
from .detector import Detector, Output
from .protocol import DISCOVERY_PORT, Effect, Flags
from .sender import CueSender
from .telemetry import TelemetrySession
from .transport import (
    Adb,
    AdbStatus,
    Discovery,
    LinkError,
    choose_mode,
    find_adb,
    open_link,
    pick_phone,
    select_serial,
)

log = logging.getLogger(__name__)


@dataclass
class Status:
    iracing: str = "stopped"
    link: str = "stopped"
    phone: str = "not found"
    last_cue: str = ""
    adb: str = ""


class StatusBoard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.status = Status()
        self.lines: list[str] = []

    def update(self, **kwargs: str) -> None:
        with self._lock:
            self.status = replace(self.status, **kwargs)

    def snapshot(self) -> Status:
        with self._lock:
            return replace(self.status)

    def log(self, text: str) -> None:
        log.info("%s", text)
        with self._lock:
            self.lines.append(text)
            self.lines = self.lines[-12:]

    def log_lines(self) -> list[str]:
        with self._lock:
            return list(self.lines)


class Bridge:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.board = StatusBoard()
        self.detector = Detector(config)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._extras: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self.discovery: Discovery | None = None
        self._adb_status = AdbStatus()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.detector.reset()
        self._ensure_discovery()
        self._thread = threading.Thread(target=self._loop, name="abs-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None
        if self.discovery is not None:
            self.discovery.stop()
        self.board.update(iracing="stopped", link="stopped")

    def adb_serials(self) -> list[str]:
        return list(self._adb_status.authorized)

    def refresh_usb(self) -> str:
        text = self._probe_adb()
        self.board.update(adb=text)
        self.board.log(text)
        return text

    def send_test(self, effect: int, intensity: int | None = None) -> None:
        if intensity is None:
            intensity = _intensity_for(self.config, effect)
        duration = 400 if effect in (Effect.ABS, Effect.KERB, Effect.REV_LIMITER, Effect.WHEEL_LOCK, Effect.WHEELSPIN) else 40
        self._extras.put((effect, intensity, Flags.ONESHOT | Flags.TEST, duration))

    def _ensure_discovery(self) -> None:
        if self.discovery is not None and self.discovery.is_alive():
            return
        self.discovery = Discovery(self.config.discovery_port or DISCOVERY_PORT)
        self.discovery.start()

    def _probe_adb(self) -> str:
        path = find_adb(self.config.adb_path)
        if path is None:
            self._adb_status = AdbStatus()
            return (
                "adb was not found. Unzip platform-tools and set the adb path, "
                "or use USB tethering instead."
            )
        try:
            self._adb_status = Adb(path, self.config.adb_serial or None).devices()
        except (LinkError, OSError, subprocess_timeout()) as exc:
            self._adb_status = AdbStatus()
            return f"adb failed: {exc}"
        return self._adb_status.message()

    def _loop(self) -> None:
        telemetry = TelemetrySession()
        sender: CueSender | None = None
        link = None
        mode = ""
        target = ""
        try:
            while not self._stop.is_set():
                mode, target, link, sender = self._ensure_link(mode, target, link, sender)
                sample = telemetry.poll(self.config.long_accel_sign)
                if sample is None:
                    self.board.update(iracing=telemetry.status)
                    self.detector.reset()
                    output = Output()
                else:
                    self.board.update(iracing=telemetry.status)
                    output = self.detector.update(sample)
                if sender is not None:
                    try:
                        sent = sender.send_output(output)
                        self._drain_tests(sender)
                        if sent:
                            self.board.update(last_cue=_describe(sent[-1]))
                    except (OSError, LinkError) as exc:
                        self.board.update(link=f"send failed: {exc}")
                        self.board.log(f"Send failed: {exc}")
                        sender.close()
                        sender = None
                        if link is not None:
                            link.close()
                        link = None
                        target = ""
                else:
                    self._drain_tests(None)
                if sender is None:
                    self._stop.wait(0.5)
                elif sample is None:
                    self._stop.wait(0.3)
        finally:
            if sender is not None:
                sender.close()
            elif link is not None:
                link.close()
            telemetry.close()

    def _ensure_link(self, mode: str, target: str, link, sender: CueSender | None):
        # Once a link is up, do not call adb on the telemetry thread. A stalled
        # adb devices command would delay every cue. If the cable drops, the
        # send fails, the sender is cleared, and the next pass probes again.
        desired, host, port, detail = self._resolve_target(probe=sender is None)
        key = f"{desired}|{host}|{port}"
        if sender is not None and key == target:
            self.board.update(link=detail)
            return mode, target, link, sender
        if sender is not None:
            sender.close()
            sender = None
            link = None
        if not host and desired != "usb":
            self.board.update(link=detail, phone="not found")
            return desired, "", None, None
        try:
            if desired == "usb":
                self._forward_adb(port)
                host = "127.0.0.1"
            link = open_link(desired, host, port)
            link.connect()
            sender = CueSender(link)
            target = f"{desired}|{host}|{port}"
            phone = f"{host}:{port}"
            self.board.update(link=detail, phone=phone)
            self.board.log(f"Link up: {detail}")
            return desired, target, link, sender
        except (LinkError, OSError, TimeoutError) as exc:
            self.board.update(link=str(exc), phone="not connected")
            return desired, "", None, None

    def _resolve_target(self, probe: bool) -> tuple[str, str, int, str]:
        preference = self.config.link
        adb_status = self._adb_status
        if probe and preference in ("auto", "usb"):
            now = time.monotonic()
            last = getattr(self, "_last_adb_probe", 0.0)
            if now - last > 1.5:
                self._last_adb_probe = now
                self.board.update(adb=self._probe_adb())
                adb_status = self._adb_status
        mode = choose_mode(preference, adb_status if preference in ("auto", "usb") else None)
        phones = self.discovery.snapshot() if self.discovery is not None else []
        if phones:
            names = ", ".join(f"{phone.name} {phone.ip}" for phone in phones)
            self.board.update(phone=names)
        if mode == "bluetooth":
            address = self.config.bt_address.strip()
            if not address:
                return mode, "", 0, "Bluetooth: pick the paired phone"
            return mode, address, 0, f"Bluetooth {address}"
        if mode == "usb":
            detail = "USB cable (ADB TCP 127.0.0.1)"
            return mode, "127.0.0.1", self.config.phone_port, detail
        prefer_tether = mode == "usb_tether"
        picked = pick_phone(phones, self.config.phone_ip, self.config.phone_port, prefer_tether)
        if picked is None:
            if mode == "usb_tether":
                detail = "USB tether: turn tethering on, or type the USB IP shown in the phone app"
            else:
                detail = "Wi-Fi: waiting for the phone, or type its IP"
            return mode, "", self.config.phone_port, detail
        host, port = picked
        kind = "USB tether" if is_tether(host) or mode == "usb_tether" else "Wi-Fi"
        return mode, host, port, f"{kind} UDP {host}:{port}"

    def _forward_adb(self, port: int) -> None:
        path = find_adb(self.config.adb_path)
        if path is None:
            raise LinkError(
                "adb was not found. Install platform-tools, set the adb path, or switch the link to USB tether."
            )
        adb = Adb(path, self.config.adb_serial or None)
        status = adb.devices()
        self._adb_status = status
        serial = select_serial(status, self.config.adb_serial.strip())
        others = [item for item in status.authorized if item != serial]
        adb.forward(port, serial, others)
        self.board.update(adb=f"Forwarded USB {serial} tcp:{port}")

    def _drain_tests(self, sender: CueSender | None) -> None:
        while True:
            try:
                effect, intensity, flags, duration = self._extras.get_nowait()
            except queue.Empty:
                return
            if sender is None:
                self._extras.put((effect, intensity, flags, duration))
                if not getattr(self, "_logged_wait", False):
                    self.board.log("Test cue is waiting for a phone link")
                    self._logged_wait = True
                return
            self._logged_wait = False
            from .protocol import Cue, DEFAULT_PATTERN

            cue = Cue(effect, intensity, flags, duration, DEFAULT_PATTERN.get(effect, 0))
            sender.send_cue(cue)
            self.board.update(last_cue=f"test {cue.name()} {intensity}")
            self.board.log(f"Test {cue.name()} -> {sender.transport.describe()}")


def _intensity_for(config: Config, effect: int) -> int:
    mapping = {
        Effect.ABS: config.abs.intensity,
        Effect.KERB: config.kerb.intensity,
        Effect.GEAR_SHIFT: config.gear_shift.intensity,
        Effect.REV_LIMITER: config.rev_limiter.intensity,
        Effect.SHIFT_LIGHT: config.shift_light.intensity,
        Effect.WHEEL_LOCK: config.wheel_lock.intensity,
        Effect.WHEELSPIN: config.wheelspin.intensity,
        Effect.IMPACT: config.impact.intensity,
    }
    return int(mapping.get(effect, 180))


def _describe(packet: bytes) -> str:
    from .protocol import decode

    cue = decode(packet)
    if cue is None:
        return ""
    return f"{cue.name()} {cue.intensity}"


def is_tether(host: str) -> bool:
    return host.startswith(("192.168.42.", "192.168.43."))


def subprocess_timeout():
    import subprocess

    return subprocess.TimeoutExpired


def demo_script() -> list[tuple[float, int, int, int, int]]:
    """Scripted cues used by test mode. (delay_after, effect, intensity, flags, duration)."""
    oneshot = Flags.ONESHOT | Flags.TEST
    return [
        (0.45, Effect.SHIFT_LIGHT, 120, oneshot, 40),
        (0.35, Effect.SHIFT_LIGHT, 200, oneshot, 40),
        (0.45, Effect.GEAR_SHIFT, 170, oneshot, 30),
        (0.55, Effect.KERB, 230, oneshot, 80),
        (0.7, Effect.ABS, 190, oneshot, 450),
        (0.7, Effect.WHEEL_LOCK, 210, oneshot, 450),
        (0.7, Effect.WHEELSPIN, 170, oneshot, 450),
        (0.55, Effect.IMPACT, 255, oneshot, 60),
        (0.7, Effect.REV_LIMITER, 220, oneshot, 450),
    ]


def play_demo(sender: CueSender, script=None, sleep=time.sleep) -> int:
    from .protocol import DEFAULT_PATTERN, Cue

    steps = script if script is not None else demo_script()
    count = 0
    for delay, effect, intensity, flags, duration in steps:
        sender.send_cue(Cue(effect, intensity, flags, duration, DEFAULT_PATTERN.get(effect, 0)))
        count += 1
        sleep(delay)
    return count


def self_test() -> int:
    """Encode, send, and decode every cue on UDP and on TCP loopback.

    Returns 0 when both paths match. This is the test that does not need
    iRacing or a phone.
    """
    from .protocol import PACKET_SIZE, Cue, Effect, Flags, Pattern, decode, feed_tcp

    cues = [
        Cue(Effect.ABS, 180, Flags.CONTINUOUS, 0, Pattern.RUMBLE, 0),
        Cue(Effect.KERB, 220, Flags.ONESHOT, 70, Pattern.PULSE, 0),
        Cue(Effect.GEAR_SHIFT, 160, Flags.ONESHOT | Flags.TEST, 25, Pattern.CLICK, 0),
        Cue(Effect.REV_LIMITER, 210, Flags.CONTINUOUS, 0, Pattern.BUZZ, 0),
        Cue(Effect.SHIFT_LIGHT, 140, Flags.ONESHOT, 30, Pattern.TICK, 0),
        Cue(Effect.WHEEL_LOCK, 200, Flags.CONTINUOUS, 0, Pattern.RUMBLE, 0),
        Cue(Effect.WHEELSPIN, 170, Flags.CONTINUOUS, 0, Pattern.BUZZ, 0),
        Cue(Effect.IMPACT, 255, Flags.ONESHOT, 50, Pattern.THUD, 0),
        Cue(Effect.ABS, 0, Flags.STOP, 0, Pattern.DEFAULT, 0),
    ]

    udp = socket_udp_loopback(cues)
    tcp = socket_tcp_loopback(cues)
    problems = []
    for label, got in (("udp", udp), ("tcp", tcp)):
        if len(got) != len(cues):
            problems.append(f"{label} got {len(got)} cues, expected {len(cues)}")
            continue
        for index, (actual, expected) in enumerate(zip(got, cues), start=1):
            if actual.effect != expected.effect or actual.intensity != expected.intensity or actual.flags != expected.flags:
                problems.append(f"{label} cue {index} mismatch {actual} != {expected}")
            if actual.sequence != index:
                problems.append(f"{label} sequence {actual.sequence} != {index}")
    # A split TCP stream still reassembles. The loopback server already reads
    # one byte at a time; also check the helper directly.
    blob = b"".join(_encode_seq(cue, index) for index, cue in enumerate(cues, start=1))
    buf = b""
    decoded = []
    for byte in blob:
        buf, found = feed_tcp(buf, bytes([byte]))
        decoded.extend(found)
    if len(decoded) != len(cues):
        problems.append("tcp reframing lost cues")
    garbage = b"this is not a cue!!"
    if decode(garbage) is not None:
        problems.append("garbage decoded as a cue")
    if problems:
        print("SELF-TEST FAILED")
        for problem in problems:
            print(" -", problem)
        return 1
    print(f"SELF-TEST OK  {len(cues)} cues on UDP and TCP, {PACKET_SIZE}-byte packets")
    print("USB cable uses the TCP path (adb forward). Wi-Fi and USB tether use UDP.")
    return 0


def _encode_seq(cue, sequence: int):
    from .protocol import Cue, encode

    return encode(
        Cue(cue.effect, cue.intensity, cue.flags, cue.duration_ms, cue.pattern, sequence)
    )


def socket_udp_loopback(cues) -> list:
    import socket

    from .protocol import decode

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.settimeout(1.0)
    got = []
    try:
        for index, cue in enumerate(cues, start=1):
            sock.sendto(_encode_seq(cue, index), ("127.0.0.1", port))
            data, _addr = sock.recvfrom(64)
            decoded = decode(data)
            if decoded is not None:
                got.append(decoded)
        sock.sendto(b"nope-not-a-packet", ("127.0.0.1", port))
        junk, _addr = sock.recvfrom(64)
        if decode(junk) is not None:
            raise AssertionError("junk packet decoded")
    finally:
        sock.close()
    return got


def socket_tcp_loopback(cues) -> list:
    import socket
    import threading

    from .protocol import feed_tcp

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    found: list = []
    error: list[BaseException] = []

    def serve() -> None:
        try:
            conn, _addr = server.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(2.0)
            buf = b""
            while len(found) < len(cues):
                chunk = conn.recv(1)
                if not chunk:
                    break
                buf, cues_found = feed_tcp(buf, chunk)
                found.extend(cues_found)
            conn.close()
        except BaseException as exc:  # noqa: BLE001 - report it to the caller
            error.append(exc)
        finally:
            server.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = socket.create_connection(("127.0.0.1", port), timeout=2.0)
    client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for index, cue in enumerate(cues, start=1):
        client.sendall(_encode_seq(cue, index))
    thread.join(timeout=3.0)
    client.close()
    if error:
        raise error[0]
    return found
