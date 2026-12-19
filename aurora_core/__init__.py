"""Aurora shared core: stdlib-only, usable on desktop, mobile and MCP."""
from .paths import AppPaths, app_paths, default_music_dir
from .library import Track, scan_library, search_tracks
from .queue import PlayQueue
from .agent import handle_multimodal

__all__ = ["AppPaths", "app_paths", "default_music_dir", "Track",
           "scan_library", "search_tracks", "PlayQueue", "handle_multimodal"]
__version__ = "21.1.0"
