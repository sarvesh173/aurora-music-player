#!/usr/bin/env bash
# ============================================================
# Aurora Music — .deb builder
# Builds aurora-music_<version>_all.deb for Debian 12+ / Kali.
# Usage:  bash packaging/build_deb.sh   (run from repo root or anywhere)
# Output: packages/aurora-music_<version>_all.deb
# ============================================================
set -euo pipefail
umask 022  # dpkg-deb rejects control dirs/files with restrictive perms
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"                 # repo root (contains aurora-player/)
SRC="$ROOT/aurora-player"
VERSION="$(grep -oP 'APP_VERSION\s*=\s*"\K[0-9.]+' "$SRC/aurora_player.py" || true)"
# Single source of truth is pyproject.toml (21.1.0); APP_VERSION must match it.
[ -n "$VERSION" ] || { echo "ERROR: APP_VERSION not found in aurora_player.py" >&2; exit 1; }
PYPROJECT_VERSION="$(grep -oP '^version\s*=\s*"\K[0-9.]+' "$ROOT/pyproject.toml" | head -1)"
[ "$VERSION" = "$PYPROJECT_VERSION" ] || { echo "ERROR: version drift APP_VERSION=$VERSION pyproject=$PYPROJECT_VERSION" >&2; exit 1; }
OUT="$ROOT/packages"
DEB_ARCH="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
PKG="/tmp/aurora-deb-build/aurora-music_${VERSION}_${DEB_ARCH}"

echo "[build_deb] Aurora Music v$VERSION"
rm -rf "$PKG"; mkdir -p "$PKG/DEBIAN" \
  "$PKG/opt/aurora-music" \
  "$PKG/usr/bin" \
  "$PKG/usr/share/applications" \
  "$PKG/usr/share/icons/hicolor/256x256/apps" \
  "$PKG/usr/share/icons/hicolor/512x512/apps" \
  "$PKG/usr/share/doc/aurora-music"

# ---- app payload ----
if [ -x "$ROOT/dist/aurora-music" ]; then
  # Bundled PyInstaller onefile: no system Python/Qt dependency.
  # python3-pyside6.* does not exist on Debian 12 / Ubuntu <=24.04,
  # which made the old .deb uninstallable on its claimed targets.
  install -m 755 "$ROOT/dist/aurora-music" "$PKG/opt/aurora-music/aurora-music"
  BUNDLED=1
else
  echo "ERROR: dist/aurora-music binary missing; build it first (pyinstaller packaging/aurora.spec)" >&2
  exit 1
fi
install -m 644 "$SRC/icon-256.png" "$PKG/usr/share/icons/hicolor/256x256/apps/aurora-music.png"
install -m 644 "$SRC/icon-512.png" "$PKG/usr/share/icons/hicolor/512x512/apps/aurora-music.png"
install -m 644 "$ROOT/README.md"  "$PKG/usr/share/doc/aurora-music/README.md" 2>/dev/null || true
install -m 644 "$ROOT/INSTALL.md" "$PKG/usr/share/doc/aurora-music/INSTALL.md" 2>/dev/null || true

# ---- launcher (Celeron-friendly: no compositing surprises, software fallback OK) ----
cat > "$PKG/usr/bin/aurora-music" <<'EOF'
#!/usr/bin/env bash
# Aurora Music launcher — tuned for low-spec machines (4GB RAM / Celeron)
export QT_AUTO_SCREEN_SCALE_FACTOR=1
if [ -x /opt/aurora-music/aurora-music ]; then
  exec /opt/aurora-music/aurora-music "$@"
fi
exec python3 /opt/aurora-music/aurora_player.py "$@"
EOF
chmod 755 "$PKG/usr/bin/aurora-music"

# ---- desktop entry ----
cat > "$PKG/usr/share/applications/aurora-music.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Aurora Music
GenericName=Music Player
Comment=Lightweight Material 3 music player
Exec=aurora-music
Icon=aurora-music
Terminal=false
Categories=AudioVideo;Audio;Player;
Keywords=music;player;mp3;flac;aurora;
StartupWMClass=aurora_player.py
EOF
chmod 644 "$PKG/usr/share/applications/aurora-music.desktop"

# ---- control ----
INSTALLED_SIZE=$(du -sk "$PKG" --exclude=DEBIAN | cut -f1)
cat > "$PKG/DEBIAN/control" <<EOF
Package: aurora-music
Version: $VERSION
Section: sound
Priority: optional
Architecture: $DEB_ARCH
Installed-Size: $INSTALLED_SIZE
Depends: libegl1, libgl1, libpulse0, libxcb-cursor0, libxkbcommon0, libxkbcommon-x11-0, libfontconfig1, libdbus-1-3
Recommends: ffmpeg, yt-dlp
Maintainer: Aurora Project <aurora@localhost>
Homepage: https://github.com/sarvesh173/aurora-music-player
Description: Lightweight Material 3 music player
 Aurora Music is a fast, native Qt music player with a full
 Material Design 3 dark theme. Runs smoothly on low-spec
 hardware (4 GB RAM / Intel Celeron). Features: library scan,
 full playlist management, queue editing, live hue-slider
 theming, animated beat-graph visualizer, search, MPRIS media
 keys, system tray, agent-friendly CLI (queue/playlist/theme),
 playback via QtMultimedia. Browse: online iTunes search with
 infinite scroll, auto-suggestions and yt-dlp + ffmpeg downloads
 (browser cookies opt-in only, off by default). Qt >= 6.8 enables
 live spectrum sync; Qt 6.5-6.7 uses the fallback.
EOF

# ---- postinst: never install Python packages as root (security P0) ----
cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
echo "aurora-music: optional MPRIS/yt-dlp are NOT installed as root; install via apt/pipx as your user if needed."
exit 0
EOF
chmod 755 "$PKG/DEBIAN/postinst"

# ---- build ----
mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$PKG" "$OUT/aurora-music_${VERSION}_${DEB_ARCH}.deb"
echo "[build_deb] DONE -> $OUT/aurora-music_${VERSION}_${DEB_ARCH}.deb"
dpkg-deb -I "$OUT/aurora-music_${VERSION}_${DEB_ARCH}.deb"
