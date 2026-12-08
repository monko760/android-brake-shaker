"""Classic Bluetooth RFCOMM link to the phone.

The cue protocol is a stream of 16-byte packets, the same shape TCP already
uses for USB-cable mode. RFCOMM is that stream over Bluetooth. Windows
CPython speaks it with the standard-library socket (AF_BLUETOOTH), so the
PyInstaller / embedded-Python installer does not need another package.

The phone listens on the Serial Port Profile UUID, preferably RFCOMM channel
1. This module lists already-paired radios (no inquiry scan) and resolves the
SPP channel with Winsock service lookup, then falls back to channel 1.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass

from .transport import LinkError

log = logging.getLogger(__name__)

# Standard Serial Port Profile UUID. The phone registers this service.
SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"
RFCOMM_CHANNEL = 1

_ADDRESS = re.compile(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}")


@dataclass(frozen=True)
class PairedPhone:
    name: str
    address: str


def normalize_address(text: str) -> str:
    raw = (text or "").strip()
    found = _ADDRESS.search(raw)
    if found:
        hexes = re.split(r"[:-]", found.group(0))
        return ":".join(part.upper() for part in hexes)
    compact = re.sub(r"[^0-9A-Fa-f]", "", raw)
    if len(compact) == 12:
        return ":".join(compact[i : i + 2].upper() for i in range(0, 12, 2))
    raise LinkError("Bluetooth address should look like AA:BB:CC:DD:EE:FF.")


def extract_address(text: str) -> str:
    """Pull an address out of a combobox label such as 'Galaxy S10+  AA:BB:...'."""
    raw = (text or "").strip()
    if not raw:
        return ""
    return normalize_address(raw)


def address_from_windows_bytes(raw: bytes) -> str:
    """Windows stores the radio address little-endian in the first six bytes."""
    if len(raw) < 6:
        raise LinkError("Bluetooth address from Windows was too short.")
    return ":".join(f"{byte:02X}" for byte in raw[:6][::-1])


def channel_from_sockaddr(raw: bytes) -> int:
    """RFCOMM channel from a packed SOCKADDR_BTH (port at byte 26)."""
    if len(raw) < 30:
        raise LinkError("Bluetooth service address was too short.")
    channel = int.from_bytes(raw[26:30], "little")
    if channel < 1 or channel > 30:
        raise LinkError(f"Bluetooth service channel {channel} is not an RFCOMM port.")
    return channel


class BluetoothLink:
    """Stream of cue packets. Re-opens the socket once if a send fails."""

    def __init__(self, address: str, opener=None) -> None:
        self.address = normalize_address(address)
        self._opener = opener or open_rfcomm
        self.sock = None

    def connect(self) -> None:
        self.close()
        try:
            self.sock = self._opener(self.address)
        except LinkError as exc:
            raise OSError(str(exc)) from exc
        if self.sock is not None and hasattr(self.sock, "settimeout"):
            try:
                self.sock.settimeout(2.0)
            except OSError:
                pass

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

    def close(self) -> None:
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def describe(self) -> str:
        return f"Bluetooth {self.address}"


def list_paired_devices() -> tuple[list[PairedPhone], str]:
    """Paired phones on this PC. The second value is an error string, or empty."""
    if sys.platform != "win32":
        return [], "Bluetooth device list is available on Windows."
    try:
        return _list_paired_windows(), ""
    except Exception as exc:  # ctypes can raise OSError or AttributeError
        log.warning("Bluetooth device list failed: %s", exc)
        return [], f"Could not list paired phones ({exc})."


def lookup_spp_channel(address: str) -> int | None:
    """Channel for the Serial Port Profile, or None when lookup is unavailable."""
    if sys.platform != "win32":
        return None
    try:
        return _lookup_spp_channel_windows(normalize_address(address))
    except Exception as exc:
        log.info("Bluetooth service lookup failed for %s: %s", address, exc)
        return None


def open_rfcomm(address: str):
    """Connect to the phone. Uses the SDP channel, then channel 1."""
    import socket

    address = normalize_address(address)
    family = getattr(socket, "AF_BLUETOOTH", None)
    proto = getattr(socket, "BTPROTO_RFCOMM", None)
    if family is None or proto is None:
        raise LinkError("This Python build has no Bluetooth sockets.")
    channel = lookup_spp_channel(address)
    channels = []
    if channel:
        channels.append(channel)
    if RFCOMM_CHANNEL not in channels:
        channels.append(RFCOMM_CHANNEL)
    last: Exception | None = None
    for candidate in channels:
        sock = socket.socket(family, socket.SOCK_STREAM, proto)
        sock.settimeout(8)
        try:
            sock.connect((address, candidate))
            log.info("Bluetooth connected %s channel %s", address, candidate)
            return sock
        except OSError as exc:
            last = exc
            try:
                sock.close()
            except OSError:
                pass
    raise LinkError(
        f"Could not connect to {address} ({last}). "
        "Pair the phone in Windows Bluetooth settings, turn Bluetooth on in the phone app, and try again."
    )


def _list_paired_windows() -> list[PairedPhone]:
    import ctypes
    from ctypes import wintypes

    dll = _bluetooth_dll()

    class SYSTEMTIME(ctypes.Structure):
        _fields_ = [(name, wintypes.WORD) for name in (
            "wYear", "wMonth", "wDayOfWeek", "wDay", "wHour", "wMinute", "wSecond", "wMilliseconds",
        )]

    class BLUETOOTH_ADDRESS(ctypes.Union):
        _fields_ = [("ullLong", ctypes.c_ulonglong), ("rgBytes", ctypes.c_ubyte * 6)]

    class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("Address", BLUETOOTH_ADDRESS),
            ("ulClassofDevice", wintypes.ULONG),
            ("fConnected", wintypes.BOOL),
            ("fRemembered", wintypes.BOOL),
            ("fAuthenticated", wintypes.BOOL),
            ("stLastSeen", SYSTEMTIME),
            ("stLastUsed", SYSTEMTIME),
            ("szName", ctypes.c_wchar * 248),
        ]

    class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("fReturnAuthenticated", wintypes.BOOL),
            ("fReturnRemembered", wintypes.BOOL),
            ("fReturnUnknown", wintypes.BOOL),
            ("fReturnConnected", wintypes.BOOL),
            ("fIssueInquiry", wintypes.BOOL),
            ("cTimeoutMultiplier", ctypes.c_ubyte),
            ("hRadio", wintypes.HANDLE),
        ]

    params = BLUETOOTH_DEVICE_SEARCH_PARAMS()
    params.dwSize = ctypes.sizeof(params)
    params.fReturnAuthenticated = True
    params.fReturnRemembered = True
    params.fReturnUnknown = False
    params.fReturnConnected = True
    params.fIssueInquiry = False
    params.cTimeoutMultiplier = 1
    params.hRadio = None

    info = BLUETOOTH_DEVICE_INFO()
    info.dwSize = ctypes.sizeof(info)

    find_first = dll.BluetoothFindFirstDevice
    find_first.argtypes = [
        ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS),
        ctypes.POINTER(BLUETOOTH_DEVICE_INFO),
    ]
    find_first.restype = ctypes.c_void_p
    find_next = dll.BluetoothFindNextDevice
    find_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(BLUETOOTH_DEVICE_INFO)]
    find_next.restype = wintypes.BOOL
    find_close = dll.BluetoothFindDeviceClose
    find_close.argtypes = [ctypes.c_void_p]
    find_close.restype = wintypes.BOOL

    handle = find_first(ctypes.byref(params), ctypes.byref(info))
    if not handle:
        return []
    found: list[PairedPhone] = []
    try:
        while True:
            if info.fRemembered or info.fAuthenticated or info.fConnected:
                name = (info.szName or "").strip() or "Phone"
                address = address_from_windows_bytes(bytes(info.Address.rgBytes))
                found.append(PairedPhone(name=name, address=address))
            info = BLUETOOTH_DEVICE_INFO()
            info.dwSize = ctypes.sizeof(info)
            if not find_next(handle, ctypes.byref(info)):
                break
    finally:
        find_close(handle)
    found.sort(key=lambda phone: phone.name.lower())
    return found


def _lookup_spp_channel_windows(address: str) -> int | None:
    import ctypes
    from ctypes import wintypes

    ws2 = ctypes.WinDLL("ws2_32")
    # A process that already uses sockets has Winsock started. Start it anyway.
    version = wintypes.WORD(0x0202)
    data = ctypes.create_string_buffer(512)
    ws2.WSAStartup(version, data)

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class SOCKET_ADDRESS(ctypes.Structure):
        _fields_ = [("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int)]

    class CSADDR_INFO(ctypes.Structure):
        _fields_ = [
            ("LocalAddr", SOCKET_ADDRESS),
            ("RemoteAddr", SOCKET_ADDRESS),
            ("iSocketType", ctypes.c_int),
            ("iProtocol", ctypes.c_int),
        ]

    class WSAQUERYSETW(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("lpszServiceInstanceName", ctypes.c_void_p),
            ("lpServiceClassId", ctypes.c_void_p),
            ("lpVersion", ctypes.c_void_p),
            ("lpszComment", ctypes.c_void_p),
            ("dwNameSpace", wintypes.DWORD),
            ("lpNSProviderId", ctypes.c_void_p),
            ("lpszContext", ctypes.c_wchar_p),
            ("dwNumberOfProtocols", wintypes.DWORD),
            ("lpafpProtocols", ctypes.c_void_p),
            ("lpszQueryString", ctypes.c_void_p),
            ("dwNumberOfCsAddrs", wintypes.DWORD),
            ("lpcsaBuffer", ctypes.c_void_p),
            ("dwOutputFlags", wintypes.DWORD),
            ("lpBlob", ctypes.c_void_p),
        ]

    spp = GUID()
    spp.Data1 = 0x00001101
    spp.Data2 = 0x0000
    spp.Data3 = 0x1000
    for index, byte in enumerate(bytes.fromhex("800000805F9B34FB")):
        spp.Data4[index] = byte

    query = WSAQUERYSETW()
    query.dwSize = ctypes.sizeof(query)
    query.lpServiceClassId = ctypes.cast(ctypes.pointer(spp), ctypes.c_void_p)
    query.dwNameSpace = 16  # NS_BTH
    query.lpszContext = f"({address})"

    lookup = ctypes.c_void_p()
    begin = ws2.WSALookupServiceBeginW
    begin.argtypes = [ctypes.POINTER(WSAQUERYSETW), wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    begin.restype = ctypes.c_int
    # LUP_FLUSHCACHE | LUP_RETURN_ADDR
    if begin(ctypes.byref(query), 0x1000 | 0x0100, ctypes.byref(lookup)) != 0:
        return None

    nxt = ws2.WSALookupServiceNextW
    nxt.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    nxt.restype = ctypes.c_int
    end = ws2.WSALookupServiceEnd
    end.argtypes = [ctypes.c_void_p]
    end.restype = ctypes.c_int

    try:
        size = wintypes.DWORD(4096)
        buffer = ctypes.create_string_buffer(size.value)
        if nxt(lookup, 0x0100, ctypes.byref(size), ctypes.cast(buffer, ctypes.c_void_p)) != 0:
            return None
        result = WSAQUERYSETW.from_buffer_copy(buffer)
        if not result.lpcsaBuffer or result.dwNumberOfCsAddrs < 1:
            return None
        info = CSADDR_INFO.from_address(result.lpcsaBuffer)
        if not info.RemoteAddr.lpSockaddr or info.RemoteAddr.iSockaddrLength < 30:
            return None
        raw = ctypes.string_at(info.RemoteAddr.lpSockaddr, 30)
        return channel_from_sockaddr(raw)
    finally:
        end(lookup)


def _bluetooth_dll():
    import ctypes

    last: Exception | None = None
    for name in ("BluetoothAPIs.dll", "bthprops.cpl"):
        try:
            return ctypes.WinDLL(name)
        except OSError as exc:
            last = exc
    raise LinkError(f"Windows Bluetooth API is not available ({last}).")
