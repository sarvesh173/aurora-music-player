"""Mobile playback state machine, background-audio contract, multimodal honesty."""
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mobile" / "src"))

from aurora_core.agent import (  # noqa: E402
    MultimodalProviders, handle_multimodal, provider_status, validate_inputs)
from aurora_mobile.app import MobilePlayer  # noqa: E402
from aurora_mobile.background_audio import (  # noqa: E402
    BackgroundAudio, detect_platform)
from aurora_mobile.playback import MobileTrack, PlaybackEngine  # noqa: E402


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def track(name, duration_ms=180_000):
    return MobileTrack(f"/music/{name}.mp3", title=name, duration_ms=duration_ms)


class PlaybackEngineTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.engine = PlaybackEngine(clock=self.clock, rng=random.Random(7))

    def test_play_pause_resume_position(self):
        state = self.engine.set_queue([track("a"), track("b")], autoplay=True)
        self.assertEqual(state["status"], "playing")
        self.assertFalse(state["native_output"])  # honest: no decoder wired
        self.clock.advance(10)
        self.assertEqual(self.engine.position_ms, 10_000)
        self.engine.pause()
        self.clock.advance(60)
        self.assertEqual(self.engine.position_ms, 10_000)  # frozen while paused
        self.engine.resume()
        self.clock.advance(5)
        self.assertEqual(self.engine.position_ms, 15_000)
        self.assertEqual(self.engine.toggle()["status"], "paused")
        self.assertEqual(self.engine.toggle()["status"], "playing")

    def test_seek_clamps_and_fraction(self):
        self.engine.set_queue([track("a", 60_000)], autoplay=True)
        self.assertEqual(self.engine.seek(999_999)["position_ms"], 60_000)
        self.assertEqual(self.engine.seek(-5)["position_ms"], 0)
        self.assertEqual(self.engine.seek_fraction(0.5)["position_ms"], 30_000)
        self.assertEqual(self.engine.seek_by(10_000)["position_ms"], 40_000)
        with self.assertRaises(TypeError):
            self.engine.seek("soon")

    def test_seek_unknown_duration(self):
        self.engine.set_queue([MobileTrack("/music/x.mp3")], autoplay=True)
        self.assertFalse(self.engine.seek_fraction(0.5)["ok"])
        self.assertEqual(self.engine.seek(123_456)["position_ms"], 123_456)

    def test_queue_next_previous_and_end(self):
        self.engine.set_queue([track("a"), track("b")], autoplay=True)
        self.assertEqual(self.engine.next()["current"]["title"], "b")
        ended = self.engine.next()  # manual next past end, repeat off
        self.assertEqual(ended["status"], "ended")
        self.assertFalse(ended["ok"])
        self.assertEqual(self.engine.previous()["current"]["title"], "a")
        self.assertEqual(self.engine.play(index=1)["current"]["title"], "b")
        self.assertFalse(self.engine.play(index=9)["ok"])

    def test_previous_restarts_after_threshold(self):
        self.engine.set_queue([track("a"), track("b")], start_index=1, autoplay=True)
        self.clock.advance(10)
        state = self.engine.previous()  # >3s in: restart b, don't go to a
        self.assertEqual((state["current"]["title"], state["position_ms"]), ("b", 0))
        state = self.engine.previous()  # at start: now go back
        self.assertEqual(state["current"]["title"], "a")

    def test_repeat_one_and_all_on_track_ended(self):
        self.engine.set_queue([track("a"), track("b")], autoplay=True)
        self.engine.set_repeat("one")
        self.assertEqual(self.engine.on_track_ended()["current"]["title"], "a")
        # Manual next ignores repeat-one.
        self.assertEqual(self.engine.next()["current"]["title"], "b")
        self.engine.set_repeat("all")
        self.assertEqual(self.engine.on_track_ended()["current"]["title"], "a")
        with self.assertRaises(ValueError):
            self.engine.set_repeat("sometimes")

    def test_ended_then_play_restarts(self):
        self.engine.set_queue([track("a", 5_000)], autoplay=True)
        self.clock.advance(6)
        state = self.engine.on_track_ended()
        self.assertEqual((state["status"], state["position_ms"]), ("ended", 5_000))
        self.assertFalse(self.engine.on_track_ended()["ok"])  # not playing anymore
        state = self.engine.play()
        self.assertEqual((state["status"], state["position_ms"]), ("playing", 0))

    def test_shuffle_next_differs_and_enqueue_remove_clear(self):
        self.engine.set_queue([track(n) for n in "abcd"], autoplay=True)
        self.engine.set_shuffle(True)
        for _ in range(5):
            before = self.engine.current_track.title
            self.assertNotEqual(self.engine.next()["current"]["title"], before)
        self.engine.set_shuffle(False)
        self.engine.enqueue(track("z"), next_up=True)
        self.assertEqual(self.engine.next()["current"]["title"], "z")
        self.engine.remove_at(0)
        self.assertNotIn("a", [Path(p).stem for p in self.engine.queue.items])
        self.assertFalse(self.engine.remove_at(99)["ok"])
        self.assertEqual(self.engine.clear_queue()["status"], "idle")
        self.assertFalse(self.engine.pause()["ok"])  # invalid op: structured, no raise
        self.assertFalse(self.engine.play()["ok"])

    def test_volume_and_listeners_and_stop(self):
        seen = []
        self.engine.add_listener(lambda s: seen.append(s["status"]))
        self.engine.add_listener(lambda s: 1 / 0)  # broken listener isolated
        self.engine.play(track("a"))
        self.assertEqual(self.engine.set_volume(2.5)["volume"], 1.0)
        self.assertEqual(self.engine.set_volume(-1)["volume"], 0.0)
        self.clock.advance(3)
        state = self.engine.stop()
        self.assertEqual((state["status"], state["position_ms"]), ("stopped", 0))
        self.assertEqual(seen[0], "playing")
        with self.assertRaises(ValueError):
            MobileTrack("")
        with self.assertRaises(ValueError):
            MobileTrack("/x.mp3", duration_ms=-1)


