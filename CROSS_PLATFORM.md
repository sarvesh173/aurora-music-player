# Aurora Cross-Platform + MCP Upgrade (v21.1.0)

Version single source of truth: `pyproject.toml` = 21.1.0. Every manifest/
spec below must match it (`tests/test_packaging.py` enforces).

## Architecture
- `aurora-player/aurora_player.py` — existing PySide6 desktop GUI (unchanged UX).
- `aurora_core/` — stdlib-only shared core: platform paths, cached library
  scan/search, queue, iTunes search, IPC client, multi-modality agent.
- `mcp/aurora_mcp.py` — MCP server (stdio JSON-RPC, zero extra deps).
- `mobile/` — BeeWare/Toga app sharing `aurora_core` (Android + iOS).
- Backward compatible: desktop IPC is still `<config>/cmd.txt` +
  `<config>/status.json`; existing Linux `~/.aurora-player` data is kept.

Config locations: Linux existing `~/.aurora-player`, fresh Linux
`$XDG_CONFIG_HOME/aurora-music`, Windows `%APPDATA%\AuroraMusic`,
macOS `~/Library/Application Support/AuroraMusic`.
Override with `AURORA_CONFIG_DIR=/path` (portable/tests).
Media keys: Linux MPRIS/D-Bus; Windows/macOS Qt Multimedia; mobile native
session layer is the remaining store-release work (see below).

## Run desktop from source
```bash
python3 -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements/linux.txt    # or windows.txt / macos.txt
# ffmpeg: apt/dnf/pacman install ffmpeg | brew install ffmpeg | winget install Gyan.FFmpeg
python aurora-player/aurora_player.py
```

## Build desktop binaries (build on the target OS; no cross-compile)
```bash
pip install -r requirements/dev.txt
pyinstaller packaging/aurora.spec --noconfirm   # dist/aurora-music/
```
CI: `.github/workflows/build.yml` runs tests, builds the .deb, and builds
ubuntu + windows + macos PyInstaller bundles; every job fails if no
artifact is produced. Windows needs `packaging/aurora.ico`, macOS needs
`packaging/aurora.icns` for real icons (spec warns + uses default icon
until they exist). No Windows installer (Inno Setup/NSIS) yet. ffmpeg is
bundled only if found at build time (`AURORA_FFMPEG`/PATH), else system
ffmpeg is required for Browse downloads; yt-dlp ships as a Python package.
Unsigned binaries will trigger SmartScreen/Gatekeeper warnings until
code-signing + macOS notarization/DMG are added — paid Apple/Microsoft
developer accounts, deliberately not done here.

## Linux, any distro
| Format | Command | Covers |
|---|---|---|
| AppImage | `APPIMAGETOOL=... bash linux-packages/build-appimage.sh` | any distro, portable |
| .deb | `bash linux-packages/build-debian.sh` | Debian/Ubuntu/Kali/Mint/Pop!_OS |
| RPM | copy sources to `~/rpmbuild/SOURCES`, then `rpmbuild -ba linux-packages/aurora-music.spec` | Fedora/openSUSE/RHEL |
| Arch | `cd linux-packages && makepkg -si` (needs v21.1.0 tag) | Arch/Manjaro/EndeavourOS |
| Flatpak | `flatpak-builder --force-clean build-dir linux-packages/com.aurora.Music.json` | any distro, sandboxed |

AppImage refuses an unverified appimagetool download (set `APPIMAGETOOL`
or `APPIMAGETOOL_SHA256`); ffmpeg not bundled unless
`AURORA_BUNDLE_FFMPEG=1`. Flatpak uses KDE runtime 6.8 + pip PySide6,
`xdg-music`/`xdg-download` only (no home access), not Flathub-ready.

## Mobile (Android + iOS)
```bash
pip install briefcase
briefcase create android && briefcase build android && briefcase run android
briefcase create iOS && briefcase build iOS && briefcase run iOS   # macOS + Xcode only
```
CI: `.github/workflows/mobile.yml` (manual dispatch).
Verified here: shared-core logic + unit tests + syntax. NOT verified:
device playback/background audio, Android signing, iOS signing/TestFlight,
store review. Native background audio (Android MediaSession, iOS
AVAudioSession/Now Playing) must be added before store release.

## MCP server
```bash
python3 mcp/aurora_mcp.py   # stdio; point any MCP client at this command
```
Tools: now_playing, play, pause, toggle, next_track, previous_track,
stop, set_volume, play_file, queue_add, queue_clear, search_library,
list_library, search_online, download_track, visualizer_state, multimodal.
Playback tools need the desktop app running (honest `ok:false` otherwise);
library/online search work offline of the GUI.

## Multi-modality agent
```python
from aurora_core.agent import handle_multimodal
handle_multimodal(text="lofi chalao")                 # text / voice transcript
handle_multimodal(image_path="album-art.jpg")         # image hint -> search
handle_multimodal(audio_path="~/Music/song.mp3")      # audio file -> play
```
All return structured JSON-able dicts. Image handling is offline
(filename/metadata hint); no cloud vision call is made.

## Optimization done
- Config JSON cached by mtime (was re-read on every MUSIC_FOLDER() call).
- Library scan: single scandir walk + 30s cache (2000 files: ~36ms cold,
  ~0.05ms cached on the dev VM) + lazy mutagen import.
- MPRIS import only on Linux; Windows PID probe no longer uses os.kill.
- IPC command write is atomic (tmp + os.replace).

## Tests
```bash
python3 -m unittest discover -s tests -v
```

## Mobile background audio (next native step)
`mobile/src/aurora_mobile/background_audio.py` state contract ready hai
(`native=False` jab tak backend na lage). Store release se pehle:
Android par MediaSession + mediaPlayback foreground service, iOS par
AVAudioSession (.playback) + Now Playing / Remote Command + `audio`
background mode add karna hai. UI/core contract badalna nahi padega.
