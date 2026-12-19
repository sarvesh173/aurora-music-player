"""Real 10-band parametric EQ: pure-Python RBJ biquad peaking filters.

Stdlib-only so the same DSP core runs on desktop, mobile and MCP.
Samples are PCM floats (nominally -1.0..1.0), mono by default or
interleaved multi-channel (``channels=2`` for L/R/L/R...).

Each band is an RBJ Audio-EQ-Cookbook peaking biquad.  ``Equalizer``
keeps per-channel filter state, so audio can be fed block-by-block
(streaming) and get bit-identical results to one whole-buffer call.
"""
from __future__ import annotations

import cmath
import math
from typing import Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "BAND_FREQUENCIES", "PRESETS", "MIN_GAIN_DB", "MAX_GAIN_DB",
    "BiquadPeaking", "Equalizer", "get_preset", "preset_names",
    "clamp_gain_db", "clamp_samples", "soft_clip_sample",
]

#: Standard 10-band octave centres (Hz).
BAND_FREQUENCIES: Tuple[float, ...] = (
    31.0, 62.0, 125.0, 250.0, 500.0,
    1000.0, 2000.0, 4000.0, 8000.0, 16000.0,
)
MIN_GAIN_DB = -12.0
MAX_GAIN_DB = 12.0
_DEFAULT_Q = 1.414  # ~1 octave bandwidth, matches octave-spaced bands

