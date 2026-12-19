"""Aurora Mobile (Android/iOS via BeeWare Briefcase + Toga).

Headless-safe pieces (no Toga import): PlaybackEngine state machine
and the BackgroundAudio contract/stubs. See mobile/README.md for
permissions, import/storage notes and honest native status.
"""
from .background_audio import BackgroundAudio, detect_platform
from .playback import MobileTrack, PlaybackEngine, PlaybackState

__all__ = ["BackgroundAudio", "detect_platform", "MobileTrack",
           "PlaybackEngine", "PlaybackState"]
