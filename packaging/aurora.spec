# PyInstaller spec — same file builds on Linux, Windows and macOS.
# Build on the target OS (PyInstaller does not cross-compile):
#   pyinstaller packaging/aurora.spec
import sys
from pathlib import Path
ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "aurora-player" / "icon-512.png"), "."),
         (str(ROOT / "aurora_core"), "aurora_core")]
hidden = ["platformdirs", "mutagen", "yt_dlp"]
if sys.platform == "linux":
    hidden += ["mpris_server"]
a = Analysis([str(ROOT / "aurora-player" / "aurora_player.py")],
             pathex=[str(ROOT)], binaries=[], datas=datas,
             hiddenimports=hidden, hookspath=[], runtime_hooks=[],
             excludes=["tkinter"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="aurora-music",
          console=False, icon=str(ROOT / "aurora-player" / "icon-512.png"))
coll = COLLECT(exe, a.binaries, a.datas, name="aurora-music")
if sys.platform == "darwin":
    app = BUNDLE(coll, name="Aurora Music.app",
                 icon=str(ROOT / "aurora-player" / "icon-512.png"),
                 bundle_identifier="com.aurora.music")
