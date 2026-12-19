import json, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aurora_core.agent import handle_multimodal
from aurora_core.library import scan_library, search_tracks
from aurora_core.paths import app_paths, media_keys_backend
from aurora_core.queue import PlayQueue
from mcp.aurora_mcp import call_tool, handle_request
from mobile.src.aurora_mobile.app import MobilePlayer

class PathsTest(unittest.TestCase):
    def test_windows(self):
        p = app_paths("win32", home=Path("/home/u"), env={"APPDATA": "/AppData/Roaming"})
        self.assertEqual(str(p.config_dir), "/AppData/Roaming/AuroraMusic")
    def test_macos(self):
        p = app_paths("darwin", home=Path("/Users/u"), env={})
        self.assertIn("Application Support", str(p.config_dir))
    def test_linux_xdg_and_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            self.assertIn(".config", str(app_paths("linux", home=home, env={}).config_dir))
            (home / ".aurora-player").mkdir()
            self.assertEqual(app_paths("linux", home=home, env={}).config_dir,
                             home / ".aurora-player")
    def test_override_and_media_keys(self):
        self.assertEqual(str(app_paths(env={"AURORA_CONFIG_DIR": "/tmp/x"}).config_dir), "/tmp/x")
        self.assertEqual(media_keys_backend("linux"), "mpris")
        self.assertEqual(media_keys_backend("win32"), "qt-multimedia")

class LibraryQueueTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        root = Path(self.td.name)
        for name in ("Arijit - Tum Hi Ho.mp3", "lofi beats.flac", "notes.txt"):
            (root / name).write_bytes(b"x")
        (root / "sub").mkdir(); (root / "sub" / "Rock Song.ogg").write_bytes(b"x")
        self.root = root
    def tearDown(self): self.td.cleanup()
    def test_scan_search(self):
        tracks = scan_library(self.root, use_cache=False)
        self.assertEqual(len(tracks), 3)
        self.assertEqual(search_tracks(tracks, "tum hi")[0].artist, "Arijit")
        self.assertEqual(len(search_tracks(tracks, "song")), 1)
    def test_queue(self):
        q = PlayQueue(); q.add("a"); q.add("b"); q.add("c", next_up=True)
        self.assertEqual(q.items, ["a", "c", "b"])
        self.assertEqual(q.next(), "c"); self.assertEqual(q.previous(), "a")
        q.repeat = "all"; q.index = 2; self.assertEqual(q.next(), "a")
        self.assertEqual(q.remove(1), "a")
    def test_mobile_and_agent_search(self):
        player = MobilePlayer(self.root)
        self.assertEqual(len(player.refresh()), 3)
        self.assertEqual(player.play(str(self.root / "lofi beats.flac"))["playing"], True)
        result = handle_multimodal(text="lofi", music_dir=self.root)
        self.assertEqual(result["intent"], "search")
        self.assertEqual(len(result["results"]), 1)
    def test_agent_image_hint_and_bad_audio(self):
        result = handle_multimodal(image_path="tum-hi-ho.jpg", music_dir=self.root)
        self.assertEqual(result["modalities"], ["image"])
        self.assertFalse(handle_multimodal(audio_path="/nope.mp3")["ok"])

class McpTest(unittest.TestCase):
    def test_initialize_and_tools(self):
        init = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "aurora-music")
        tools = handle_request({"id": 2, "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertTrue({"now_playing", "play", "set_volume", "search_library",
                         "search_online", "download_track", "multimodal"} <= names)
    def test_call_search_and_not_running(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "Song One.mp3").write_bytes(b"x")
            os.environ["AURORA_CONFIG_DIR"] = td
            try:
                result = call_tool("search_library", {"query": "song", "music_dir": td})
                self.assertEqual(result["count"], 1)
                self.assertFalse(call_tool("play")["ok"])  # GUI not running: honest error
                resp = handle_request({"id": 3, "method": "tools/call",
                    "params": {"name": "now_playing", "arguments": {}}})
                payload = json.loads(resp["result"]["content"][0]["text"])
                self.assertEqual(payload["state"], "not-running")
            finally:
                del os.environ["AURORA_CONFIG_DIR"]

if __name__ == "__main__":
    unittest.main()

class BackgroundAudioTest(unittest.TestCase):
    def test_contract(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mobile/src/aurora_mobile"))
        from background_audio import BackgroundAudio
        bg = BackgroundAudio(platform="android")
        self.assertFalse(bg.state()["native"])
        self.assertTrue(bg.start(title="x")["playing"])
        self.assertFalse(bg.pause()["playing"])
