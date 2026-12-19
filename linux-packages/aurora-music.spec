# Aurora Music Player — RPM spec (Fedora naming; openSUSE uses
# python3-PySide6-QtNetwork-style names — adjust Requires there).
# Version single source of truth: pyproject.toml (21.1.0); keep Version in sync.
# Build from a repo checkout:
#   mkdir -p ~/rpmbuild/SOURCES
#   cp aurora-player/aurora_player.py aurora-player/icon-256.png \
#      aurora-player/icon-512.png linux-packages/com.aurora.Music.desktop \
#      ~/rpmbuild/SOURCES/
#   rpmbuild -ba linux-packages/aurora-music.spec
Name:       aurora-music
Version:    21.1.0
Release:    1%{?dist}
Summary:    Lightweight Material 3 music player with browse, equalizer, visualizer
License:    MIT
URL:        https://github.com/sarvesh173/aurora-music-player
Source0:    aurora_player.py
Source1:    icon-256.png
Source2:    icon-512.png
Source3:    com.aurora.Music.desktop
BuildArch:  noarch
Requires:   python3 >= 3.10
Requires:   python3-pyside6-qtcore
Requires:   python3-pyside6-qtgui
Requires:   python3-pyside6-qtwidgets
Requires:   python3-pyside6-qtmultimedia
Requires:   python3-pyside6-qtsvg
Requires:   python3-pyside6-qtnetwork
Requires:   python3-mutagen
Requires:   python3-numpy
Requires:   python3-platformdirs
Recommends: ffmpeg
Recommends: yt-dlp

%description
Aurora Music Player — a fast, native Qt music player with Material Design 3
dark theme. Features: library scan, browse (iTunes search + yt-dlp download),
10-band equalizer, 6-mode visualizer, A-B loop, playlists, queue, live
hue-slider theming, agent CLI. Qt >= 6.8 enables live QAudioBufferOutput
spectrum sync; Qt 6.5-6.7 runs with the pre-computed-levels fallback.

%prep
cp %{SOURCE0} %{SOURCE1} %{SOURCE2} %{SOURCE3} .

%build
# Nothing to compile: single-file Python app, system PySide6.

%install
install -Dm644 aurora_player.py %{buildroot}/opt/aurora-music/aurora_player.py
install -Dm644 icon-256.png %{buildroot}/usr/share/icons/hicolor/256x256/apps/aurora-music.png
install -Dm644 icon-512.png %{buildroot}/usr/share/icons/hicolor/512x512/apps/aurora-music.png
install -Dm644 com.aurora.Music.desktop %{buildroot}/usr/share/applications/aurora-music.desktop
sed -i 's/^Icon=.*/Icon=aurora-music/' %{buildroot}/usr/share/applications/aurora-music.desktop
install -d %{buildroot}/usr/bin
cat > %{buildroot}/usr/bin/aurora-music << 'LAUNCHER'
#!/usr/bin/env bash
export QT_AUTO_SCREEN_SCALE_FACTOR=1
exec python3 /opt/aurora-music/aurora_player.py "$@"
LAUNCHER
chmod +x %{buildroot}/usr/bin/aurora-music

%files
/opt/aurora-music/aurora_player.py
/usr/bin/aurora-music
/usr/share/applications/aurora-music.desktop
/usr/share/icons/hicolor/256x256/apps/aurora-music.png
/usr/share/icons/hicolor/512x512/apps/aurora-music.png

%changelog
* Sun Dec 20 2026 sarvesh173 - 21.1.0-1
- Packaging cleanup: QtNetwork/mutagen/numpy/platformdirs deps, desktop+icons