class BackgroundAudioTest(unittest.TestCase):
    def test_platform_detection_never_guesses_ios(self):
        self.assertEqual(detect_platform("android"), "android")
        self.assertEqual(detect_platform(sys_platform="darwin", environ={}), "macos")
        self.assertEqual(detect_platform(sys_platform="ios", environ={}), "ios")
        self.assertEqual(detect_platform(sys_platform="linux",
                                         environ={"ANDROID_PRIVATE": "/data"}), "android")
        self.assertEqual(detect_platform(environ={"AURORA_PLATFORM": "iOS"}), "ios")

    def test_android_ios_stubs_are_honest(self):
        for platform, backend in (("android", "android-mediasession-stub"),
                                  ("ios", "ios-avaudiosession-stub")):
            bg = BackgroundAudio(platform=platform)
            state = bg.start(title="x", artist="y", duration_ms=1000)
            self.assertEqual(state["backend"], backend)
            self.assertFalse(state["native"])
            self.assertFalse(state["capabilities"]["background_playback"])
            self.assertTrue(state["permissions"])
            self.assertTrue(state["playing"])
            self.assertEqual(bg.seek(500)["now_playing"]["position_ms"], 500)
            self.assertFalse(bg.pause()["playing"])
            self.assertTrue(bg.resume()["playing"])
            self.assertEqual(bg.stop()["now_playing"], {})

    def test_remote_command_dispatch(self):
        bg = BackgroundAudio(platform="android")
        self.assertFalse(bg.dispatch_remote("next")["ok"])  # no handler yet
        calls = []
        bg.on_remote_command(lambda action, payload: calls.append((action, payload)))
        self.assertTrue(bg.dispatch_remote("seek", position_ms=42)["ok"])
        self.assertEqual(calls, [("seek", {"position_ms": 42})])
        self.assertFalse(bg.dispatch_remote("explode")["ok"])


