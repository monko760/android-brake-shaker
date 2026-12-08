"""Small window for the PC bridge. Standard-library tkinter, no extra install."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from .bluetooth import extract_address, list_paired_devices
from .config import EFFECT_LABELS, EFFECT_ORDER, PRIMARY_KNOB, Config, save
from .protocol import Effect
from .runner import Bridge
from .transport import LinkError


_EFFECT_IDS = {
    "abs": Effect.ABS,
    "kerb": Effect.KERB,
    "gear_shift": Effect.GEAR_SHIFT,
    "rev_limiter": Effect.REV_LIMITER,
    "shift_light": Effect.SHIFT_LIGHT,
    "wheel_lock": Effect.WHEEL_LOCK,
    "wheelspin": Effect.WHEELSPIN,
    "impact": Effect.IMPACT,
}


def run_gui(config: Config, config_path) -> int:
    _enable_windows_dpi()
    root = tk.Tk()
    root.title("Android Brake Shaker")
    root.geometry("760x880")
    root.minsize(640, 720)
    bridge = Bridge(config)
    app = _Window(root, bridge, config, config_path)
    app.build()
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.after(200, app.refresh)
    root.mainloop()
    return 0


class _Window:
    def __init__(self, root: tk.Tk, bridge: Bridge, config: Config, config_path) -> None:
        self.root = root
        self.bridge = bridge
        self.config = config
        self.config_path = config_path
        self.rows = {}

    def build(self) -> None:
        pad = {"padx": 8, "pady": 4}
        frame = ttk.Frame(self.root)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame,
            text="Bluetooth pairs once and needs no Wi-Fi and no ADB. USB cable is the other no-Wi-Fi path when debugging is allowed.",
            wraplength=720,
        ).pack(anchor="w", **pad)

        link_row = ttk.Frame(frame)
        link_row.pack(fill="x", **pad)
        ttk.Label(link_row, text="Link").pack(side="left")
        self.link = tk.StringVar(value=self.config.link)
        for value, label in (
            ("auto", "Auto"),
            ("usb", "USB cable"),
            ("usb_tether", "USB tether"),
            ("wifi", "Wi-Fi"),
            ("bluetooth", "Bluetooth"),
        ):
            ttk.Radiobutton(
                link_row, text=label, value=value, variable=self.link, command=self._apply_link
            ).pack(side="left", padx=6)

        ip_row = ttk.Frame(frame)
        ip_row.pack(fill="x", **pad)
        ttk.Label(ip_row, text="Phone IP").pack(side="left")
        self.ip = tk.StringVar(value=self.config.phone_ip)
        ttk.Entry(ip_row, textvariable=self.ip, width=18).pack(side="left", padx=6)
        ttk.Label(ip_row, text="Port").pack(side="left")
        self.port = tk.StringVar(value=str(self.config.phone_port))
        ttk.Entry(ip_row, textvariable=self.port, width=7).pack(side="left", padx=6)
        ttk.Label(ip_row, text="Leave IP empty to use discovery.").pack(side="left", padx=6)

        adb_row = ttk.Frame(frame)
        adb_row.pack(fill="x", **pad)
        ttk.Label(adb_row, text="adb").pack(side="left")
        self.adb = tk.StringVar(value=self.config.adb_path)
        ttk.Entry(adb_row, textvariable=self.adb, width=42).pack(side="left", padx=6)
        ttk.Button(adb_row, text="Browse", command=self._browse_adb).pack(side="left")
        ttk.Label(adb_row, text="Serial").pack(side="left", padx=(8, 0))
        self.serial = tk.StringVar(value=self.config.adb_serial)
        self.serial_box = ttk.Combobox(adb_row, textvariable=self.serial, width=18)
        self.serial_box.pack(side="left", padx=6)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", **pad)
        ttk.Button(buttons, text="Start", command=self._start).pack(side="left")
        ttk.Button(buttons, text="Stop", command=self.bridge.stop).pack(side="left", padx=6)
        ttk.Button(buttons, text="Test all", command=self._test_all).pack(side="left", padx=6)
        ttk.Button(buttons, text="Connect USB", command=self._connect_usb).pack(side="left", padx=6)
        ttk.Button(buttons, text="Save", command=self._save).pack(side="left", padx=6)

        bt_row = ttk.Frame(frame)
        bt_row.pack(fill="x", **pad)
        ttk.Label(bt_row, text="Paired phone").pack(side="left")
        self.bt = tk.StringVar(value=self.config.bt_address)
        self.bt_box = ttk.Combobox(bt_row, textvariable=self.bt, width=42)
        self.bt_box.pack(side="left", padx=6)
        ttk.Button(bt_row, text="Refresh", command=self._refresh_bt).pack(side="left")

        self.iracing = ttk.Label(frame, text="iRacing: stopped")
        self.iracing.pack(anchor="w", **pad)
        self.link_status = ttk.Label(frame, text="Link: stopped")
        self.link_status.pack(anchor="w", padx=8)
        self.phone = ttk.Label(frame, text="Phone: not found")
        self.phone.pack(anchor="w", padx=8, pady=4)
        self.adb_status = ttk.Label(frame, text="USB: not checked", wraplength=720)
        self.adb_status.pack(anchor="w", padx=8)

        cols = ttk.Frame(frame)
        cols.pack(fill="x", padx=8, pady=(10, 0))
        for index, text in enumerate(("On", "Effect", "Intensity", "Threshold", "")):
            ttk.Label(cols, text=text).grid(row=0, column=index, sticky="w", padx=4)

        for row_index, name in enumerate(EFFECT_ORDER, start=1):
            settings = getattr(self.config, name)
            enabled = tk.BooleanVar(value=settings.enabled)
            intensity = tk.IntVar(value=settings.intensity)
            knob_name, knob_label = PRIMARY_KNOB[name]
            knob = tk.StringVar(value=_format_knob(getattr(settings, knob_name)))
            ttk.Checkbutton(cols, variable=enabled, command=lambda n=name: self._sync(n)).grid(
                row=row_index, column=0, padx=4, pady=2
            )
            ttk.Label(cols, text=EFFECT_LABELS[name], width=16).grid(row=row_index, column=1, sticky="w")
            scale = ttk.Scale(
                cols,
                from_=0,
                to=255,
                orient="horizontal",
                length=180,
                variable=intensity,
                command=lambda _value, n=name: self._sync(n),
            )
            scale.grid(row=row_index, column=2, padx=4)
            knob_box = ttk.Frame(cols)
            knob_box.grid(row=row_index, column=3, sticky="w")
            ttk.Label(knob_box, text=knob_label, width=22).pack(side="left")
            entry = ttk.Entry(knob_box, textvariable=knob, width=8)
            entry.pack(side="left")
            entry.bind("<FocusOut>", lambda _event, n=name: self._sync(n))
            entry.bind("<Return>", lambda _event, n=name: self._sync(n))
            ttk.Button(cols, text="Test", command=lambda n=name: self._test_one(n)).grid(
                row=row_index, column=4, padx=4
            )
            self.rows[name] = (enabled, intensity, knob)

        self.log = tk.Text(frame, height=8, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=8, pady=8)

    def refresh(self) -> None:
        status = self.bridge.board.snapshot()
        self.iracing.configure(text="iRacing: " + status.iracing)
        self.link_status.configure(text="Link: " + status.link)
        self.phone.configure(text="Phone: " + status.phone + (f"  last: {status.last_cue}" if status.last_cue else ""))
        self.adb_status.configure(text="USB: " + (status.adb or "not checked"))
        serials = self.bridge.adb_serials()
        if serials:
            self.serial_box.configure(values=serials)
        text = "\n".join(self.bridge.board.log_lines())
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("1.0", text)
        self.log.configure(state="disabled")
        self.root.after(200, self.refresh)

    def _apply_form(self) -> None:
        self.config.link = self.link.get()
        self.config.phone_ip = self.ip.get().strip()
        self.config.adb_path = self.adb.get().strip()
        self.config.adb_serial = self.serial.get().strip()
        try:
            self.config.bt_address = extract_address(self.bt.get())
        except LinkError:
            self.config.bt_address = self.bt.get().strip()
        try:
            port = int(self.port.get())
            if port > 0:
                self.config.phone_port = port
        except ValueError:
            pass
        for name, (enabled, intensity, knob) in self.rows.items():
            settings = getattr(self.config, name)
            settings.enabled = bool(enabled.get())
            settings.intensity = max(0, min(255, int(float(intensity.get()))))
            knob_name, _label = PRIMARY_KNOB[name]
            current = getattr(settings, knob_name)
            try:
                parsed = float(knob.get())
                if isinstance(current, int):
                    parsed = int(parsed)
                setattr(settings, knob_name, parsed)
            except ValueError:
                pass

    def _sync(self, _name: str) -> None:
        self._apply_form()

    def _apply_link(self) -> None:
        self._apply_form()

    def _start(self) -> None:
        self._apply_form()
        self._save()
        self.bridge.start()

    def _connect_usb(self) -> None:
        self.link.set("usb")
        self._apply_form()
        if not self.bridge.running:
            self.bridge.start()
        self.bridge.refresh_usb()

    def _test_one(self, name: str) -> None:
        self._apply_form()
        if not self.bridge.running:
            self.bridge.start()
        self.bridge.send_test(_EFFECT_IDS[name])

    def _test_all(self) -> None:
        self._apply_form()
        if not self.bridge.running:
            self.bridge.start()
        for name in EFFECT_ORDER:
            self.bridge.send_test(_EFFECT_IDS[name])

    def _save(self) -> None:
        self._apply_form()
        save(self.config_path, self.config)
        self.bridge.board.log(f"Saved {self.config_path}")

    def _refresh_bt(self) -> None:
        phones, error = list_paired_devices()
        labels = [f"{phone.name}  {phone.address}" for phone in phones]
        self.bt_box.configure(values=labels)
        if labels and not self.bt.get().strip():
            self.bt.set(labels[0])
        if error:
            self.bridge.board.log(error)
        elif not phones:
            self.bridge.board.log(
                "No paired Bluetooth phones. Pair the phone in Windows Bluetooth settings, then Refresh."
            )
        else:
            self.bridge.board.log("Paired phones: " + ", ".join(labels))
        self._apply_form()

    def _browse_adb(self) -> None:
        path = filedialog.askopenfilename(title="Find adb.exe", filetypes=[("adb", "adb.exe"), ("All", "*.*")])
        if path:
            self.adb.set(path)
            self._apply_form()

    def close(self) -> None:
        try:
            self._save()
        except OSError:
            pass
        self.bridge.stop()
        self.root.destroy()


def _format_knob(value) -> str:
    if isinstance(value, float):
        return f"{value:.3g}"
    return str(value)


def _enable_windows_dpi() -> None:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        return
