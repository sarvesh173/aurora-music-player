"""Aurora Mobile — shared-core Toga app for Android and iOS.

Honest scope: library scan/search, queue, online search and the
multi-modality agent run today from aurora_core. Native background
audio (Android MediaSession / iOS AVAudioSession + Now Playing) is the
remaining platform work before store release; the UI drives a
PlayQueue and reports state so that layer can plug in without a rewrite.
"""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from aurora_core.agent import handle_multimodal
from aurora_core.library import scan_library, search_tracks
from aurora_core.paths import default_music_dir
from aurora_core.queue import PlayQueue
try:
    from .background_audio import BackgroundAudio
except ImportError:  # direct script / tests path
    from background_audio import BackgroundAudio  # type: ignore

class MobilePlayer:
    """UI-independent mobile player state (unit-testable headless)."""
    def __init__(self, music_dir=None):
        self.music_dir = Path(music_dir) if music_dir else default_music_dir()
        self.queue = PlayQueue()
        self.tracks = []
        self.playing = False
        self.background = BackgroundAudio()
    def refresh(self):
        self.tracks = scan_library(self.music_dir)
        return self.tracks
    def search(self, query):
        if not self.tracks:
            self.refresh()
        return search_tracks(self.tracks, query)
    def play(self, path):
        self.queue.items = [path]; self.queue.index = 0; self.playing = True
        self.background.start(title=str(path))
        return self.state()
    def pause(self):
        self.playing = False; self.background.pause(); return self.state()
    def next(self):
        nxt = self.queue.next(); self.playing = bool(nxt); return self.state()
    def previous(self):
        self.queue.previous(); return self.state()
    def agent(self, text="", image_path="", audio_path=""):
        return handle_multimodal(text=text, image_path=image_path,
                                 audio_path=audio_path, music_dir=self.music_dir)
    def state(self):
        return {"playing": self.playing, "queue": self.queue.to_dict(),
                "library_count": len(self.tracks), "background_audio": self.background.state()}

def main():
    import toga
    from toga.style import Pack
    from toga.style.pack import COLUMN, ROW

    class AuroraMobile(toga.App):
        def startup(self):
            self.player = MobilePlayer()
            self.status = toga.Label("Aurora Mobile — library scan karo",
                                     style=Pack(padding=8))
            self.query = toga.TextInput(placeholder="Song search / agent command",
                                        style=Pack(flex=1, padding=8))
            self.results = toga.MultilineTextInput(readonly=True,
                                                   style=Pack(flex=1, padding=8))
            def refresh(widget):
                tracks = self.player.refresh()
                self.status.text = f"{len(tracks)} tracks — {self.player.music_dir}"
                self.results.value = "\n".join(
                    f"{t.artist} - {t.title}" if t.artist else t.title
                    for t in tracks[:100])
            def search(widget):
                found = self.player.search(self.query.value)
                self.results.value = "\n".join(t.title for t in found) or "No matches"
            def agent(widget):
                result = self.player.agent(text=self.query.value)
                self.results.value = str(result)
            box = toga.Box(style=Pack(direction=COLUMN, padding=8))
            row = toga.Box(style=Pack(direction=ROW))
            row.add(self.query, toga.Button("Search", on_press=search),
                    toga.Button("Agent", on_press=agent))
            box.add(self.status, row,
                    toga.Button("Scan library", on_press=refresh), self.results)
            self.main_window = toga.MainWindow(title=self.formal_name)
            self.main_window.content = box
            self.main_window.show()
    return AuroraMobile("Aurora Music", "com.aurora.music")

if __name__ == "__main__":
    main().main_loop()
