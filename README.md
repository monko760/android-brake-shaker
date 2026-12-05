# Android Brake Shaker (ABS)

**Strap a phone. Feel the brakes.**

ABS turns an Android phone’s vibration motor into haptic feedback for iRacing: ABS, kerbs, shifts, the rev limiter, lockups, wheelspin, and impacts. A Windows app reads live telemetry. The phone vibrates over a **USB cable**, **USB tethering**, or **Wi-Fi**.

iRacing is a trademark of its owner. This project is independent and not affiliated with, endorsed by, or sponsored by iRacing.com Motorsport Simulations.

Brand notes: see [BRAND.md](BRAND.md).

Site: [monko760.github.io/android-brake-shaker](https://monko760.github.io/android-brake-shaker/).

## Downloads

Version 0.2.0 binaries are GitHub Release assets (they are not stored in this git tree). Stable names stay the same across versions:

| Build | Download |
| --- | --- |
| Android APK | [AndroidBrakeShaker-debug.apk](https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-debug.apk) |
| Windows installer | [AndroidBrakeShaker-Setup.exe](https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-Setup.exe) |
| Checksums | [`dist/SHA256SUMS.txt`](dist/SHA256SUMS.txt) and `SHA256SUMS.txt` on the [release](https://github.com/monko760/android-brake-shaker/releases/latest) |
| Landing page | [android-brake-shaker site](https://monko760.github.io/android-brake-shaker/) ([source](website/)) |

The Windows installer embeds a private CPython + tkinter runtime. You do **not** need to install Python yourself.

The Android package id is now `com.androidbrakeshaker.abs`. That is a **fresh install** next to any older `app.phonehaptics.iracing` build — uninstall the old one when you are ready.

## Quick start

### Phone

1. Copy the APK to the phone and open it. Allow installs from that file app if Android asks.
2. Open **Android Brake Shaker**. Leave the notification up. Screen can be off.
3. Tap **Battery** → allow unrestricted / ignore optimizations.
4. Press a **Test** button. Feel the motor before the PC is involved.

### Windows PC

1. Run `AndroidBrakeShaker-Setup-0.2.0.exe`.
2. If SmartScreen says “Windows protected your PC,” choose **More info → Run anyway** (the build is not Authenticode-signed yet).
3. Allow Private networks if the firewall asks (needed for Wi-Fi / USB tether discovery). USB cable mode does not need that rule.
4. Pick **USB cable**, **USB tether**, or **Wi-Fi**. Press **Start**, then **Test**.
5. Start an iRacing session and get in the car.

### USB cable (no Wi-Fi)

1. Enable Developer options (tap Build number 7 times; Samsung: Software information).
2. Turn on **USB debugging**. Plug in a **data** cable. Tap Allow.
3. Install [platform-tools](https://developer.android.com/tools/releases/platform-tools) and point the app at `adb.exe` (often `C:\platform-tools\adb.exe`).
4. Choose **USB cable** → Connect USB → Start → Test.

### Developer / source run

```bat
cd pc-bridge
py -3 -m pip install -r requirements.txt
py -3 -m abs_bridge gui
py -3 -m abs_bridge self-test
```

Or double-click `pc-bridge\run.bat` if you already have Python.

Config and logs live under `%APPDATA%\AndroidBrakeShaker`. On first run, settings are copied once from `%APPDATA%\iRacingPhoneHaptics` if that folder still exists.

## Website

Static site in `website/`. Download buttons point at GitHub Release assets:

- https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-debug.apk
- https://github.com/monko760/android-brake-shaker/releases/latest/download/AndroidBrakeShaker-Setup.exe

To publish the public GitHub repo + Pages + `v0.2.0` release (needs `gh` auth):

```bash
gh auth login   # or export GH_TOKEN with repo + workflow scopes
./scripts/publish-github.sh
```

## Build notes

- **APK:** `cd android && ./gradlew :app:assembleDebug`
- **Windows installer (Linux/NSIS path used here):** embedded Python + NSIS (`pc-bridge/packaging/stage_windows_runtime.sh` then `makensis installer-embed.nsi`). Produces `dist/AndroidBrakeShaker-Setup-0.2.0.exe`.
- **Windows PyInstaller + Inno (optional, on a Windows machine or `windows-latest` CI):** `pc-bridge\packaging\build_windows.ps1`

## Limits

- Wheel lock and wheelspin are guesses. ABS, rev limiter, gears, and rumble-strip audio are read from telemetry.
- One phone motor = one effect at a time.
- Installer and APK are unsigned distribution builds.
- Public downloads are the GitHub Release. The landing page is [GitHub Pages](https://monko760.github.io/android-brake-shaker/).
- SimHub remains an outline only (`simhub/`).

## Layout

- `pc-bridge/` — Windows bridge (`abs_bridge` package)
- `android/` — Kotlin app (`com.androidbrakeshaker.abs`)
- `website/` — landing page (GitHub Pages)
- `brand/` — logo SVG + Windows `.ico`
- `protocol/` — 16-byte cue protocol
- `dist/` — checksums for the 0.2.0 release binaries
- `simhub/` — optional outline

License: MIT. See `LICENSE`.
