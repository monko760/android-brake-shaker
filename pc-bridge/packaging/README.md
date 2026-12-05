# Windows packaging

Two paths ship a Windows build of Android Brake Shaker.

## A. Embedded Python + NSIS (used for the 0.2.0 artifact)

No separate Python install for the user. The installer drops an embeddable
CPython 3.12 + tkinter runtime, `abs_bridge`, launchers, and Start Menu /
desktop shortcuts.

On Linux (what produced `dist/AndroidBrakeShaker-Setup-0.2.0.exe` in this
environment):

1. Build / refresh `/tmp/abs-winbuild/runtime` (embeddable Python + tcltk MSI bits + pyirsdk + win_amd64 PyYAML).
2. `./stage_windows_runtime.sh`
3. `makensis installer-embed.nsi`

Output: `dist/AndroidBrakeShaker-Setup-0.2.0.exe` (Nullsoft installer PE).

## B. PyInstaller + Inno Setup (Windows machine or `windows-latest` CI)

```powershell
powershell -ExecutionPolicy Bypass -File pc-bridge\packaging\build_windows.ps1
```

Needs Python 3.12+, PyInstaller, and optionally Inno Setup (`ISCC`).
The GitHub Actions job `windows-installer` in `.github/workflows/build.yml`
targets this path. It will not run on Origin alone until the repo is connected
to a host that executes GitHub Actions (or you run the script on White-Lion).
