#!/usr/bin/env bash
# Aurora Music — AppImage builder (x86_64 / aarch64, build on target arch)
# Usage: bash linux-packages/build-appimage.sh
# appimagetool trust: set APPIMAGETOOL=/path/to/appimagetool (local, trusted)
# OR APPIMAGETOOL_SHA256=<sha256 of the downloaded tool>. Without either this
# script FAILS instead of running an unverified download (audit P0).
# Bundling note: PyInstaller bundles Python deps installed in the build env
# (PySide6, mutagen, numpy, yt-dlp, platformdirs, mpris_server). ffmpeg is
# NOT bundled by default (needed only for Browse downloads/conversion);
# set AURORA_BUNDLE_FFMPEG=1 to copy the system ffmpeg into the AppDir.
set -euo pipefail
VERSION="21.1.0"  # single source: pyproject.toml; tests/test_packaging.py enforces
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
SRC="$ROOT/aurora-player"
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|aarch64) ;;
  *) echo "ERROR: unsupported arch $ARCH (x86_64/aarch64 only)" >&2; exit 1 ;;
esac
command -v pyinstaller >/dev/null || { echo "ERROR: pip install pyinstaller first" >&2; exit 1; }
BUILD="/tmp/aurora-appimage-build"
rm -rf "$BUILD"; mkdir -p "$BUILD"
cat > "$BUILD/aurora.spec" << SPECEOF
# -*- mode: python ; coding: utf-8 -*-
a = Analysis(['$SRC/aurora_player.py'],
    pathex=['$ROOT'],
    binaries=[],
    datas=[('$SRC/icon-256.png', '.'), ('$SRC/icon-512.png', '.')],
    hiddenimports=['PySide6.QtMultimedia', 'PySide6.QtSvg', 'PySide6.QtNetwork',
                   'mutagen', 'numpy', 'yt_dlp', 'platformdirs', 'mpris_server'],
    hookspath=[], runtime_hooks=[], excludes=['tkinter'], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='aurora-music',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, icon='$SRC/icon-512.png')
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name='aurora-music')
SPECEOF
cd "$BUILD"
pyinstaller aurora.spec --noconfirm
test -x dist/aurora-music/aurora-music || { echo "ERROR: PyInstaller produced no binary" >&2; exit 1; }
# --- appimagetool: local trusted copy, or checksum-verified download ---
if [ -n "${APPIMAGETOOL:-}" ]; then
  cp "$APPIMAGETOOL" ./appimagetool
elif [ -n "${APPIMAGETOOL_SHA256:-}" ]; then
  wget -q -O appimagetool "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-${ARCH}.AppImage"
  echo "${APPIMAGETOOL_SHA256}  appimagetool" | sha256sum -c - || {
    echo "ERROR: appimagetool checksum mismatch — refusing to run it" >&2; exit 1; }
else
  echo "ERROR: set APPIMAGETOOL=/path/to/appimagetool or APPIMAGETOOL_SHA256=<sha256>." >&2
  echo "Refusing to download and run an unverified appimagetool." >&2
  exit 1
fi
chmod +x appimagetool
mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/512x512/apps
cp -r dist/aurora-music/* AppDir/usr/bin/
if [ "${AURORA_BUNDLE_FFMPEG:-0}" = "1" ]; then
  FFMPEG_BIN="$(command -v ffmpeg || true)"
  [ -n "$FFMPEG_BIN" ] || { echo "ERROR: AURORA_BUNDLE_FFMPEG=1 but no ffmpeg on PATH" >&2; exit 1; }
  cp "$FFMPEG_BIN" AppDir/usr/bin/ffmpeg
  echo "NOTE: bundled system ffmpeg ($FFMPEG_BIN); its shared libs still come from the host."
else
  echo "NOTE: ffmpeg NOT bundled — Browse downloads need system ffmpeg on the host."
fi
cp "$SRC/icon-512.png" AppDir/usr/share/icons/hicolor/512x512/apps/aurora-music.png
cp AppDir/usr/share/icons/hicolor/512x512/apps/aurora-music.png AppDir/aurora-music.png
cat > AppDir/aurora-music.desktop << DESKTOPEOF
[Desktop Entry]
Type=Application
Name=Aurora Music
GenericName=Music Player
Exec=aurora-music
Icon=aurora-music
Terminal=false
Categories=AudioVideo;Audio;Player;
X-AppImage-Version=${VERSION}
DESKTOPEOF
cp AppDir/aurora-music.desktop AppDir/usr/share/applications/
cat > AppDir/AppRun << 'RUNEOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="$HERE/usr/bin:$PATH"
exec "$HERE/usr/bin/aurora-music" "$@"
RUNEOF
chmod +x AppDir/AppRun
./appimagetool AppDir "aurora-music-${VERSION}-${ARCH}.AppImage"
test -s "aurora-music-${VERSION}-${ARCH}.AppImage" || { echo "ERROR: no AppImage produced" >&2; exit 1; }
echo "AppImage built: $BUILD/aurora-music-${VERSION}-${ARCH}.AppImage"
