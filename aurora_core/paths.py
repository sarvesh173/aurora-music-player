"""Cross-platform paths without a hard platformdirs dependency.

Linux keeps the historical ~/.aurora-player location when it already
exists (no data loss on upgrade); fresh Linux installs use XDG.
Windows: %APPDATA%\\AuroraMusic. macOS: ~/Library/Application Support.
Android/iOS: app-private home supplied by Briefcase/Toga.
Override everything with AURORA_CONFIG_DIR (tests, portable installs).
"""
from __future__ import annotations
import os, sys
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class AppPaths:
    config_dir: Path
    cache_dir: Path
    data_dir: Path
    @property
    def settings(self): return self.config_dir / "settings.json"
    @property
    def status(self): return self.config_dir / "status.json"
    @property
    def command(self): return self.config_dir / "cmd.txt"
    @property
    def pid(self): return self.config_dir / "pid.lock"
    def ensure(self):
        for d in (self.config_dir, self.cache_dir, self.data_dir):
            d.mkdir(parents=True, exist_ok=True)
        return self

def _platformdirs():
    try:
        from platformdirs import user_cache_dir, user_config_dir, user_data_dir
        return (Path(user_config_dir("AuroraMusic", "Aurora")),
                Path(user_cache_dir("AuroraMusic", "Aurora")),
                Path(user_data_dir("AuroraMusic", "Aurora")))
    except Exception:
        return None

def app_paths(platform: str | None = None, home: Path | None = None,
              env: dict | None = None) -> AppPaths:
    env = os.environ if env is None else env
    home = Path.home() if home is None else Path(home)
    override = env.get("AURORA_CONFIG_DIR")
    if override:
        base = Path(override).expanduser()
        return AppPaths(base, base / "cache", base)
    plat = platform or sys.platform
    legacy = home / ".aurora-player"
    if plat.startswith("linux") and legacy.exists():
        return AppPaths(legacy, legacy / "cache", legacy)
    if home == Path.home() and platform is None and (pd := _platformdirs()):
        cfg, cache, data = pd
        # Desktop GUI historically kept every JSON in one dir; keep that
        # contract for status/cmd IPC compatibility.
        return AppPaths(cfg, cache, cfg)
    if plat == "win32":
        base = Path(env.get("APPDATA") or home / "AppData" / "Roaming") / "AuroraMusic"
        cache = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / "AuroraMusic" / "Cache"
        return AppPaths(base, cache, base)
    if plat == "darwin":
        base = home / "Library" / "Application Support" / "AuroraMusic"
        return AppPaths(base, home / "Library" / "Caches" / "AuroraMusic", base)
    if plat.startswith("linux"):
        cfg = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "aurora-music"
        cache = Path(env.get("XDG_CACHE_HOME") or home / ".cache") / "aurora-music"
        return AppPaths(cfg, cache, cfg)
    # Android / iOS / other: app sandbox home
    base = home / ".aurora-player"
    return AppPaths(base, base / "cache", base)

def default_music_dir(home: Path | None = None) -> Path:
    home = Path.home() if home is None else Path(home)
    for name in ("Music", "Downloads"):
        if (home / name).is_dir():
            return home / name
    return home / "Downloads"

def media_keys_backend(platform: str | None = None) -> str:
    plat = platform or sys.platform
    return {"linux": "mpris"}.get(plat, "qt-multimedia" if plat in ("win32", "darwin") else "native-mobile")

def find_tool(name: str, platform: str | None = None):
    """Locate yt-dlp/ffmpeg incl. Windows .exe and pip user dirs."""
    import shutil
    plat = platform or sys.platform
    candidates = [name + ".exe", name] if plat == "win32" else [name]
    for c in candidates:
        if p := shutil.which(c):
            return p
    home = Path.home()
    for d in (home / ".local" / "bin", home / "AppData" / "Roaming" / "Python" / "Scripts"):
        for c in candidates:
            if (d / c).exists():
                return str(d / c)
    return None
