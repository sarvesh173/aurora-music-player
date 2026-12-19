"""Mobile playback state machine (UI- and native-backend-independent).

This is the contract the Toga UI drives today and the future native
decoders (Android ExoPlayer/Media3, iOS AVPlayer) must implement
against: play / pause / resume / stop / seek / queue / next / previous,
with position derived from an injectable monotonic clock so behaviour
is unit-testable headless.

Honest scope: this module does **not** decode or output audio. It owns
state, queue order, position and transitions only; ``state()`` says
``native_output=False`` until a real platform backend is registered
(see ``background_audio.py``). Nothing here fakes audible playback.

Transition rules
----------------
- ``idle``    --play/enqueue+play--> ``playing``
- ``playing`` --pause--> ``paused`` --resume/play--> ``playing``
- any state   --stop--> ``stopped`` (position reset, queue kept)
- ``playing`` --on_track_ended--> next track, or ``ended`` at queue end
  (``repeat="all"`` wraps, ``repeat="one"`` restarts the same track)
- manual ``next()`` ignores ``repeat="one"`` (standard player behaviour);
  ``previous()`` restarts the track when >3s in, else goes back a track.
- Invalid operations (e.g. pause with nothing loaded) never raise into
  the UI: they return ``state()`` with ``ok=False`` and ``last_error``.
  Programmer errors (wrong types, negative duration) raise.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

try:  # shared core when packaged / on sys.path (see app.py)
    from aurora_core.queue import PlayQueue
except Exception:  # pragma: no cover - standalone mobile bundle fallback
    @dataclass
    class PlayQueue:  # type: ignore[no-redef]
        """Minimal field-compatible fallback (items/index/shuffle/repeat)."""
        items: list = field(default_factory=list)
        index: int = -1
        shuffle: bool = False
        repeat: str = "off"

        @property
        def current(self):
            return self.items[self.index] if 0 <= self.index < len(self.items) else None

        def to_dict(self):
            return {"items": list(self.items), "index": self.index,
                    "current": self.current, "shuffle": self.shuffle,
                    "repeat": self.repeat, "length": len(self.items)}


class PlaybackState(str, Enum):
    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"
    STOPPED = "stopped"
    ENDED = "ended"


REPEAT_MODES = ("off", "all", "one")
_PREVIOUS_RESTART_THRESHOLD_MS = 3000


@dataclass(frozen=True)
class MobileTrack:
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    duration_ms: int = 0  # 0 = unknown (seek then clamps only at 0)

    def __post_init__(self):
        if not isinstance(self.path, str) or not self.path.strip():
            raise ValueError("track path must be a non-empty string")
        if isinstance(self.duration_ms, bool) or not isinstance(self.duration_ms, (int, float)):
            raise TypeError("duration_ms must be a number")
        if self.duration_ms < 0:
            raise ValueError("duration_ms must be >= 0")
        object.__setattr__(self, "duration_ms", int(self.duration_ms))
        if not self.title:
            object.__setattr__(self, "title", Path(self.path).stem)

    def to_dict(self) -> dict:
        return {"path": self.path, "title": self.title, "artist": self.artist,
                "album": self.album, "duration_ms": self.duration_ms}


def _coerce_track(item) -> MobileTrack:
    if isinstance(item, MobileTrack):
        return item
    if isinstance(item, str):
        return MobileTrack(item)
    if isinstance(item, dict):
        return MobileTrack(path=item.get("path", ""), title=item.get("title", ""),
                           artist=item.get("artist", ""), album=item.get("album", ""),
                           duration_ms=item.get("duration_ms", 0))
    # aurora_core.library.Track or any duck-typed track object
    path = getattr(item, "path", None)
    if path:
        return MobileTrack(path=str(path), title=getattr(item, "title", "") or "",
                           artist=getattr(item, "artist", "") or "",
                           album=getattr(item, "album", "") or "",
                           duration_ms=getattr(item, "duration_ms", 0) or 0)
    raise TypeError(f"cannot coerce {type(item).__name__} to MobileTrack")


class PlaybackEngine:
    """Queue + transport state machine. ``clock`` returns seconds."""

    def __init__(self, *, clock=time.monotonic, rng=None, queue=None):
        self.queue = queue if queue is not None else PlayQueue()
        self._tracks: list[MobileTrack] = []
        self._state = PlaybackState.IDLE
        self._clock = clock
        self._rng = rng or random.Random()
        self._base_position_ms = 0
        self._playing_since = None  # clock() value when current run started
        self._volume = 1.0
        self._last_error = None
        self._listeners = []

    # -- introspection -------------------------------------------------
    @property
    def status(self) -> PlaybackState:
        return self._state

    @property
    def playing(self) -> bool:
        return self._state is PlaybackState.PLAYING

    @property
    def current_track(self):
        i = self.queue.index
        return self._tracks[i] if 0 <= i < len(self._tracks) else None

    @property
    def position_ms(self) -> int:
        pos = self._base_position_ms
        if self._state is PlaybackState.PLAYING and self._playing_since is not None:
            pos += int((self._clock() - self._playing_since) * 1000)
        track = self.current_track
        if track and track.duration_ms:
            pos = min(pos, track.duration_ms)
        return max(0, pos)

    @property
    def duration_ms(self) -> int:
        track = self.current_track
        return track.duration_ms if track else 0

    @property
    def volume(self) -> float:
        return self._volume

    def add_listener(self, fn):
        """fn(state_dict) on every transition; listener errors are isolated."""
        self._listeners.append(fn)
        return fn

    def state(self, *, ok=True) -> dict:
        track = self.current_track
        return {
            "ok": ok and self._last_error is None,
            "status": self._state.value,
            "playing": self.playing,
            "native_output": False,  # no decoder wired yet; see module docstring
            "current": track.to_dict() if track else None,
            "position_ms": self.position_ms,
            "duration_ms": self.duration_ms,
            "volume": self._volume,
            "queue": self.queue.to_dict(),
            "last_error": self._last_error,
        }

    # -- internals ------------------------------------------------------
    def _sync_queue(self):
        self.queue.items = [t.path for t in self._tracks]
        if not self._tracks:
            self.queue.index = -1
        elif not 0 <= self.queue.index < len(self._tracks):
            self.queue.index = 0

    def _emit(self):
        snapshot = self.state()
        for fn in list(self._listeners):
            try:
                fn(snapshot)
            except Exception:
                pass  # a broken UI/background listener must not break transport
        return snapshot

    def _fail(self, message):
        self._last_error = message
        return self._emit()

    def _start_at(self, index, *, autoplay=True):
        self.queue.index = index
        self._base_position_ms = 0
        self._last_error = None
        if autoplay:
            self._state = PlaybackState.PLAYING
            self._playing_since = self._clock()
        else:
            self._state = PlaybackState.PAUSED
            self._playing_since = None
        return self._emit()

    def _freeze_position(self):
        self._base_position_ms = self.position_ms
        self._playing_since = None

    # -- queue management ------------------------------------------------
    def set_queue(self, items, *, start_index=0, autoplay=False):
        tracks = [_coerce_track(i) for i in items]
        if tracks and not 0 <= start_index < len(tracks):
            raise IndexError("start_index out of range")
        self._tracks = tracks
        self.queue.index = start_index if tracks else -1
        self._sync_queue()
        self._base_position_ms = 0
        self._playing_since = None
        self._last_error = None
        if not tracks:
            self._state = PlaybackState.IDLE
            return self._emit()
        if autoplay:
            return self._start_at(start_index)
        self._state = PlaybackState.PAUSED
        return self._emit()

    def enqueue(self, item, *, next_up=False):
        track = _coerce_track(item)
        if next_up and self._tracks:
            pos = self.queue.index + 1
            self._tracks.insert(pos, track)
        else:
            self._tracks.append(track)
            if self.queue.index < 0:
                self.queue.index = 0
        self._sync_queue()
        self._last_error = None
        return self._emit()

    def enqueue_many(self, items):
        for item in items:
            self.enqueue(item)
        return self.state()

    def remove_at(self, index):
        if not 0 <= index < len(self._tracks):
            return self._fail("queue index out of range")
        was_current = index == self.queue.index
        del self._tracks[index]
        if index < self.queue.index:
            self.queue.index -= 1
        self._sync_queue()
        if was_current:
            self._freeze_position()
            self._base_position_ms = 0
            if not self._tracks:
                self._state = PlaybackState.IDLE
            elif self.playing:
                self._playing_since = self._clock()
        self._last_error = None
        return self._emit()

    def clear_queue(self):
        self._tracks = []
        self.queue.index = -1
        self._sync_queue()
        self._state = PlaybackState.IDLE
        self._base_position_ms = 0
        self._playing_since = None
        self._last_error = None
        return self._emit()

    def set_repeat(self, mode):
        if mode not in REPEAT_MODES:
            raise ValueError(f"repeat must be one of {REPEAT_MODES}")
        self.queue.repeat = mode
        self._last_error = None
        return self._emit()

    def set_shuffle(self, enabled):
        self.queue.shuffle = bool(enabled)
        self._last_error = None
        return self._emit()

    def set_volume(self, volume):
        if isinstance(volume, bool) or not isinstance(volume, (int, float)):
            raise TypeError("volume must be a number")
        self._volume = min(1.0, max(0.0, float(volume)))
        self._last_error = None
        return self._emit()

    # -- transport --------------------------------------------------------
    def play(self, item=None, *, index=None):
        """Play ``item`` (replacing queue), queue ``index``, or resume."""
        if item is not None:
            return self.set_queue([item], autoplay=True)
        if index is not None:
            if not 0 <= index < len(self._tracks):
                return self._fail("queue index out of range")
            return self._start_at(index)
        if not self._tracks:
            return self._fail("nothing to play: queue is empty")
        if self._state is PlaybackState.ENDED:
            return self._start_at(self.queue.index)
        self._last_error = None
        if not self.playing:
            self._state = PlaybackState.PLAYING
            self._playing_since = self._clock()
        return self._emit()

    def resume(self):
        return self.play()

    def pause(self):
        if self._state is not PlaybackState.PLAYING:
            return self._fail(f"cannot pause from state {self._state.value}")
        self._freeze_position()
        self._state = PlaybackState.PAUSED
        self._last_error = None
        return self._emit()

    def toggle(self):
        return self.pause() if self.playing else self.play()

    def stop(self):
        self._freeze_position()
        self._base_position_ms = 0
        self._state = PlaybackState.STOPPED if self._tracks else PlaybackState.IDLE
        self._last_error = None
        return self._emit()

    def seek(self, position_ms):
        if isinstance(position_ms, bool) or not isinstance(position_ms, (int, float)):
            raise TypeError("position_ms must be a number")
        if not self._tracks:
            return self._fail("cannot seek: queue is empty")
        target = max(0, int(position_ms))
        if self.duration_ms:
            target = min(target, self.duration_ms)
        self._base_position_ms = target
        if self.playing:
            self._playing_since = self._clock()
        elif self._state is PlaybackState.ENDED and target < (self.duration_ms or target + 1):
            self._state = PlaybackState.PAUSED
        self._last_error = None
        return self._emit()

    def seek_by(self, delta_ms):
        if isinstance(delta_ms, bool) or not isinstance(delta_ms, (int, float)):
            raise TypeError("delta_ms must be a number")
        return self.seek(self.position_ms + delta_ms)

    def seek_fraction(self, fraction):
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
            raise TypeError("fraction must be a number")
        if not self.duration_ms:
            return self._fail("cannot seek by fraction: duration unknown")
        return self.seek(min(1.0, max(0.0, float(fraction))) * self.duration_ms)

    def _advance(self, *, automatic):
        """Shared next/on_track_ended logic. Returns state dict."""
        if not self._tracks:
            return self._fail("queue is empty")
        if automatic and self.queue.repeat == "one":
            return self._start_at(self.queue.index, autoplay=True)
        n = len(self._tracks)
        if self.queue.shuffle and n > 1:
            choices = [i for i in range(n) if i != self.queue.index]
            return self._start_at(self._rng.choice(choices),
                                  autoplay=self.playing or automatic)
        if self.queue.index + 1 < n:
            return self._start_at(self.queue.index + 1,
                                  autoplay=self.playing or automatic)
        if self.queue.repeat == "all":
            return self._start_at(0, autoplay=self.playing or automatic)
        # End of queue.
        self._freeze_position()
        if self.duration_ms:
            self._base_position_ms = self.duration_ms
        self._state = PlaybackState.ENDED
        self._last_error = None if automatic else "no next track"
        return self._emit()

    def next(self):
        return self._advance(automatic=False)

    def on_track_ended(self):
        """Native decoder callback: track finished naturally."""
        if self._state is not PlaybackState.PLAYING:
            return self._fail(f"track-ended ignored in state {self._state.value}")
        return self._advance(automatic=True)

    def previous(self):
        if not self._tracks:
            return self._fail("queue is empty")
        autoplay = self.playing or self._state is PlaybackState.ENDED
        if self.queue.index <= 0 or (
                self._state is not PlaybackState.ENDED
                and self.position_ms > _PREVIOUS_RESTART_THRESHOLD_MS):
            return self._start_at(max(0, self.queue.index), autoplay=autoplay)
        return self._start_at(self.queue.index - 1, autoplay=autoplay)
