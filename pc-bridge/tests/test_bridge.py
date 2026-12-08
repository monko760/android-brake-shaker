"""Cue encoding, detection, USB/Wi-Fi link choice, and loopback."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from abs_bridge.bluetooth import (
    BluetoothLink,
    address_from_windows_bytes,
    channel_from_sockaddr,
    extract_address,
    normalize_address,
)
from abs_bridge.config import Config, load, migrate_config_if_needed, save
from abs_bridge.detector import Detector, Sample
from abs_bridge.protocol import (
    PACKET_SIZE,
    Caps,
    Cue,
    DiscType,
    Effect,
    Flags,
    Pattern,
    crc16,
    decode,
    decode_discovery,
    encode,
    encode_discovery,
    feed_tcp,
)
from abs_bridge.runner import self_test
from abs_bridge.sender import CueSender
from abs_bridge.transport import (
    Adb,
    AdbStatus,
    MemoryTransport,
    adb_command,
    choose_mode,
    parse_adb_devices,
    pick_phone,
    select_serial,
)
from abs_bridge.transport import PhoneSight


def sample(**kwargs) -> Sample:
    base = dict(time_s=0.0, speed_mps=20.0, on_track=True, vert_accel=9.81)
    base.update(kwargs)
    return Sample(**base)


class ProtocolTest(unittest.TestCase):
    def test_roundtrip_every_effect(self):
        for effect in Effect.ALL:
            cue = Cue(effect, 200, Flags.ONESHOT | Flags.TEST, 40, Pattern.CLICK, 7)
            packet = encode(cue)
            self.assertEqual(len(packet), PACKET_SIZE)
            self.assertEqual(decode(packet), cue)

    def test_rejects_bad_magic_crc_and_short_packet(self):
        packet = bytearray(encode(Cue(Effect.ABS, 10, Flags.CONTINUOUS, 0, Pattern.RUMBLE, 1)))
        self.assertIsNone(decode(bytes(packet[:10])))
        packet[0] = 0
        self.assertIsNone(decode(bytes(packet)))
        packet = bytearray(encode(Cue(Effect.ABS, 10, Flags.CONTINUOUS)))
        packet[-1] ^= 0xFF
        self.assertIsNone(decode(bytes(packet)))
        self.assertIsNone(decode(b"this is not a cue!!"))

    def test_crc_matches_known_vector(self):
        # CRC-16/CCITT-FALSE of "123456789" is 0x29B1. Locks the implementation.
        self.assertEqual(crc16(b"123456789"), 0x29B1)

    def test_tcp_reframe_and_resync(self):
        first = encode(Cue(Effect.GEAR_SHIFT, 80, Flags.ONESHOT, 25, Pattern.CLICK, 1))
        second = encode(Cue(Effect.IMPACT, 255, Flags.ONESHOT, 50, Pattern.THUD, 2))
        blob = first + second
        buf = b""
        found = []
        for index in range(0, len(blob), 3):
            buf, cues = feed_tcp(buf, blob[index : index + 3])
            found.extend(cues)
        self.assertEqual([cue.effect for cue in found], [Effect.GEAR_SHIFT, Effect.IMPACT])
        buf, cues = feed_tcp(b"", b"\x00" + first)
        self.assertEqual(cues[0].effect, Effect.GEAR_SHIFT)

    def test_discovery_roundtrip(self):
        packet = encode_discovery(DiscType.ANNOUNCE, 47821, Caps.AMPLITUDE | Caps.PRIMITIVES, "Pixel")
        msg_type, announce = decode_discovery(packet)
        self.assertEqual(msg_type, DiscType.ANNOUNCE)
        self.assertEqual(announce.port, 47821)
        self.assertEqual(announce.name, "Pixel")
        self.assertIsNone(decode_discovery(packet[:-1] + b"\x00"))


class DetectorTest(unittest.TestCase):
    def test_abs_and_fallback_and_suppresses_lock(self):
        detector = Detector(Config())
        out = detector.update(sample(brake=0.8, brake_abs_active=True))
        self.assertIn(Effect.ABS, out.continuous)
        self.assertNotIn(Effect.WHEEL_LOCK, out.continuous)

        detector = Detector(Config())
        for time_s, long_accel in ((0.00, 0), (0.05, -14), (0.10, 0), (0.16, -14)):
            out = detector.update(
                sample(time_s=time_s, brake=1.0, speed_mps=30, long_accel=long_accel, brake_abs_active=True)
            )
        self.assertIn(Effect.ABS, out.continuous)
        self.assertNotIn(Effect.WHEEL_LOCK, out.continuous)

        detector = Detector(Config())
        out = None
        for index, long_accel in enumerate((0, -8, 0, -8, 0, -8)):
            out = detector.update(
                sample(time_s=index * 0.02, brake=0.8, long_accel=long_accel, brake_abs_active=None)
            )
        self.assertIn(Effect.ABS, out.continuous)

    def test_kerb_spike_rumble_and_shock(self):
        detector = Detector(Config())
        first = detector.update(sample(time_s=0.0, vert_accel=9.81))
        self.assertFalse(any(cue.effect == Effect.KERB for cue in first.oneshots))
        second = detector.update(sample(time_s=0.05, vert_accel=25.0))
        self.assertTrue(any(cue.effect == Effect.KERB for cue in second.oneshots))

        detector = Detector(Config())
        riding = detector.update(sample(time_s=0.0, track_surface=11, rumble_pitch_hz=40, speed_mps=30))
        self.assertIn(Effect.KERB, riding.continuous)
        self.assertFalse(any(cue.effect == Effect.KERB for cue in riding.oneshots))

        detector = Detector(Config())
        shock = detector.update(sample(time_s=0.0, shock_vel_mps=2.0))
        self.assertTrue(any(cue.effect == Effect.KERB for cue in shock.oneshots))

        config = Config()
        config.kerb.enabled = False
        detector = Detector(config)
        muted = detector.update(sample(time_s=0.2, vert_accel=40, shock_vel_mps=5))
        self.assertFalse(any(cue.effect == Effect.KERB for cue in muted.oneshots))
        self.assertNotIn(Effect.KERB, muted.continuous)

    def test_off_track_skips_kerb_but_keeps_impact(self):
        detector = Detector(Config())
        detector.update(sample(time_s=0.0, on_track=False, long_accel=0.0))
        out = detector.update(sample(time_s=0.05, on_track=False, vert_accel=40, long_accel=40))
        self.assertFalse(any(cue.effect == Effect.KERB for cue in out.oneshots))
        self.assertTrue(any(cue.effect == Effect.IMPACT for cue in out.oneshots))

    def test_gear_shift_once_and_not_on_the_first_sample(self):
        detector = Detector(Config())
        self.assertFalse(detector.update(sample(time_s=0.0, gear=2)).oneshots)
        shifted = detector.update(sample(time_s=0.1, gear=3))
        self.assertEqual([cue.effect for cue in shifted.oneshots], [Effect.GEAR_SHIFT])
        held = detector.update(sample(time_s=0.12, gear=3))
        self.assertFalse(any(cue.effect == Effect.GEAR_SHIFT for cue in held.oneshots))

    def test_rev_limiter_suppresses_shift_light(self):
        detector = Detector(Config())
        out = detector.update(sample(time_s=1.0, rpm=9000, engine_warnings=0x20, shift_rpm=8000, blink_rpm=8600))
        self.assertIn(Effect.REV_LIMITER, out.continuous)
        self.assertFalse(any(cue.effect == Effect.SHIFT_LIGHT for cue in out.oneshots))

        detector = Detector(Config())
        quiet = detector.update(sample(time_s=0.0, rpm=7000, shift_rpm=8000, blink_rpm=8600))
        self.assertFalse(any(cue.effect == Effect.SHIFT_LIGHT for cue in quiet.oneshots))
        lit = detector.update(sample(time_s=0.2, rpm=7900, shift_rpm=8000, blink_rpm=8600))
        self.assertTrue(any(cue.effect == Effect.SHIFT_LIGHT for cue in lit.oneshots))
        too_soon = detector.update(sample(time_s=0.25, rpm=7900, shift_rpm=8000, blink_rpm=8600))
        self.assertFalse(any(cue.effect == Effect.SHIFT_LIGHT for cue in too_soon.oneshots))

    def test_wheel_lock_needs_a_hold_and_real_decel_does_not_trip(self):
        detector = Detector(Config())
        early = detector.update(sample(time_s=0.0, brake=1.0, speed_mps=30, long_accel=0.0))
        self.assertNotIn(Effect.WHEEL_LOCK, early.continuous)
        still = detector.update(sample(time_s=0.05, brake=1.0, speed_mps=30, long_accel=0.0))
        self.assertNotIn(Effect.WHEEL_LOCK, still.continuous)
        locked = detector.update(sample(time_s=0.12, brake=1.0, speed_mps=30, long_accel=-1.0))
        self.assertIn(Effect.WHEEL_LOCK, locked.continuous)

        detector = Detector(Config())
        detector.update(sample(time_s=0.0, brake=1.0, speed_mps=30, long_accel=-14.0))
        braking = detector.update(sample(time_s=0.2, brake=1.0, speed_mps=30, long_accel=-14.0))
        self.assertNotIn(Effect.WHEEL_LOCK, braking.continuous)

    def test_wheelspin_yaw_and_launch(self):
        detector = Detector(Config())
        slide = detector.update(sample(time_s=0.0, throttle=1.0, speed_mps=20, yaw_rate=1.0, long_accel=4))
        self.assertIn(Effect.WHEELSPIN, slide.continuous)
        detector = Detector(Config())
        launch = detector.update(sample(time_s=0.0, throttle=1.0, speed_mps=10, rpm=5000, long_accel=0.2, yaw_rate=0))
        self.assertIn(Effect.WHEELSPIN, launch.continuous)
        detector = Detector(Config())
        hooked = detector.update(sample(time_s=0.0, throttle=1.0, speed_mps=10, rpm=5000, long_accel=8, yaw_rate=0))
        self.assertNotIn(Effect.WHEELSPIN, hooked.continuous)

    def test_impact_from_a_horizontal_spike(self):
        detector = Detector(Config())
        detector.update(sample(time_s=0.0, long_accel=0.0, lat_accel=0.0))
        hit = detector.update(sample(time_s=0.05, long_accel=-30.0, lat_accel=0.0))
        self.assertTrue(any(cue.effect == Effect.IMPACT and cue.pattern == Pattern.THUD for cue in hit.oneshots))


class SenderAndLinkTest(unittest.TestCase):
    def test_heartbeat_and_stop(self):
        clock = {"t": 0.0}
        transport = MemoryTransport()
        sender = CueSender(transport, heartbeat_s=0.1, clock=lambda: clock["t"])
        from abs_bridge.detector import Output

        sender.send_output(Output(continuous={Effect.ABS: 180}))
        sender.send_output(Output(continuous={Effect.ABS: 180}))
        self.assertEqual(len(transport.packets), 1)
        clock["t"] = 0.15
        sender.send_output(Output(continuous={Effect.ABS: 184}))
        self.assertEqual(len(transport.packets), 2)
        sender.send_output(Output())
        stopped = decode(transport.packets[-1])
        self.assertEqual(stopped.effect, Effect.ABS)
        self.assertTrue(stopped.flags & Flags.STOP)

    def test_pipeline_encodes_detector_output(self):
        transport = MemoryTransport()
        sender = CueSender(transport, clock=lambda: 0.0)
        detector = Detector(Config())
        sender.send_output(detector.update(sample(brake=0.9, brake_abs_active=True)))
        cue = decode(transport.packets[-1])
        self.assertEqual(cue.effect, Effect.ABS)
        self.assertTrue(cue.flags & Flags.CONTINUOUS)
        self.assertEqual(len(transport.packets[-1]), PACKET_SIZE)

    def test_adb_parse_and_forward_command(self):
        text = "List of devices attached\nR58N123ABC\tdevice\nemulator-5554\tunauthorized\n"
        status = parse_adb_devices(text)
        self.assertEqual(status.authorized, ["R58N123ABC"])
        self.assertEqual(status.unauthorized, ["emulator-5554"])
        self.assertIn("Allow", AdbStatus(unauthorized=["x"]).message())
        self.assertEqual(
            adb_command(r"C:\platform-tools\adb.exe", "R58N123ABC", "forward", "tcp:47821", "tcp:47821"),
            [r"C:\platform-tools\adb.exe", "-s", "R58N123ABC", "forward", "tcp:47821", "tcp:47821"],
        )
        self.assertEqual(select_serial(status, ""), "R58N123ABC")
        two = AdbStatus(authorized=["TETHER99", "RFCRC1HTZ9R"])
        self.assertEqual(select_serial(two, "RFCRC1HTZ9R"), "RFCRC1HTZ9R")
        with self.assertRaises(Exception) as busy:
            select_serial(AdbStatus(authorized=["a", "b"]), "")
        self.assertIn("RFCRC1HTZ9R", two.authorized)
        self.assertIn("will not guess", str(busy.exception))
        self.assertIn("More than one phone", two.message())

        calls = []

        def fake_run(command, **_kwargs):
            calls.append(command)

            class Result:
                returncode = 0
                stdout = "List of devices attached\nABC\tdevice\n"
                stderr = ""

            return Result()

        adb = Adb("adb", run=fake_run)
        serial = select_serial(adb.devices(), "")
        adb.forward(47821, serial)
        self.assertEqual(calls[0], ["adb", "devices"])
        self.assertEqual(calls[1], ["adb", "-s", "ABC", "forward", "tcp:47821", "tcp:47821"])
        adb.forward(47821, "RFCRC1HTZ9R", others=["TETHER99", "RFCRC1HTZ9R"])
        self.assertEqual(
            calls[2],
            ["adb", "-s", "TETHER99", "forward", "--remove", "tcp:47821"],
        )
        self.assertEqual(
            calls[3],
            ["adb", "-s", "RFCRC1HTZ9R", "forward", "tcp:47821", "tcp:47821"],
        )
        self.assertNotIn(["adb", "forward", "tcp:47821", "tcp:47821"], calls)

    def test_auto_prefers_usb_when_a_phone_is_authorized(self):
        self.assertEqual(choose_mode("auto", AdbStatus(authorized=["ABC"])), "usb")
        self.assertEqual(choose_mode("auto", AdbStatus()), "wifi")
        self.assertEqual(choose_mode("wifi", AdbStatus(authorized=["ABC"])), "wifi")
        self.assertEqual(choose_mode("usb_tether", None), "usb_tether")
        self.assertEqual(choose_mode("bluetooth", AdbStatus(authorized=["ABC"])), "bluetooth")

    def test_pick_phone_manual_ip_and_tether(self):
        wifi = PhoneSight("192.168.1.20", 47821, "Pixel", 0, seen=2)
        tether = PhoneSight("192.168.42.129", 47821, "Pixel", 0, seen=1)
        self.assertEqual(pick_phone([wifi], "10.0.0.8", 47821, False), ("10.0.0.8", 47821))
        self.assertEqual(pick_phone([wifi, tether], "", 47821, True)[0], "192.168.42.129")
        self.assertEqual(pick_phone([wifi, tether], "", 47821, False)[0], "192.168.1.20")

    def test_config_roundtrip(self):
        config = Config()
        config.link = "usb"
        config.phone_ip = "192.168.42.129"
        config.kerb.vert_delta_mps2 = 5.5
        config.abs.intensity = 999
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            save(path, config)
            loaded = load(path)
        self.assertEqual(loaded.link, "usb")
        self.assertEqual(loaded.phone_ip, "192.168.42.129")
        self.assertEqual(loaded.kerb.vert_delta_mps2, 5.5)
        self.assertEqual(loaded.abs.intensity, 255)
        config.bt_address = "aa:bb:cc:dd:ee:ff"
        config.link = "bluetooth"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            save(path, config)
            loaded = load(path)
        self.assertEqual(loaded.link, "bluetooth")
        self.assertEqual(loaded.bt_address, "aa:bb:cc:dd:ee:ff")

    def test_migrate_config_copies_legacy_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            legacy = root / "legacy" / "config.json"
            dest = root / "AndroidBrakeShaker" / "config.json"
            legacy.parent.mkdir(parents=True)
            config = Config()
            config.phone_ip = "10.0.0.9"
            config.link = "wifi"
            save(legacy, config)
            with unittest.mock.patch("abs_bridge.config._legacy_config_candidates", return_value=[legacy]):
                first = migrate_config_if_needed(dest)
            self.assertEqual(first, dest)
            self.assertTrue(dest.exists())
            self.assertEqual(load(dest).phone_ip, "10.0.0.9")
            # Second call must not overwrite an existing dest.
            save(legacy, Config())
            with unittest.mock.patch("abs_bridge.config._legacy_config_candidates", return_value=[legacy]):
                second = migrate_config_if_needed(dest)
            self.assertEqual(second, dest)
            self.assertEqual(load(dest).phone_ip, "10.0.0.9")

    def test_bluetooth_address_and_reconnect(self):
        self.assertEqual(normalize_address("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(extract_address("Galaxy S10+  11:22:33:44:55:66"), "11:22:33:44:55:66")
        self.assertEqual(address_from_windows_bytes(bytes([0x66, 0x55, 0x44, 0x33, 0x22, 0x11])), "11:22:33:44:55:66")
        raw = bytearray(30)
        raw[26:30] = (5).to_bytes(4, "little")
        self.assertEqual(channel_from_sockaddr(bytes(raw)), 5)

        class FakeSock:
            def __init__(self) -> None:
                self.buf = b""
                self.fail = 0

            def sendall(self, data: bytes) -> None:
                if self.fail:
                    self.fail -= 1
                    raise OSError("dropped")
                self.buf += data

            def close(self) -> None:
                return None

            def settimeout(self, _timeout: float) -> None:
                return None

        socks: list[FakeSock] = []

        def opener(_address: str) -> FakeSock:
            sock = FakeSock()
            if not socks:
                sock.fail = 1
            socks.append(sock)
            return sock

        link = BluetoothLink("11:22:33:44:55:66", opener=opener)
        packet = b"\x01" * 16
        link.send(packet)
        self.assertEqual(len(socks), 2)
        self.assertEqual(socks[1].buf, packet)
        self.assertEqual(link.describe(), "Bluetooth 11:22:33:44:55:66")
        link.close()

    def test_self_test_loopback(self):
        self.assertEqual(self_test(), 0)


if __name__ == "__main__":
    unittest.main()
