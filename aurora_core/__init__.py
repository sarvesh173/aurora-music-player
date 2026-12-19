"""Aurora shared core: stdlib-only, usable on desktop, mobile and MCP."""
from .paths import AppPaths, app_paths, default_music_dir
from .library import Track, scan_library, search_tracks
from .queue import PlayQueue
from .agent import handle_multimodal
from .eq import BAND_FREQUENCIES, PRESETS, BiquadPeaking, Equalizer, get_preset
from .crossfade import TwoDeckCrossfader, crossfade_mix, equal_power_gains

__all__ = ["AppPaths", "app_paths", "default_music_dir", "Track",
           "scan_library", "search_tracks", "PlayQueue", "handle_multimodal",
           "BAND_FREQUENCIES", "PRESETS", "BiquadPeaking", "Equalizer",
           "get_preset", "TwoDeckCrossfader", "crossfade_mix",
           "equal_power_gains"]
__version__ = "21.1.0"
