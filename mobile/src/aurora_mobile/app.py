"""Aurora Mobile — shared-core Toga app for Android and iOS.

Honest scope: library scan/search, the playback state machine
(``playback.PlaybackEngine``: play/pause/seek/queue/next/prev), online
search and the multi-modality agent run today from aurora_core. Native
audio output + background playback (Android MediaSession / iOS
AVAudioSession + Now Playing) are still stubs reporting
``native=False`` — see ``background_audio.py`` and ``mobile/README.md``
for the contract, permissions and import notes. No audible playback
is claimed until a native decoder backend is registered.
"""
from __future__ import annotations
import sys
from pathlib import Path
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
except Exception:
    pass  # packaged app: aurora_core is already on sys.path

from aurora_core.agent import handle_multimodal
from aurora_core.library import scan_library, search_tracks
from aurora_core.paths import default_music_dir
try:
    from .background_audio import BackgroundAudio
    from .playback import PlaybackEngine
except ImportError:  # direct script / tests path
    from background_audio import BackgroundAudio  # type: ignore
    from playback import PlaybackEngine  # type: ignore

class MobilePlayer:
    """UI-independent mobile player (unit-testable headless).

    Transport is delegated to PlaybackEngine; every transition is
    mirrored into the BackgroundAudio contract so a native backend
    later receives exactly the same start/pause/stop/seek calls.
    Lock-screen/headset remote commands route back into the engine.
    """
    def __init__(self, music_dir=None, *, platform=None, clock=None):
        self.music_dir = Path(music_dir) if music_dir else default_music_dir()
        self.tracks = []
        self.engine = PlaybackEngine(clock=clock) if clock else PlaybackEngine()
        self.background = BackgroundAudio(platform=platform)
        self.engine.add_listener(self._mirror_background)
        self.background.on_remote_command(self._remote_command)

    # Backwards-compatible views onto the engine.
    @property
    def queue(self):
        return self.engine.queue

    @property
    def playing(self):
        return self.engine.playing

    def _mirror_background(self, snapshot):
        current = snapshot["current"]
        if snapshot["status"] == "playing" and current:
            self.background.start(title=current["title"], artist=current["artist"],
                                  album=current["album"],
                                  duration_ms=current["duration_ms"],
                                  position_ms=snapshot["position_ms"])
        elif snapshot["status"] == "paused":
            self.background.pause()
            self.background.update_now_playing(position_ms=snapshot["position_ms"])
        elif snapshot["status"] in ("stopped", "ended", "idle"):
            self.background.stop()

    def _remote_command(self, action, payload):
        if action == "play":
            return self.resume()
        if action == "pause":
            return self.pause()
        if action == "next":
            return self.next()
        if action == "previous":
            return self.previous()
        if action == "seek":
            return self.seek(payload.get("position_ms", 0))
        if action == "stop":
            return self.stop()
        return self.state()

    def refresh(self):
        self.tracks = scan_library(self.music_dir)
        return self.tracks

    def search(self, query):
        if not self.tracks:
            self.refresh()
        return search_tracks(self.tracks, query)

    # Transport ------------------------------------------------------------
    def play(self, path=None, *, index=None):
        self.engine.play(path, index=index)
        return self.state()

    def play_queue(self, paths, *, start_index=0):
        self.engine.set_queue(list(paths), start_index=start_index, autoplay=True)
        return self.state()

    def enqueue(self, path, *, next_up=False):
        self.engine.enqueue(path, next_up=next_up)
        return self.state()

    def pause(self):
        self.engine.pause()
        return self.state()

    def resume(self):
        self.engine.resume()
        return self.state()

    def toggle(self):
        self.engine.toggle()
        return self.state()

    def stop(self):
        self.engine.stop()
        return self.state()

    def seek(self, position_ms):
        self.engine.seek(position_ms)
        self.background.seek(self.engine.position_ms)
        return self.state()

    def next(self):
        self.engine.next()
        return self.state()

    def previous(self):
        self.engine.previous()
        return self.state()

    def agent(self, text="", image_path="", audio_path="", **kwargs):
        return handle_multimodal(text=text, image_path=image_path,
                                 audio_path=audio_path,
                                 music_dir=self.music_dir, **kwargs)

    def state(self):
        playback = self.engine.state()
        return {"playing": playback["playing"], "status": playback["status"],
                "position_ms": playback["position_ms"],
                "duration_ms": playback["duration_ms"],
                "current": playback["current"],
                "queue": playback["queue"], "playback": playback,
                "library_count": len(self.tracks),
                "background_audio": self.background.state()}

def main():
    import toga
    from toga.style import Pack
    from toga.style.pack import COLUMN, ROW

    class AuroraMobile(toga.App):
        def startup(self):
            self.player = MobilePlayer()
            self.status = toga.Label("Aurora Music",
                                     style=Pack(margin=8))
            self.query = toga.TextInput(placeholder="Song search / agent command",
                                        style=Pack(flex=1, margin=8))
            self.results = toga.MultilineTextInput(readonly=True,
                                                   style=Pack(flex=1, margin=8))
            def show_state(state):
                current = state["current"]["title"] if state["current"] else "-"
                native = state["background_audio"]["native"]
                self.status.text = (f"{state['status']}: {current} "
                                    f"(native background audio: {native})")
            def safe(fn):
                def wrapped(widget=None):
                    try:
                        return fn(widget)
                    except Exception as exc:  # never crash the UI on a tap
                        self.status.text = f"Error: {exc}"
                        self.results.value = (
                            "Something went wrong. Check storage permission "
                            f"for music files, then try again.\n\n{exc}")
                return wrapped
            @safe
            def refresh(widget):
                tracks = self.player.refresh()
                self.status.text = f"{len(tracks)} tracks — {self.player.music_dir}"
                self.results.value = "\n".join(
                    f"{t.artist} - {t.title}" if t.artist else t.title
                    for t in tracks[:100]) or (
                    "No music found. Add audio files to the Music or "
                    "Downloads folder and scan again.")
            @safe
            def search(widget):
                found = self.player.search(self.query.value or "")
                self.results.value = "\n".join(t.title for t in found) or "No matches"
            @safe
            def agent(widget):
                result = self.player.agent(text=self.query.value or "")
                self.results.value = str(result)
            @safe
            def play_first(widget):
                found = self.player.search(self.query.value or "")
                if found:
                    show_state(self.player.play_queue(found))
                else:
                    self.results.value = "No matches"
            box = toga.Box(style=Pack(direction=COLUMN, margin=8))
            row = toga.Box(style=Pack(direction=ROW))
            row.add(self.query, toga.Button("Search", on_press=search),
                    toga.Button("Agent", on_press=agent))
            transport = toga.Box(style=Pack(direction=ROW))
            transport.add(
                toga.Button("Play", on_press=play_first),
                toga.Button("Pause/Resume",
                            on_press=safe(lambda w: show_state(self.player.toggle()))),
                toga.Button("Prev",
                            on_press=safe(lambda w: show_state(self.player.previous()))),
                toga.Button("Next",
                            on_press=safe(lambda w: show_state(self.player.next()))),
                toga.Button("Stop",
                            on_press=safe(lambda w: show_state(self.player.stop()))),
            )
            box.add(self.status, row, transport,
                    toga.Button("Scan library", on_press=refresh), self.results)
            self.main_window = toga.MainWindow(title=self.formal_name)
            self.main_window.content = box
            self.main_window.show()
    return AuroraMobile("Aurora Music", "com.aurora.music")

if __name__ == "__main__":
    main().main_loop()
