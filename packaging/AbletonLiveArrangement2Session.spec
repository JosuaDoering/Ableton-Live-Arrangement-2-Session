# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the standalone macOS app "Ableton Live Arrangement 2 Session.app"."""

import os
from pathlib import Path

project_root = Path(SPECPATH).resolve().parent
app_version = os.environ.get("APP_VERSION", "1.0.0")
icon_file = str(project_root / "packaging" / "AbletonLiveArrangement2Session.icns")

a = Analysis(
    [str(project_root / "packaging" / "entry.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        (str(project_root / "ableton_live_arrangement_2_session" / "web"), "ableton_live_arrangement_2_session/web"),
    ],
    hiddenimports=[
        "webview.platforms.cocoa",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ableton Live Arrangement 2 Session",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Ableton Live Arrangement 2 Session",
)

app = BUNDLE(
    coll,
    name="Ableton Live Arrangement 2 Session.app",
    icon=icon_file,
    bundle_identifier="de.abletonarrangement2session.app",
    info_plist={
        "CFBundleDisplayName": "Ableton Live Arrangement 2 Session",
        "CFBundleName": "Ableton Live Arrangement 2 Session",
        "CFBundleShortVersionString": app_version,
        "CFBundleVersion": app_version,
        "CFBundleDevelopmentRegion": "de",
        "LSApplicationCategoryType": "public.app-category.music",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
    },
)
