# PyInstaller spec — same file builds on Linux, Windows and macOS.
# Build ON the target OS (PyInstaller does not cross-compile):
#   pyinstaller packaging/aurora.spec --noconfirm
#
# Windows notes: needs packaging/aurora.ico for a real icon (PNG is not a
# valid Windows icon); without it the exe gets the default PyInstaller icon.
# No installer (Inno Setup/NSIS) and no code signing here — unsigned builds
# trigger SmartScreen. Signing needs a paid cert / Azure Trusted Signing.
# macOS notes: needs packaging/aurora.icns for a real icon; unsigned,
# un-notarized .app triggers Gatekeeper. Release needs Apple Developer ID
# codesign + notarization + stapling, then a DMG — human/paid steps.
# ffmpeg: bundled only if found via $AURORA_FFMPEG or PATH at build time;
# otherwise Browse downloads need system ffmpeg (winget/brew/apt). yt-dlp
# ships as the yt_dlp Python package via hiddenimports.
import os
import shutil
import sys
from pathlib import Path

VERSION = "21.1.0"  # single source: pyproject.toml; tests/test_packaging.py enforces
ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "aurora-player" / "icon-256.png"), "."),
         (str(ROOT / "aurora-player" / "icon-512.png"), "."),
         (str(ROOT / "aurora_core"), "aurora_core")]
hidden = ["platformdirs", "mutagen", "numpy", "yt_dlp",
          "PySide6.QtNetwork", "PySide6.QtSvg", "PySide6.QtMultimedia"]
if sys.platform == "linux":
    hidden += ["mpris_server"]
binaries = []
ffmpeg = os.environ.get("AURORA_FFMPEG") or shutil.which("ffmpeg")
if ffmpeg:
    binaries.append((ffmpeg, "."))
else:
    print("WARNING: ffmpeg not found at build time — NOT bundled; "
          "Browse downloads will need system ffmpeg on the target machine.")
if sys.platform == "win32":
    icon_path = ROOT / "packaging" / "aurora.ico"
elif sys.platform == "darwin":
    icon_path = ROOT / "packaging" / "aurora.icns"
else:
    icon_path = ROOT / "aurora-player" / "icon-512.png"
if not icon_path.exists():
    print(f"WARNING: {icon_path.name} missing — building with default icon. "
          "Add packaging/aurora.ico (Windows) / packaging/aurora.icns (macOS).")
    icon = None
else:
    icon = str(icon_path)
a = Analysis([str(ROOT / "aurora-player" / "aurora_player.py")],
             pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hidden, hookspath=[], runtime_hooks=[],
             excludes=["tkinter"], noarchive=False)
pyz = PYZ(a.pure)
# Onefile: a single self-contained executable. The previous onedir
# bundle crashed instantly when the exe was separated from its
# _internal/ folder (zip-preview double-click, exe copied alone).
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="aurora-music",
          console=False, icon=icon, upx=False)
if sys.platform == "darwin":
    app = BUNDLE(exe, name="Aurora Music.app", icon=icon,
                 bundle_identifier="com.aurora.music",
                 info_plist={"CFBundleShortVersionString": VERSION,
                             "CFBundleVersion": VERSION,
                             "LSMinimumSystemVersion": "12.0",
                             "NSHighResolutionCapable": True})