class MobilePlayerTest(unittest.TestCase):
    def test_transport_mirrors_background_and_remote(self):
        with tempfile.TemporaryDirectory() as td:
            for name in ("One.mp3", "Two.mp3"):
                Path(td, name).write_bytes(b"x")
            player = MobilePlayer(td, platform="android")
            tracks = player.refresh()
            state = player.play_queue(tracks)
            self.assertTrue(state["playing"])
            self.assertEqual(state["background_audio"]["now_playing"]["title"],
                             state["current"]["title"])
            self.assertFalse(state["background_audio"]["native"])
            self.assertEqual(player.pause()["status"], "paused")
            self.assertFalse(player.background.playing)
            # Lock-screen style remote command routes into the engine.
            result = player.background.dispatch_remote("next")
            self.assertTrue(result["ok"])
            self.assertEqual(player.state()["queue"]["index"], 1)
            self.assertEqual(player.seek(5_000)["position_ms"], 5_000)
            self.assertEqual(player.stop()["status"], "stopped")
            # Backwards-compatible single play.
            self.assertTrue(player.play(str(Path(td, "One.mp3")))["playing"])
            self.assertEqual(player.queue.current, str(Path(td, "One.mp3")))


class _FakeVision:
    def describe_image(self, path):
        return {"ok": True, "description": "album art"}


class _BoomSTT:
    def transcribe(self, path):
        raise RuntimeError("model exploded")


class MultimodalAgentTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        Path(self.root, "lofi beats.flac").write_bytes(b"x")
        Path(self.root, "cover.jpg").write_bytes(b"x")
        Path(self.root, "voice.mp3").write_bytes(b"x")

    def tearDown(self):
        self.td.cleanup()

    def test_validation_structured(self):
        self.assertEqual(handle_multimodal()["error_code"], "empty_input")
        self.assertEqual(handle_multimodal(text=123)["error_code"], "invalid_type")
        self.assertEqual(handle_multimodal(text="x" * 5000)["error_code"],
                         "text_too_long")
        self.assertEqual(handle_multimodal(image_path="notes.txt")["error_code"],
                         "unsupported_image_type")
        self.assertEqual(handle_multimodal(audio_path="/nope.mp3")["error_code"],
                         "audio_not_found")
        self.assertEqual(validate_inputs(text="lofi"), [])

    def test_search_and_image_hint_backwards_compatible(self):
        result = handle_multimodal(text="lofi", music_dir=self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["providers"]["vision"],
                         {"configured": False, "provider": None})
        hint = handle_multimodal(image_path="tum-hi-ho.jpg", music_dir=self.root)
        self.assertEqual(hint["modalities"], ["image"])
        self.assertFalse(hint["image"]["exists"])  # hint-only, flagged honestly

    def test_vision_ocr_not_configured_not_fake(self):
        result = handle_multimodal(image_path=str(self.root / "cover.jpg"),
                                   want_vision=True, want_ocr=True,
                                   music_dir=self.root)
        self.assertFalse(result["ok"])  # explicit capability unavailable
        for cap in ("vision", "ocr"):
            self.assertEqual(result[cap]["status"], "not_configured")
            self.assertIsNone(result[cap]["result"])
        missing = handle_multimodal(image_path="ghost.jpg", want_vision=True,
                                    music_dir=self.root)
        self.assertEqual(missing["vision"]["status"], "input_missing")

    def test_injected_vision_provider(self):
        providers = MultimodalProviders(vision=_FakeVision())
        self.assertTrue(provider_status(providers)["vision"]["configured"])
        result = handle_multimodal(image_path=str(self.root / "cover.jpg"),
                                   want_vision=True, providers=providers,
                                   music_dir=self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["vision"]["result"]["description"], "album art")

    def test_stt_not_configured_and_provider_error(self):
        audio = str(self.root / "voice.mp3")
        result = handle_multimodal(audio_path=audio, want_transcription=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stt"]["status"], "not_configured")
        boom = handle_multimodal(audio_path=audio, want_transcription=True,
                                 providers=MultimodalProviders(stt=_BoomSTT()))
        self.assertEqual(boom["stt"]["status"], "provider_error")
        self.assertIn("model exploded", boom["stt"]["error"])

    def test_stt_transcript_drives_search(self):
        class FakeSTT:
            def transcribe(self, path):
                return {"ok": True, "text": "lofi"}
        result = handle_multimodal(audio_path=str(self.root / "voice.mp3"),
                                   want_transcription=True,
                                   providers=MultimodalProviders(stt=FakeSTT()),
                                   music_dir=self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["intent"], "search")
        self.assertEqual(len(result["results"]), 1)


if __name__ == "__main__":
    unittest.main()
