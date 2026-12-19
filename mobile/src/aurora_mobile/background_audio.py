"""Background-audio contract + honest Android/iOS native stubs.

Contract (what the UI / PlaybackEngine drives, and what a native
backend must implement before store release):

    start(title, artist, album, duration_ms, position_ms)
    pause() / resume() / stop() / seek(position_ms)
    update_now_playing(...)          # metadata + position refresh
    on_remote_command(fn)            # lock-screen / headset commands:
                                     # play|pause|next|previous|seek|stop
    state() -> {platform, backend, native, playing, now_playing,
                capabilities, permissions, todo}

Honesty rule: ``native`` is True only when real platform calls are
being made. The Android (MediaSession) and iOS (AVAudioSession)
backends below are stubs: they probe whether a Python<->native bridge
is importable, report that separately as ``bridge_importable``, and
still return ``native=False`` with the exact remaining work in
``todo``. They never claim background playback works when it doesn't.

Platform detection (``detect_platform``), in order:
1. explicit argument, 2. ``AURORA_PLATFORM`` env, 3. Android runtime
markers (``ANDROID_ARGUMENT``/``ANDROID_PRIVATE``, set by
Briefcase/Chaquopy), 4. ``sys.platform`` (``android``/``ios`` on
CPython 3.13+ mobile builds). ``darwin`` is reported as ``macos``,
never guessed as iOS.

Permissions each platform needs are listed in ``PERMISSIONS`` and in
``mobile/README.md`` (manifest / Info.plist snippets included there).
"""
from __future__ import annotations

import os
import sys

CONTRACT_VERSION = 1
REMOTE_COMMANDS = ("play", "pause", "next", "previous", "seek", "stop")

PERMISSIONS = {
    "android": [
        {"name": "android.permission.READ_MEDIA_AUDIO", "required": True,
         "since_api": 33, "why": "read on-device music library (scoped storage)"},
        {"name": "android.permission.READ_EXTERNAL_STORAGE", "required": True,
         "max_api": 32, "why": "library access on Android 12 and below"},
        {"name": "android.permission.FOREGROUND_SERVICE", "required": True,
         "why": "keep playback alive with screen off / app backgrounded"},
        {"name": "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
         "required": True, "since_api": 34,
         "why": "mediaPlayback foreground-service type (Android 14+)"},
        {"name": "android.permission.POST_NOTIFICATIONS", "required": False,
         "since_api": 33,
         "why": "media notification with transport controls; playback "
                "still works if denied, controls just are not shown"},
        {"name": "android.permission.RECORD_AUDIO", "required": False,
         "why": "only if voice commands / STT capture are enabled; "
                "not requested for playback or file import"},
    ],
    "ios": [
        {"name": "UIBackgroundModes: audio", "required": True,
         "why": "Info.plist entry allowing background audio playback"},
        {"name": "NSAppleMusicUsageDescription", "required": False,
         "why": "only if accessing the Apple Music / media library"},
        {"name": "NSMicrophoneUsageDescription", "required": False,
         "why": "only if voice commands / STT capture are enabled"},
        {"name": "NSPhotoLibraryUsageDescription", "required": False,
         "why": "only for direct photo-library access; the system "
                "document/photo picker needs no permission"},
    ],
}


def detect_platform(explicit=None, *, sys_platform=None, environ=None) -> str:
    """Normalize to android|ios|macos|windows|linux|unknown. Never guesses iOS."""
    env = os.environ if environ is None else environ
    raw = explicit or env.get("AURORA_PLATFORM")
    if raw:
        raw = str(raw).strip().lower()
        return {"darwin": "macos", "win32": "windows"}.get(raw, raw)
    if env.get("ANDROID_ARGUMENT") or env.get("ANDROID_PRIVATE"):
        return "android"
    sp = (sys_platform or sys.platform).lower()
    return {"android": "android", "ios": "ios", "darwin": "macos",
            "win32": "windows", "linux": "linux"}.get(sp, sp or "unknown")


def _bridge_importable(module_names) -> bool:
    import importlib.util
    for name in module_names:
        try:
            if importlib.util.find_spec(name) is not None:
                return True
        except (ImportError, ValueError):
            continue  # parent package absent (e.g. rubicon on desktop)
    return False


