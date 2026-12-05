# -*- mode: python ; coding: utf-8 -*-
# PyInstaller onefile/windowed build for Android Brake Shaker (ABS).
# Build from pc-bridge/:  pyinstaller packaging/abs_bridge.spec

from pathlib import Path

root = Path(SPECPATH).resolve().parent
entry = root / "packaging" / "launch.py"
icon = root.parent / "brand" / "abs.ico"

a = Analysis(
    [str(entry)],
    pathex=[str(root)],
    binaries=[],
    datas=[],
    hiddenimports=["irsdk", "abs_bridge"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="AndroidBrakeShaker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # windowed GUI
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon) if icon.exists() else None,
)
