"""Equal-power crossfade + gapless two-deck state helper (stdlib only).

Equal-power (cos/sin) law keeps perceived loudness constant through a
fade between uncorrelated tracks: ``gain_out**2 + gain_in**2 == 1`` at
every point, unlike a linear fade which dips ~3 dB in the middle.

Samples are PCM floats, mono or interleaved multi-channel.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Tuple

from .eq import clamp_samples

__all__ = [
    "equal_power_gains", "crossfade_curve", "crossfade_mix",
    "TwoDeckCrossfader",
]


def equal_power_gains(progress: float) -> Tuple[float, float]:
    """(outgoing, incoming) gains at *progress* 0..1 (clamped).

    Endpoints are exact: t=0 -> (1, 0), t=1 -> (0, 1);
    midpoint t=0.5 -> (sqrt(2)/2, sqrt(2)/2).
    """
    t = max(0.0, min(1.0, float(progress)))
    if t == 0.0:
        return (1.0, 0.0)
    if t == 1.0:
        return (0.0, 1.0)
    angle = t * math.pi / 2.0
    return (math.cos(angle), math.sin(angle))


def crossfade_curve(frames: int) -> List[Tuple[float, float]]:
    """Per-frame (out, in) gains for a fade of *frames* frames.

    First frame is pure outgoing, last frame pure incoming
    (a 1-frame fade is pure outgoing; use >= 2 for a real fade).
    """
    if int(frames) < 1:
        raise ValueError("frames must be >= 1")
    if frames == 1:
        return [(1.0, 0.0)]
    return [equal_power_gains(i / (frames - 1)) for i in range(int(frames))]


def crossfade_mix(outgoing: Iterable[float], incoming: Iterable[float], *,
                  channels: int = 1, clip_guard: bool = True,
                  ceiling: float = 1.0) -> List[float]:
    """Mix two buffers with an equal-power fade across their overlap.

    The shorter buffer is zero-padded, so the result is as long as the
    longer one; first frame == outgoing, last frame == incoming.
    """
    if int(channels) < 1:
        raise ValueError("channels must be >= 1")
    out_buf = [float(s) for s in outgoing]
    in_buf = [float(s) for s in incoming]
    for name, buf in (("outgoing", out_buf), ("incoming", in_buf)):
        if len(buf) % channels:
            raise ValueError(f"{name} length not divisible by channels={channels}")
    frames = max(len(out_buf), len(in_buf)) // channels
    if frames == 0:
        return []
    out_buf += [0.0] * (frames * channels - len(out_buf))
    in_buf += [0.0] * (frames * channels - len(in_buf))
    mixed: List[float] = []
    for frame, (g_out, g_in) in enumerate(crossfade_curve(frames)):
        base = frame * channels
        for ch in range(channels):
            mixed.append(g_out * out_buf[base + ch] + g_in * in_buf[base + ch])
    return clamp_samples(mixed, ceiling) if clip_guard else mixed


class TwoDeckCrossfader:
    """Gapless two-deck state machine: deck A <-> deck B.

    Typical use: poll :meth:`should_start` with the active track's
    remaining time; when it fires, :meth:`start` and feed both decks'
    blocks to :meth:`mix_block` until :attr:`is_fading` is False, at
    which point the incoming deck has become the active deck.
    A zero duration means a hard gapless cut (no overlap frames).
    """

    def __init__(self, duration_seconds: float = 0.0, *,
                 sample_rate: float = 44100.0, channels: int = 1,
                 clip_guard: bool = True, ceiling: float = 1.0):
        if duration_seconds < 0:
            raise ValueError("duration_seconds must be >= 0")
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if int(channels) < 1:
            raise ValueError("channels must be >= 1")
        self.duration_seconds = float(duration_seconds)
        self.sample_rate = float(sample_rate)
        self.channels = int(channels)
        self.clip_guard = clip_guard
        self.ceiling = float(ceiling)
        self.active_deck = "A"
        self._fading = False
        self._elapsed_frames = 0

    @property
    def duration_frames(self) -> int:
        return int(round(self.duration_seconds * self.sample_rate))

    @property
    def incoming_deck(self) -> str:
        return "B" if self.active_deck == "A" else "A"

    @property
    def is_fading(self) -> bool:
        return self._fading

    @property
    def progress(self) -> float:
        if not self._fading:
            return 0.0
        if self.duration_frames == 0:
            return 1.0
        # Denominator matches mix_block: last fade frame is t=1 exactly.
        return min(1.0, self._elapsed_frames / max(1, self.duration_frames - 1))

    @property
    def remaining_frames(self) -> int:
        if not self._fading:
            return 0
        return max(0, self.duration_frames - self._elapsed_frames)

    def gains(self) -> Tuple[float, float]:
        """Current (active/outgoing, incoming) gains."""
        return equal_power_gains(self.progress) if self._fading else (1.0, 0.0)

    def should_start(self, remaining_seconds: Optional[float]) -> bool:
        """True when the active track is within the fade window.

        Unknown remaining time (None) never triggers; a zero-duration
        (gapless-cut) fader triggers only once the track has ended.
        """
        if self._fading or remaining_seconds is None:
            return False
        return remaining_seconds <= self.duration_seconds

    def start(self) -> None:
        """Begin fading active -> incoming (instant swap if duration 0)."""
        if self.duration_frames == 0:
            self.active_deck = self.incoming_deck
            self._fading = False
            self._elapsed_frames = 0
        else:
            self._fading = True
            self._elapsed_frames = 0

    def cancel(self) -> None:
        """Abort a fade, staying on the outgoing deck."""
        self._fading = False
        self._elapsed_frames = 0

    def _finish(self) -> None:
        self.active_deck = self.incoming_deck
        self._fading = False
        self._elapsed_frames = 0

    def advance(self, frames: int) -> Tuple[float, float]:
        """Advance the fade by *frames*; returns gains at the new point.

        Completing the fade swaps :attr:`active_deck` to the incoming
        deck.  Advancing while idle is a no-op returning (1, 0).
        """
        if frames < 0:
            raise ValueError("frames must be >= 0")
        if not self._fading:
            return (1.0, 0.0)
        self._elapsed_frames += int(frames)
        if self._elapsed_frames >= self.duration_frames:
            self._finish()
            return (0.0, 1.0)
        return self.gains()

    def mix_block(self, outgoing: Iterable[float],
                  incoming: Iterable[float]) -> List[float]:
        """Mix one block from both decks, advancing the fade per frame.

        Blocks must have equal length.  Frames past the end of the fade
        are pure incoming; when not fading, the outgoing (active)
        block passes through unchanged.  Completing the fade swaps
        :attr:`active_deck`.
        """
        out_buf = [float(s) for s in outgoing]
        in_buf = [float(s) for s in incoming]
        if len(out_buf) != len(in_buf):
            raise ValueError("deck blocks must have equal length")
        if len(out_buf) % self.channels:
            raise ValueError("block length not divisible by channels")
        if not self._fading:
            return clamp_samples(out_buf, self.ceiling) if self.clip_guard else out_buf
        frames = len(out_buf) // self.channels
        mixed: List[float] = []
        total = self.duration_frames
        for frame in range(frames):
            # Frame i sits at (elapsed + i) / (total - 1) so the final
            # fade frame is exactly pure incoming, matching crossfade_mix.
            pos = self._elapsed_frames + frame
            t = 1.0 if total <= 1 or pos >= total - 1 else pos / (total - 1)
            g_out, g_in = equal_power_gains(t)
            base = frame * self.channels
            for ch in range(self.channels):
                mixed.append(g_out * out_buf[base + ch]
                             + g_in * in_buf[base + ch])
        self._elapsed_frames += frames
        if self._elapsed_frames >= total:
            self._finish()
        return clamp_samples(mixed, self.ceiling) if self.clip_guard else mixed