#: Preset gains in dB, one per band in BAND_FREQUENCIES order.
PRESETS = {
    "flat":       (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "bass_boost": (9, 8, 6, 4, 2, 0, 0, 0, 0, 0),
    "treble_boost": (0, 0, 0, 0, 0, 1, 3, 5, 7, 8),
    "vocal":      (-3, -2, 0, 2, 4, 5, 4, 3, 1, 0),
    "rock":       (6, 5, 3, 1, -1, 0, 2, 4, 5, 6),
    "pop":        (3, 4, 3, 1, 0, 1, 2, 3, 2, 1),
    "jazz":       (4, 3, 2, 1, 0, 0, 1, 2, 3, 4),
    "classical":  (3, 2, 1, 0, 0, 0, 0, 1, 2, 3),
    "electronic": (8, 7, 4, 1, -2, 0, 2, 4, 6, 7),
    "lofi":       (5, 4, 2, 0, -1, -2, -3, -5, -7, -9),
    "loudness":   (7, 5, 3, 1, 0, 0, 1, 3, 5, 6),
}


def clamp_gain_db(gain_db: float) -> float:
    gain = float(gain_db)
    if not math.isfinite(gain):
        raise ValueError(f"gain must be finite, got {gain_db!r}")
    return max(MIN_GAIN_DB, min(MAX_GAIN_DB, gain))


def preset_names() -> List[str]:
    return sorted(PRESETS)


def get_preset(name: str) -> Tuple[float, ...]:
    """Return the 10 gains (dB) for *name* (case/space/hyphen tolerant)."""
    key = str(name).strip().lower().replace(" ", "_").replace("-", "_")
    try:
        return tuple(float(g) for g in PRESETS[key])
    except KeyError:
        raise ValueError(
            f"unknown EQ preset {name!r}; choose from {preset_names()}") from None


def soft_clip_sample(sample: float, ceiling: float = 1.0) -> float:
    """Smooth tanh limiter: never exceeds +/-ceiling, gentle near 0."""
    if ceiling <= 0:
        raise ValueError("ceiling must be positive")
    return ceiling * math.tanh(float(sample) / ceiling)


def clamp_samples(samples: Iterable[float], ceiling: float = 1.0) -> List[float]:
    """Hard clipping guard: clamp every sample to +/-ceiling."""
    if ceiling <= 0:
        raise ValueError("ceiling must be positive")
    return [max(-ceiling, min(ceiling, float(s))) for s in samples]


class BiquadPeaking:
    """One RBJ peaking biquad with its own delay-line state."""

    def __init__(self, sample_rate: float, frequency: float,
                 gain_db: float = 0.0, q: float = _DEFAULT_Q):
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if not 0 < frequency < sample_rate / 2:
            raise ValueError(
                f"frequency {frequency} outside (0, Nyquist={sample_rate / 2})")
        if q <= 0:
            raise ValueError("q must be positive")
        self.sample_rate = float(sample_rate)
        self.frequency = float(frequency)
        self.q = float(q)
        self.gain_db = clamp_gain_db(gain_db)
        a = 10.0 ** (self.gain_db / 40.0)
        w0 = 2.0 * math.pi * self.frequency / self.sample_rate
        alpha = math.sin(w0) / (2.0 * self.q)
        cos_w0 = math.cos(w0)
        b0, b1, b2 = 1 + alpha * a, -2 * cos_w0, 1 - alpha * a
        a0, a1, a2 = 1 + alpha / a, -2 * cos_w0, 1 - alpha / a
        # Normalise by a0: y = b0*x + b1*x1 + b2*x2 - a1*y1 - a2*y2
        self.b0, self.b1, self.b2 = b0 / a0, b1 / a0, b2 / a0
        self.a1, self.a2 = a1 / a0, a2 / a0
        self.reset()

    def reset(self) -> None:
        self._x1 = self._x2 = self._y1 = self._y2 = 0.0

    def process_sample(self, sample: float) -> float:
        x = float(sample)
        y = (self.b0 * x + self.b1 * self._x1 + self.b2 * self._x2
             - self.a1 * self._y1 - self.a2 * self._y2)
        self._x2, self._x1 = self._x1, x
        self._y2, self._y1 = self._y1, y
        return y

    def process(self, samples: Iterable[float]) -> List[float]:
        return [self.process_sample(s) for s in samples]

    def response_db(self, frequency: float) -> float:
        """Magnitude response (dB) of this band at *frequency* Hz."""
        if not 0 < frequency < self.sample_rate / 2:
            raise ValueError("frequency outside (0, Nyquist)")
        z_inv = cmath.exp(-2j * math.pi * frequency / self.sample_rate)
        num = self.b0 + self.b1 * z_inv + self.b2 * z_inv ** 2
        den = 1.0 + self.a1 * z_inv + self.a2 * z_inv ** 2
        return 20.0 * math.log10(abs(num / den))


class Equalizer:
    """10-band EQ over PCM float samples (mono or interleaved channels).

    >>> eq = Equalizer(44100, preset="bass_boost")
    >>> out = eq.process([0.1, -0.1, 0.05])          # mono
    >>> stereo = Equalizer(44100, channels=2).process([0.1, 0.1] * 100)

    ``limiter`` is the clipping guard applied after the cascade:
    ``"hard"`` (default, clamp to +/-ceiling), ``"soft"`` (tanh) or
    ``None`` (raw, may exceed 1.0).  ``preamp_db`` lets callers add
    headroom before the bands (e.g. -6 dB with a +6 dB boost).
    """

    def __init__(self, sample_rate: float = 44100.0,
                 gains_db: Optional[Sequence[float]] = None, *,
                 preset: Optional[str] = None, channels: int = 1,
                 q: float = _DEFAULT_Q, preamp_db: float = 0.0,
                 limiter: Optional[str] = "hard", ceiling: float = 1.0):
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if int(channels) < 1:
            raise ValueError("channels must be >= 1")
        if limiter not in ("hard", "soft", None):
            raise ValueError('limiter must be "hard", "soft" or None')
        if ceiling <= 0:
            raise ValueError("ceiling must be positive")
        if gains_db is not None and preset is not None:
            raise ValueError("pass gains_db or preset, not both")
        self.sample_rate = float(sample_rate)
        self.channels = int(channels)
        self.q = float(q)
        self.limiter = limiter
        self.ceiling = float(ceiling)
        self._preamp = 10.0 ** (float(preamp_db) / 20.0)
        self._gains: Tuple[float, ...] = (0.0,) * len(BAND_FREQUENCIES)
        self._filters: List[List[BiquadPeaking]] = []
        self.set_gains(get_preset(preset) if preset is not None
                       else (gains_db if gains_db is not None else self._gains))

    # -- configuration -------------------------------------------------
    @property
    def gains_db(self) -> Tuple[float, ...]:
        return self._gains

    def set_gains(self, gains_db: Sequence[float]) -> None:
        gains = tuple(clamp_gain_db(g) for g in gains_db)
        if len(gains) != len(BAND_FREQUENCIES):
            raise ValueError(
                f"expected {len(BAND_FREQUENCIES)} band gains, got {len(gains)}")
        self._gains = gains
        # Bands at/above Nyquist (e.g. 16 kHz at 22.05 kHz rate) are
        # skipped rather than crashing low-rate playback.
        self._filters = [[
            BiquadPeaking(self.sample_rate, freq, gain, self.q)
            for freq, gain in zip(BAND_FREQUENCIES, gains)
            if freq < self.sample_rate / 2
        ] for _ in range(self.channels)]

    def set_preset(self, name: str) -> None:
        self.set_gains(get_preset(name))

    def set_band_gain(self, band: int, gain_db: float) -> None:
        gains = list(self._gains)
        gains[band] = clamp_gain_db(gain_db)  # IndexError if out of range
        self.set_gains(gains)

    def reset(self) -> None:
        for channel in self._filters:
            for band in channel:
                band.reset()

    def response_db(self, frequency: float) -> float:
        """Total cascade magnitude response (dB) at *frequency* Hz."""
        if not self._filters or not self._filters[0]:
            return 0.0
        return sum(band.response_db(frequency) for band in self._filters[0])

    # -- processing ----------------------------------------------------
    def process(self, samples: Iterable[float]) -> List[float]:
        data = [float(s) for s in samples]
        if len(data) % self.channels:
            raise ValueError(
                f"sample count {len(data)} not divisible by channels={self.channels}")
        out: List[float] = []
        for i, sample in enumerate(data):
            value = sample * self._preamp
            for band in self._filters[i % self.channels]:
                value = band.process_sample(value)
            if self.limiter == "hard":
                value = max(-self.ceiling, min(self.ceiling, value))
            elif self.limiter == "soft":
                value = soft_clip_sample(value, self.ceiling)
            out.append(value)
        return out

    __call__ = process
