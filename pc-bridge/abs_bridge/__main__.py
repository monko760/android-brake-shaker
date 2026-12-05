"""Command line for Android Brake Shaker (ABS) PC bridge."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import app_data_dir, default_config_path, load, migrate_config_if_needed, save
from .runner import play_demo, self_test
from .sender import CueSender


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="abs-bridge",
        description="Android Brake Shaker: send iRacing haptic cues to an Android phone over USB or Wi-Fi.",
    )
    parser.add_argument("--config", type=Path, default=None, help="Path to config.json")
    parser.add_argument("--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="Read iRacing and send cues. No window.")
    run.add_argument("--link", choices=("auto", "wifi", "usb", "usb_tether"))
    run.add_argument("--ip", default=None, help="Phone IP. Not used for the USB cable link.")

    gui = sub.add_parser("gui", help="Open the settings window.")
    gui.add_argument("--link", choices=("auto", "wifi", "usb", "usb_tether"))
    gui.add_argument("--ip", default=None)

    test = sub.add_parser("test", help="Send a demo sequence. iRacing does not need to be running.")
    test.add_argument("--link", choices=("auto", "wifi", "usb", "usb_tether"))
    test.add_argument("--ip", default=None)

    sub.add_parser("self-test", help="Loop back UDP and TCP cues on this PC. No phone, no sim.")
    sub.add_parser("discover", help="Listen for a phone for a few seconds and print what answers.")

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    if args.command == "self-test":
        return self_test()

    path = args.config or default_config_path()
    if args.config is None:
        migrate_config_if_needed(path)
    config = load(path)
    if getattr(args, "link", None):
        config.link = args.link
    if getattr(args, "ip", None) is not None:
        config.phone_ip = args.ip
    if not path.exists():
        save(path, config)

    command = args.command or "gui"
    if command == "gui":
        try:
            from .gui import run_gui
        except ImportError as exc:
            print("The window needs tkinter, which is included with python.org Python.")
            print(exc)
            return 1
        return run_gui(config, path)
    if command == "run":
        return _run_forever(config)
    if command == "test":
        return _run_demo(config)
    if command == "discover":
        return _discover(config)
    parser.print_help()
    return 2


def _setup_logging(verbose: bool) -> None:
    import logging

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        folder = app_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(folder / "bridge.log", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def _run_forever(config) -> int:
    import time

    from .runner import Bridge

    bridge = Bridge(config)
    bridge.start()
    print(f"Android Brake Shaker {__version__}. Link mode: {config.link}. Ctrl+C to stop.")
    try:
        while True:
            status = bridge.board.snapshot()
            print(f"{status.iracing} | {status.link} | {status.phone}", flush=True)
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        bridge.stop()
    return 0


def _run_demo(config) -> int:
    print("Sending the demo. iRacing does not need to be running.")
    link = _open_demo_link(config)
    if link is None:
        return 1
    sender = CueSender(link)
    try:
        count = play_demo(sender)
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        print(f"Send failed: {exc}")
        return 1
    finally:
        sender.close()
    print(f"Sent {count} demo cues on {link.describe()}.")
    return 0


def _open_demo_link(config):
    from .transport import Adb, LinkError, choose_mode, find_adb, open_link, select_serial

    mode = config.link
    if mode == "auto":
        mode = "wifi" if config.phone_ip.strip() else "usb"
    else:
        mode = choose_mode(mode, None)
    port = config.phone_port
    if mode == "usb":
        path = find_adb(config.adb_path)
        if path is None:
            print("adb was not found. Install platform-tools, or pass --ip and use Wi-Fi or USB tether.")
            return None
        try:
            adb = Adb(path, config.adb_serial or None)
            serial = select_serial(adb.devices(), config.adb_serial.strip())
            adb.forward(port, serial)
            print(f"USB forward on {serial} tcp:{port} -> phone tcp:{port}")
        except (LinkError, OSError) as exc:
            print(exc)
            return None
        link = open_link("usb", "127.0.0.1", port)
    else:
        host = config.phone_ip.strip()
        if not host:
            print("Pass --ip for Wi-Fi or USB tether. USB cable mode does not need an IP:")
            print("  py -3 -m abs_bridge test --link usb")
            return None
        link = open_link(mode, host, port)
    try:
        link.connect()
    except OSError as exc:
        print(f"Could not reach the phone: {exc}")
        link.close()
        return None
    return link


def _discover(config) -> int:
    import time

    from .transport import Discovery

    discovery = Discovery(config.discovery_port)
    discovery.start()
    print(f"Listening on UDP {config.discovery_port} for 6 seconds.")
    print("The phone app must be running. USB cable mode does not use discovery.")
    try:
        time.sleep(6.0)
    except KeyboardInterrupt:
        pass
    phones = discovery.snapshot(max_age=6.0)
    discovery.stop()
    if discovery.error:
        print(discovery.error)
    if not phones:
        print("No phone answered. Type its IP, or use USB cable mode.")
        return 1
    for phone in phones:
        print(f"{phone.name:20} {phone.ip:16} port {phone.port}  caps {phone.caps}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
