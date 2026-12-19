"""Background-audio bridge stub for Android / iOS.

Native layer plug-in point (store release se pehle):
- Android: MediaSession + foreground service (mediaPlayback type),
  notification controls, audio-focus handling.
- iOS: AVAudioSession (.playback), MPNowPlayingInfoCenter,
  MPRemoteCommandCenter, UIBackgroundModes=audio.

Yahan state machine hai taaki UI/core abhi se wahi contract use kare
jo native layer baad mein implement karega. Koi native call nahi hota
jab tak platform backend register na ho — imaandari se `native=False`.
"""
from __future__ import annotations
import sys

class BackgroundAudio:
    def __init__(self, platform=None):
        self.platform = platform or sys.platform
        self.native = False
        self.playing = False
        self.now_playing = {}
    def start(self, title="", artist=""):
        self.playing = True
        self.now_playing = {"title": title, "artist": artist}
        return self.state()
    def pause(self):
        self.playing = False
        return self.state()
    def stop(self):
        self.playing = False; self.now_playing = {}
        return self.state()
    def state(self):
        return {"platform": self.platform, "native": self.native,
                "playing": self.playing, "now_playing": dict(self.now_playing),
                "todo": "Android MediaSession / iOS AVAudioSession native backend"}
