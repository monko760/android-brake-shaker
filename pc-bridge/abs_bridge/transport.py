"""Wi-Fi UDP, USB-tether UDP, USB-cable TCP via adb forward, and Bluetooth RFCOMM."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field

from .protocol import DISCOVERY_PORT, DiscType, decode_discovery, encode_discovery

log = logging.getLogger(__name__)

TETHER_PREFIXES = ("192.168.42.", "192.168.43.")


class LinkError(RuntimeError):
    pass


class MemoryTransport:
    """Records packets. Used by unit tests."""

    def __init__(self) -> None:
        self.packets: list[bytes] = []

    def send(self, packet: bytes) -> None:
        self.packets.append(packet)

    def close(self) -> None:
        return None

    def describe(self) -> str:
        return "memory"


class UdpLink:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, 0x10)
        except OSError:
            pass

    def connect(self) -> None:
        return None

    def send(self, packet: bytes) -> None:
        self.sock.sendto(packet, (self.host, self.port))

    def close(self) -> None:
        self.sock.close()

    def describe(self) -> str:
        return f"UDP {self.host}:{self.port}"


class TcpLink:
    """Length-free stream of 16-byte packets. TCP_NODELAY keeps cues small and prompt."""

    def __init__(self, host: str, port: int, timeout: float = 2.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock: socket.socket | None = None

    def send(self, packet: bytes) -> None:
        if self.sock is None:
            self.connect()
        try:
            assert self.sock is not None
            self.sock.sendall(packet)
        except OSError:
            self.close()
            self.connect()
            assert self.sock is not None
            self.sock.sendall(packet)

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(self.timeout)
        self.sock = sock

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def describe(self) -> str:
        return f"TCP {self.host}:{self.port}"


@dataclass
class AdbStatus:
    authorized: list[str] = field(default_factory=list)
    unauthorized: list[str] = field(default_factory=list)
    other: list[tuple[str, str]] = field(default_factory=list)

    def message(self) -> str:
        if len(self.authorized) > 1:
            return (
                "More than one phone is on USB. Pick the ABS phone serial: "
                + ", ".join(self.authorized)
            )
        if self.authorized:
            return "USB phone ready: " + self.authorized[0]
        if self.unauthorized:
            return (
                "Phone is plugged in but USB debugging is not allowed yet. "
                "Unlock the phone and tap Allow."
            )
        if self.other:
            details = ", ".join(f"{serial} ({state})" for serial, state in self.other)
            return f"USB phone is not ready ({details}). Unplug it, plug it back in, and try again."
        return "No phone on USB. Plug in a data cable and turn on USB debugging."


def parse_adb_devices(text: str) -> AdbStatus:
    status = AdbStatus()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("list of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state == "device":
            status.authorized.append(serial)
        elif state == "unauthorized":
            status.unauthorized.append(serial)
        else:
            status.other.append((serial, state))
    return status


def find_adb(explicit: str = "") -> str | None:
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    found = shutil.which("adb")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(local, "Android", "Sdk", "platform-tools", "adb.exe") if local else "",
        os.path.join(home, "AppData", "Local", "Android", "Sdk", "platform-tools", "adb.exe"),
        r"C:\platform-tools\adb.exe",
        r"C:\Android\platform-tools\adb.exe",
        os.path.join(home, "platform-tools", "adb.exe"),
        os.path.join(home, "Android", "Sdk", "platform-tools", "adb"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def adb_command(adb: str, serial: str | None, *args: str) -> list[str]:
    command = [adb]
    if serial:
        command.extend(["-s", serial])
    command.extend(args)
    return command


def select_serial(status: AdbStatus, configured: str) -> str:
    if configured:
        if configured not in status.authorized:
            raise LinkError(
                f"USB serial {configured} is not an authorized device. "
                + status.message()
            )
        return configured
    if len(status.authorized) == 1:
        return status.authorized[0]
    if not status.authorized:
        raise LinkError(status.message())
    raise LinkError(
        "More than one phone is on USB, so adb will not guess. "
        "Set the serial to the phone running Android Brake Shaker: "
        + ", ".join(status.authorized)
    )


class Adb:
    def __init__(self, path: str, serial: str | None = None, run=None) -> None:
        self.path = path
        self.serial = serial or None
        self._run = run or subprocess.run

    def devices(self) -> AdbStatus:
        result = self._run(
            [self.path, "devices"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
        if result.returncode not in (0, None):
            raise LinkError(output.strip() or f"adb exited {result.returncode}")
        return parse_adb_devices(output)

    def forward(self, port: int, serial: str, others: list[str] | None = None) -> None:
        # Drop this host port from every other phone first. Otherwise adb keeps
        # the forward on the tethered phone and the ABS phone never sees cues.
        for other in others or []:
            if other == serial:
                continue
            remove = adb_command(self.path, other, "forward", "--remove", f"tcp:{port}")
            self._run(remove, capture_output=True, text=True, timeout=8, check=False)
        command = adb_command(self.path, serial, "forward", f"tcp:{port}", f"tcp:{port}")
        result = self._run(command, capture_output=True, text=True, timeout=8, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise LinkError(detail or "adb forward failed")


def choose_mode(preference: str, adb_status: AdbStatus | None) -> str:
    """Pick the link that will actually be used.

    auto prefers an authorized USB phone so a cable wins over Wi-Fi without
    the user having to change a setting. An explicit choice is left alone.
    """
    if preference in ("wifi", "usb", "usb_tether", "bluetooth"):
        return preference
    if adb_status and adb_status.authorized:
        return "usb"
    return "wifi"


def ipv4_broadcasts() -> list[str]:
    found = {"255.255.255.255"}
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        infos = []
    for info in infos:
        ip = info[4][0]
        if ip.startswith("127."):
            continue
        parts = ip.split(".")
        if len(parts) == 4:
            parts[-1] = "255"
            found.add(".".join(parts))
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("192.168.1.1", 9))
        ip = probe.getsockname()[0]
        probe.close()
        parts = ip.split(".")
        if len(parts) == 4 and not ip.startswith("127."):
            parts[-1] = "255"
            found.add(".".join(parts))
    except OSError:
        pass
    return sorted(found)


@dataclass
class PhoneSight:
    ip: str
    port: int
    name: str
    caps: int
    seen: float


class Discovery(threading.Thread):
    """Listen for phone announces and send seek broadcasts."""

    def __init__(self, port: int = DISCOVERY_PORT) -> None:
        super().__init__(name="abs-discovery", daemon=True)
        self.port = port
        self.error = ""
        self._phones: dict[str, PhoneSight] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def snapshot(self, max_age: float = 5.0) -> list[PhoneSight]:
        now = time.monotonic()
        with self._lock:
            return [phone for phone in self._phones.values() if now - phone.seen <= max_age]

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.port))
        except OSError as exc:
            self.error = f"Discovery port {self.port} is busy ({exc}). Type the phone IP instead."
            sock.close()
            return
        sock.settimeout(0.4)
        last_seek = 0.0
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                if now - last_seek > 2.0:
                    self._seek(sock)
                    last_seek = now
                try:
                    data, addr = sock.recvfrom(256)
                except socket.timeout:
                    continue
                except OSError:
                    break
                decoded = decode_discovery(data)
                if decoded is None:
                    continue
                msg_type, announce = decoded
                if msg_type != DiscType.ANNOUNCE:
                    continue
                ip = addr[0]
                if ip.startswith("127."):
                    continue
                sight = PhoneSight(
                    ip=ip,
                    port=announce.port or 47821,
                    name=announce.name or "phone",
                    caps=announce.caps,
                    seen=time.monotonic(),
                )
                with self._lock:
                    self._phones[ip] = sight
                log.debug("phone announce %s %s", sight.name, sight.ip)
        finally:
            sock.close()

    def _seek(self, sock: socket.socket) -> None:
        packet = encode_discovery(DiscType.SEEK, 0, 0, "")
        for dest in ipv4_broadcasts():
            try:
                sock.sendto(packet, (dest, self.port))
            except OSError:
                continue


def is_tether_ip(ip: str) -> bool:
    return ip.startswith(TETHER_PREFIXES)


def pick_phone(
    phones: list[PhoneSight],
    manual_ip: str,
    manual_port: int,
    prefer_tether: bool,
) -> tuple[str, int] | None:
    manual = manual_ip.strip()
    if manual:
        return manual, manual_port
    fresh = list(phones)
    if not fresh:
        return None
    if prefer_tether:
        tethered = [phone for phone in fresh if is_tether_ip(phone.ip)]
        if tethered:
            fresh = tethered
    fresh.sort(key=lambda phone: phone.seen, reverse=True)
    best = fresh[0]
    return best.ip, best.port or manual_port


def open_link(mode: str, host: str, port: int):
    if mode == "bluetooth":
        from .bluetooth import BluetoothLink

        if not host.strip():
            raise LinkError("Pick the paired phone for Bluetooth.")
        return BluetoothLink(host)
    if mode == "usb":
        return TcpLink("127.0.0.1", port)
    if not host:
        raise LinkError("No phone IP yet.")
    return UdpLink(host, port)