class _StubBackend:
    """Base stub: tracks contract state, makes zero native calls."""
    name = "stub"
    platform = "unknown"
    bridge_modules: tuple = ()
    todo = "native backend not implemented"
    capabilities = {"background_playback": False, "lock_screen_controls": False,
                    "audio_focus": False, "now_playing_metadata": False}

    def __init__(self):
        self.native = False
        self.bridge_importable = _bridge_importable(self.bridge_modules)
        self.playing = False
        self.now_playing: dict = {}

    def start(self, *, title="", artist="", album="", duration_ms=0, position_ms=0):
        self.playing = True
        self.now_playing = {"title": title, "artist": artist, "album": album,
                            "duration_ms": int(duration_ms or 0),
                            "position_ms": int(position_ms or 0)}
        return self.state()

    def pause(self):
        self.playing = False
        return self.state()

    def resume(self):
        if self.now_playing:
            self.playing = True
        return self.state()

    def stop(self):
        self.playing = False
        self.now_playing = {}
        return self.state()

    def seek(self, position_ms):
        if self.now_playing:
            self.now_playing["position_ms"] = max(0, int(position_ms))
        return self.state()

    def update_now_playing(self, **fields):
        self.now_playing.update({k: v for k, v in fields.items() if v is not None})
        return self.state()

    def state(self) -> dict:
        return {"platform": self.platform, "backend": self.name,
                "contract_version": CONTRACT_VERSION,
                "native": self.native,
                "bridge_importable": self.bridge_importable,
                "playing": self.playing,
                "now_playing": dict(self.now_playing),
                "capabilities": dict(self.capabilities),
                "permissions": list(PERMISSIONS.get(self.platform, [])),
                "todo": self.todo}


class AndroidMediaSessionBackend(_StubBackend):
    name = "android-mediasession-stub"
    platform = "android"
    bridge_modules = ("jnius", "java")  # pyjnius / Chaquopy bridges
    todo = ("Implement MediaSessionCompat + mediaPlayback foreground "
            "service + MediaStyle notification + audio focus via the "
            "Briefcase Android template (Kotlin/Java) or pyjnius; "
            "declare permissions in AndroidManifest (see mobile/README.md)")


class IOSAVAudioSessionBackend(_StubBackend):
    name = "ios-avaudiosession-stub"
    platform = "ios"
    bridge_modules = ("rubicon.objc",)  # BeeWare Rubicon ObjC bridge
    todo = ("Implement AVAudioSession(.playback) + MPNowPlayingInfoCenter "
            "+ MPRemoteCommandCenter via Rubicon ObjC; add "
            "UIBackgroundModes=audio to Info.plist (see mobile/README.md)")


class DesktopStubBackend(_StubBackend):
    name = "desktop-stub"
    todo = "No mobile background-audio backend on this platform; desktop uses MPRIS/Qt"

    def __init__(self, platform):
        self.platform = platform
        super().__init__()


def make_backend(platform: str) -> _StubBackend:
    if platform == "android":
        return AndroidMediaSessionBackend()
    if platform == "ios":
        return IOSAVAudioSessionBackend()
    return DesktopStubBackend(platform)


class BackgroundAudio:
    """Facade kept API-compatible with the original stub.

    ``BackgroundAudio(platform="android").start(title="x")["playing"]``
    still works; state now also carries backend/capabilities/permissions.
    """

    def __init__(self, platform=None, *, backend=None):
        self.platform = detect_platform(platform)
        self._backend = backend if backend is not None else make_backend(self.platform)
        self._remote_handler = None

    @property
    def native(self) -> bool:
        return bool(getattr(self._backend, "native", False))

    @property
    def playing(self) -> bool:
        return bool(self._backend.playing)

    @property
    def now_playing(self) -> dict:
        return dict(self._backend.now_playing)

    # Contract methods ---------------------------------------------------
    def start(self, title="", artist="", album="", duration_ms=0, position_ms=0):
        self._backend.start(title=title, artist=artist, album=album,
                            duration_ms=duration_ms, position_ms=position_ms)
        return self.state()

    def pause(self):
        self._backend.pause()
        return self.state()

    def resume(self):
        self._backend.resume()
        return self.state()

    def stop(self):
        self._backend.stop()
        return self.state()

    def seek(self, position_ms):
        self._backend.seek(position_ms)
        return self.state()

    def update_now_playing(self, **fields):
        self._backend.update_now_playing(**fields)
        return self.state()

    def on_remote_command(self, fn):
        """Register handler(action: str, payload: dict) for lock-screen etc.

        A native backend will call ``dispatch_remote``; until then only
        explicit local dispatch (tests / UI) triggers it — no fake events.
        """
        self._remote_handler = fn
        return fn

    def dispatch_remote(self, action, **payload) -> dict:
        if action not in REMOTE_COMMANDS:
            return {**self.state(), "ok": False,
                    "error": f"unknown remote command: {action!r}"}
        if self._remote_handler is None:
            return {**self.state(), "ok": False,
                    "error": "no remote-command handler registered"}
        result = self._remote_handler(action, payload)
        return {**self.state(), "ok": True, "action": action,
                "handler_result": result}

    def state(self) -> dict:
        return self._backend.state()
