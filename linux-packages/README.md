# Aurora Music — Linux Packages

This folder contains build scripts for all major Linux package formats.

## Supported Formats

| Format | File | Target Distros |
|--------|------|----------------|
| **Debian (.deb)** | `build-debian.sh` | Debian, Ubuntu, Kali, Mint, Pop!_OS |
| **AppImage** | `build-appimage.sh` | Any Linux (portable, no install) |
| **Arch (PKGBUILD)** | `PKGBUILD` | Arch Linux, Manjaro, EndeavourOS |
| **Flatpak** | `com.aurora.Music.json` | Any Linux (sandboxed) |
| **RPM (.spec)** | `aurora-music.spec` | Fedora, openSUSE, RHEL, CentOS |

## Quick Build

### Debian/Kali/Ubuntu
```bash
bash linux-packages/build-debian.sh
# Output: packages/aurora-music_21.1.0_all.deb
sudo apt install ./packages/aurora-music_21.1.0_all.deb
```

### AppImage (portable, x86_64/aarch64)
```bash
# appimagetool must be trusted: local copy OR checksum-verified download.
# Without one of these the script fails instead of running unverified code.
APPIMAGETOOL=/path/to/appimagetool bash linux-packages/build-appimage.sh
# or: APPIMAGETOOL_SHA256=<sha256> bash linux-packages/build-appimage.sh
# Output: /tmp/aurora-appimage-build/aurora-music-21.1.0-x86_64.AppImage
# ffmpeg is NOT bundled by default (AURORA_BUNDLE_FFMPEG=1 copies system
# ffmpeg in); Browse downloads need ffmpeg on the host otherwise.
```

### Arch Linux
```bash
cd linux-packages
makepkg -si   # fetches the v21.1.0 GitHub tarball; tag must exist.
              # Replace sha256sums SKIP (makepkg -g) before AUR submission.
```

### Flatpak
```bash
flatpak-builder --force-clean build-dir linux-packages/com.aurora.Music.json
flatpak-builder --run build-dir linux-packages/com.aurora.Music.json aurora-music
# Sandbox: xdg-music + xdg-download only (no --filesystem=home).
# PySide6/deps pip-installed at build time (not Flathub-ready yet);
# ffmpeg not in runtime, so Browse conversion fails honestly in sandbox.
```

### Fedora/RPM
```bash
mkdir -p ~/rpmbuild/SOURCES
cp aurora-player/aurora_player.py aurora-player/icon-256.png \
   aurora-player/icon-512.png linux-packages/com.aurora.Music.desktop \
   ~/rpmbuild/SOURCES/
rpmbuild -ba linux-packages/aurora-music.spec
```

## Dependencies (all formats)
- Python 3.10+
- PySide6 (Qt 6.5+ runs; Qt 6.8+ for live QAudioBufferOutput spectrum)
- numpy
- mutagen
- ffmpeg
- yt-dlp (optional, for Browse downloads)

## Kernel Compatibility
- Linux kernel 5.4+ (Ubuntu 20.04+, Debian 11+, Kali 2023+)
- glibc 2.31+
- Works on x86_64, aarch64 (ARM64). Version 21.1.0 everywhere;
  single source of truth is `pyproject.toml` (test-enforced).
