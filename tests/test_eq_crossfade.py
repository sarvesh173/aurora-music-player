import math, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aurora_core import Equalizer, TwoDeckCrossfader, crossfade_mix, equal_power_gains
from aurora_core.crossfade import crossfade_curve
from aurora_core.eq import (BAND_FREQUENCIES, PRESETS, BiquadPeaking,
                            clamp_samples, get_preset, soft_clip_sample)

SR = 44100

def sine(freq, seconds=0.5, amp=0.25):
    return [amp * math.sin(2 * math.pi * freq * i / SR)
            for i in range(int(SR * seconds))]

def rms(samples):
    tail = samples[len(samples) // 2:]  # skip filter transient
    return math.sqrt(sum(s * s for s in tail) / len(tail))

class EqTest(unittest.TestCase):
    def test_flat_is_identity(self):
        src = sine(440)
        out = Equalizer(SR, preset="flat").process(src)
        self.assertEqual(len(out), len(src))
        for a, b in zip(src, out):
            self.assertAlmostEqual(a, b, places=9)

    def test_bass_boost_changes_signal_and_boosts_lows(self):
        src = sine(62)  # band-2 centre
        flat = rms(Equalizer(SR).process(src))
        boosted = rms(Equalizer(SR, preset="bass_boost").process(src))
        self.assertGreater(boosted, flat * 1.8)  # +8 dB band, neighbours add
        # Same preset barely touches a high tone (relative to bass lift).
        hi_flat = rms(Equalizer(SR).process(sine(8000)))
        hi_boost = rms(Equalizer(SR, preset="bass_boost").process(sine(8000)))
        self.assertLess(hi_boost / hi_flat, boosted / flat)

    def test_cut_attenuates_and_response_matches_gain(self):
        gains = [0] * 10; gains[5] = -12  # 1 kHz
        eq = Equalizer(SR, gains)
        self.assertAlmostEqual(eq.response_db(1000), -12, delta=0.5)
        self.assertLess(rms(eq.process(sine(1000))),
                        rms(Equalizer(SR).process(sine(1000))) * 0.4)
        band = BiquadPeaking(SR, 1000, gain_db=6)
        self.assertAlmostEqual(band.response_db(1000), 6, delta=0.1)

    def test_presets_and_validation(self):
        self.assertEqual(len(BAND_FREQUENCIES), 10)
        for name, gains in PRESETS.items():
            self.assertEqual(len(gains), 10, name)
            self.assertEqual(len(get_preset(name)), 10)
        self.assertEqual(get_preset("Bass Boost"), get_preset("bass_boost"))
        with self.assertRaises(ValueError):
            get_preset("nope")
        with self.assertRaises(ValueError):
            Equalizer(SR, [1, 2, 3])
        with self.assertRaises(ValueError):
            BiquadPeaking(SR, SR)  # above Nyquist
        eq = Equalizer(SR, [99] + [0] * 9)  # clamped, not crashing
        self.assertEqual(eq.gains_db[0], 12.0)
        eq.set_preset("rock"); self.assertEqual(eq.gains_db, get_preset("rock"))
        eq.set_band_gain(0, -99); self.assertEqual(eq.gains_db[0], -12.0)

    def test_streaming_blocks_equal_whole_and_stereo_isolated(self):
        src = sine(250, 0.2)
        whole = Equalizer(SR, preset="rock").process(src)
        eq = Equalizer(SR, preset="rock")
        blocked = eq.process(src[:1000]) + eq.process(src[1000:])
        self.assertEqual(whole, blocked)
        stereo = []
        for s in sine(62, 0.2):
            stereo += [s, 0.0]
        out = Equalizer(SR, preset="bass_boost", channels=2).process(stereo)
        self.assertTrue(all(abs(v) < 1e-12 for v in out[1::2]))  # R silent
        self.assertGreater(rms(out[0::2]), rms(stereo[0::2]))
        with self.assertRaises(ValueError):
            Equalizer(SR, channels=2).process([0.1, 0.2, 0.3])

    def test_clipping_guard(self):
        loud = sine(62, amp=0.95)
        for limiter in ("hard", "soft"):
            out = Equalizer(SR, [12] * 10, limiter=limiter).process(loud)
            self.assertLessEqual(max(abs(v) for v in out), 1.0, limiter)
        raw = Equalizer(SR, [12] * 10, limiter=None).process(loud)
        self.assertGreater(max(abs(v) for v in raw), 1.0)  # guard matters
        self.assertEqual(clamp_samples([-2, 0.5, 2]), [-1.0, 0.5, 1.0])
        self.assertLessEqual(abs(soft_clip_sample(100)), 1.0)
        self.assertAlmostEqual(soft_clip_sample(0), 0.0)

class CrossfadeTest(unittest.TestCase):
    def test_equal_power_endpoints_midpoint_power(self):
        self.assertEqual(equal_power_gains(0), (1.0, 0.0))
        self.assertEqual(equal_power_gains(1), (0.0, 1.0))
        self.assertEqual(equal_power_gains(-5), (1.0, 0.0))  # clamped
        self.assertEqual(equal_power_gains(5), (0.0, 1.0))
        mid_out, mid_in = equal_power_gains(0.5)
        self.assertAlmostEqual(mid_out, math.sqrt(2) / 2)
        self.assertAlmostEqual(mid_in, math.sqrt(2) / 2)
        for i in range(101):
            g_out, g_in = equal_power_gains(i / 100)
            self.assertAlmostEqual(g_out ** 2 + g_in ** 2, 1.0, places=12)
        curve = crossfade_curve(5)
        self.assertEqual(curve[0], (1.0, 0.0)); self.assertEqual(curve[-1], (0.0, 1.0))

    def test_mix_endpoints_midpoint_and_padding(self):
        mixed = crossfade_mix([1.0] * 5, [0.0] * 5)
        self.assertEqual(mixed[0], 1.0); self.assertEqual(mixed[-1], 0.0)
        self.assertAlmostEqual(mixed[2], math.sqrt(2) / 2)
        mixed = crossfade_mix([0.0] * 5, [1.0] * 5)
        self.assertAlmostEqual(mixed[2], math.sqrt(2) / 2)
        # Unequal lengths zero-pad to the longer; stereo stays frame-aligned.
        self.assertEqual(len(crossfade_mix([0.5] * 3, [0.5] * 7)), 7)
        stereo = crossfade_mix([1, 0] * 3, [0, 1] * 3, channels=2)
        self.assertEqual(stereo[:2], [1.0, 0.0]); self.assertEqual(stereo[-2:], [0.0, 1.0])
        self.assertEqual(crossfade_mix([], []), [])

    def test_mix_clipping_guard(self):
        mixed = crossfade_mix([1.0] * 101, [1.0] * 101)
        self.assertLessEqual(max(mixed), 1.0)  # midpoint would be sqrt(2)
        raw = crossfade_mix([1.0] * 101, [1.0] * 101, clip_guard=False)
        self.assertAlmostEqual(max(raw), math.sqrt(2), places=6)

    def test_two_deck_gapless_state(self):
        xf = TwoDeckCrossfader(2.0, sample_rate=10)  # 20 frames
        self.assertEqual((xf.active_deck, xf.incoming_deck), ("A", "B"))
        self.assertFalse(xf.should_start(None))
        self.assertFalse(xf.should_start(3.0))
        self.assertTrue(xf.should_start(2.0))
        # Idle: active deck passes through.
        self.assertEqual(xf.mix_block([0.3] * 4, [0.9] * 4), [0.3] * 4)
        xf.start()
        self.assertTrue(xf.is_fading); self.assertFalse(xf.should_start(0))
        first = xf.mix_block([1.0] * 10, [0.0] * 10)
        self.assertEqual(first[0], 1.0)
        self.assertTrue(xf.is_fading)
        second = xf.mix_block([1.0] * 10, [0.0] * 10)
        self.assertEqual(second[-1], 0.0)  # pure incoming at fade end
        self.assertFalse(xf.is_fading)
        self.assertEqual(xf.active_deck, "B")  # decks swapped
        # Next fade goes back B -> A; cancel stays put.
        xf.start(); xf.advance(5)
        self.assertGreater(xf.progress, 0); self.assertLess(xf.progress, 1)
        xf.cancel(); self.assertEqual(xf.active_deck, "B")
        xf.start(); self.assertEqual(xf.advance(999), (0.0, 1.0))
        self.assertEqual(xf.active_deck, "A")

    def test_zero_duration_is_gapless_cut(self):
        xf = TwoDeckCrossfader(0.0, sample_rate=SR)
        self.assertFalse(xf.should_start(0.5))
        self.assertTrue(xf.should_start(0.0))
        xf.start()
        self.assertFalse(xf.is_fading); self.assertEqual(xf.active_deck, "B")

if __name__ == "__main__":
    unittest.main()
