import io, json, os, sys, tempfile, threading, time, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aurora_core import ipc
from aurora_core.library import (SearchIndex, Track, invalidate_library_cache,
                                 last_scan_stats, scan_library, search_tracks)
from aurora_core.paths import AppPaths
from aurora_core import search as online
from mcp.aurora_mcp import call_tool, handle_request


def wait_until(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class IncrementalScanTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        for name in ("Arijit - Tum Hi Ho.mp3", "lofi beats.flac"):
            (self.root / name).write_bytes(b"x" * 10)
        (self.root / "sub").mkdir()
        (self.root / "sub" / "Rock Song.ogg").write_bytes(b"x" * 10)
        invalidate_library_cache()

    def tearDown(self):
        invalidate_library_cache()
        self.td.cleanup()

    def test_ttl_cache_then_incremental_reuse(self):
        first = scan_library(self.root)
        self.assertEqual(len(first), 3)
        self.assertTrue(scan_library(self.root) is not first)
        self.assertTrue(last_scan_stats()["from_cache"])
        # Expired TTL: re-walk, but unchanged files reuse Track objects.
        again = scan_library(self.root, ttl=0)
        stats = last_scan_stats()
        self.assertEqual((stats["reused"], stats["added"],
                          stats["changed"], stats["removed"]), (3, 0, 0, 0))
        self.assertEqual({id(t) for t in again}, {id(t) for t in first})

    def test_changed_added_removed_detected_by_mtime_size(self):
        first = {t.title: t for t in scan_library(self.root)}
        changed = self.root / "lofi beats.flac"
        changed.write_bytes(b"y" * 99)                      # size change
        (self.root / "New Track.mp3").write_bytes(b"x")     # added
        (self.root / "sub" / "Rock Song.ogg").unlink()      # removed
        tracks = scan_library(self.root, ttl=0)
        stats = last_scan_stats()
        self.assertEqual((stats["reused"], stats["added"],
                          stats["changed"], stats["removed"]), (1, 1, 1, 1))
        by_title = {t.title: t for t in tracks}
        self.assertIs(by_title["Tum Hi Ho"], first["Tum Hi Ho"])
        self.assertIsNot(by_title["lofi beats"], first["lofi beats"])
        self.assertEqual(by_title["lofi beats"].size, 99)
        self.assertNotIn("Rock Song", by_title)

    def test_mtime_only_change_detected(self):
        scan_library(self.root)
        p = self.root / "lofi beats.flac"
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        scan_library(self.root, ttl=0)
        self.assertEqual(last_scan_stats()["changed"], 1)

    def test_recursive_flag_is_part_of_cache_key(self):
        self.assertEqual(len(scan_library(self.root, recursive=True)), 3)
        self.assertEqual(len(scan_library(self.root, recursive=False)), 2)
        self.assertEqual(len(scan_library(self.root, recursive=True)), 3)


def brute_force(tracks, query, limit=50):
    q = " ".join(query.lower().split())
    if not q:
        return list(tracks[:limit])
    scored = []
    for t in tracks:
        hay = " ".join(f"{t.title} {t.artist} {t.album} "
                       f"{Path(t.path).name}".lower().split())
        if all(w in hay for w in q.split()):
            scored.append((0 if hay.startswith(q) else 1, t.title.lower(), t))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [t for _, _, t in scored[:limit]]


class SearchIndexTest(unittest.TestCase):
    def setUp(self):
        names = [("Tum Hi Ho", "Arijit Singh"), ("Tum Mile", "Neeraj"),
                 ("lofi beats", ""), ("Rock Song", "Band"),
                 ("Song of Rock", "Band"), ("Hi Tum", "X"),
                 ("tum-hi-ho remix", "DJ")]
        self.tracks = [Track(f"/m/{a} - {t}.mp3", t, a) for t, a in names]

    def test_matches_brute_force(self):
        index = SearchIndex(self.tracks)
        for query in ("tum", "tum hi", "hi tum", "rock song", "song",
                      "arijit tum", "tum-hi", "zzz", "", "  TUM   HI "):
            self.assertEqual(index.search(query),
                             brute_force(self.tracks, query), query)
            self.assertEqual(search_tracks(self.tracks, query),
                             brute_force(self.tracks, query), query)

    def test_limit_and_repeat_queries(self):
        index = SearchIndex(self.tracks)
        self.assertEqual(len(index.search("tum", limit=2)), 2)
        self.assertEqual(index.search("tum", limit=0), [])
        self.assertEqual(index.search("tum"), index.search("tum"))


class OnlineSearchTest(unittest.TestCase):
    def setUp(self):
        online.search_itunes.cache_clear()
        self.calls = []

    def fake_urlopen(self, req, timeout=None):
        self.calls.append(req.full_url)
        payload = {"results": [
            {"trackId": 1, "trackName": "A", "artistName": "X"},
            {"trackId": 1, "trackName": "A dup", "artistName": "X"},
            {"trackId": 2, "trackName": "B", "artistName": "Y"},
            {"artistName": "no title"}]}
        return io.BytesIO(json.dumps(payload).encode())

    def test_normalized_cache_key_and_dedupe(self):
        with mock.patch.object(online.urllib.request, "urlopen",
                               self.fake_urlopen):
            a = online.search_itunes(" Tum  Hi ", "in")
            b = online.search_itunes("tum hi", "IN")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(a, b)
        self.assertEqual([r["title"] for r in a], ["A", "B"])

    def test_validation(self):
        for args in (("",), ("  ",), ("x", "IND"), ("x", "I1"),
                     ("x", "IN", "many"), ("x", "IN", True)):
            with self.assertRaises(ValueError, msg=str(args)):
                online.search_itunes(*args)


class IpcQueueAckTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.paths = AppPaths(base, base / "cache", base).ensure()
        patcher = mock.patch.object(ipc, "is_running", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.td.cleanup)

    def test_rapid_commands_are_queued_not_dropped(self):
        received = []
        stop = threading.Event()

        def fake_gui():
            while not stop.is_set():
                try:
                    text = self.paths.command.read_text()
                except OSError:
                    time.sleep(0.01)
                    continue
                self.paths.command.unlink(missing_ok=True)
                args, cid = ipc.parse_command_text(text)
                received.append((args, cid))
                if args == ["--pause"]:
                    ipc.write_ack(self.paths, cid)   # future-GUI ack
                time.sleep(0.05)                     # slower than sender

        gui = threading.Thread(target=fake_gui, daemon=True)
        gui.start()
        try:
            results = [ipc.send_command([cmd], self.paths)
                       for cmd in ("--play", "--pause", "--next")]
            self.assertTrue(all(r["ok"] and r["command_id"] for r in results))
            acks = [ipc.wait_for_ack(r["command_id"], self.paths, timeout=5)
                    for r in results]
        finally:
            stop.set()
            gui.join(timeout=2)
        self.assertEqual([a for a, _ in received],
                         [["--play"], ["--pause"], ["--next"]])
        self.assertEqual([cid for _, cid in received],
                         [r["command_id"] for r in results])
        self.assertEqual(acks[0]["ack"], "consumed")
        self.assertEqual(acks[1]["ack"], "acknowledged")
        self.assertTrue(all(a["consumed"] and not a["timed_out"]
                            for a in acks))
        self.assertEqual(ipc.queue_depth(self.paths), 0)

    def test_legacy_slot_is_waited_behind_not_overwritten(self):
        self.paths.command.write_text("--stop")      # legacy CLI command
        result = ipc.send_command(["--play"], self.paths)
        self.assertEqual(result["ack"], "queued")
        self.assertTrue(result["queued"])
        self.assertEqual(self.paths.command.read_text(), "--stop")
        self.paths.command.unlink()                  # GUI consumes legacy
        self.assertTrue(wait_until(
            lambda: self.paths.command.exists()
            and "--play" in self.paths.command.read_text()))
        args, cid = ipc.parse_command_text(self.paths.command.read_text())
        self.assertEqual((args, cid), (["--play"], result["command_id"]))
        self.paths.command.unlink()                  # GUI consumes ours
        ack = ipc.wait_for_ack(cid, self.paths, timeout=5)
        self.assertEqual(ack["ack"], "consumed")

    def test_overwritten_before_consumption_is_requeued(self):
        result = ipc.send_command(["--next"], self.paths)
        self.assertEqual(result["ack"], "delivered")
        # External writer clobbers cmd.txt before the GUI polls it.
        self.paths.command.write_text("--stop")
        self.assertTrue(wait_until(
            lambda: ipc.command_state(result["command_id"], self.paths)
            == "queued"))
        self.paths.command.unlink()
        self.assertTrue(wait_until(
            lambda: self.paths.command.exists()
            and "--next" in self.paths.command.read_text()))
        self.paths.command.unlink()
        self.assertEqual(ipc.wait_for_ack(
            result["command_id"], self.paths, timeout=5)["ack"], "consumed")

    def test_validation_and_not_running(self):
        for bad in ([], [""], ["--play\n--stop"], [None], "--play"):
            result = ipc.send_command(bad, self.paths)
            self.assertFalse(result["ok"], bad)
            self.assertEqual(result["ack"], "not-sent")
        self.assertEqual(ipc.queue_depth(self.paths), 0)
        with mock.patch.object(ipc, "is_running", return_value=False):
            result = ipc.send_command(["--play"], self.paths)
        self.assertFalse(result["ok"])
        self.assertEqual(result["ack"], "not-sent")

    def test_parse_command_text_legacy(self):
        self.assertEqual(ipc.parse_command_text("--play"),
                         (["--play"], None))
        self.assertEqual(
            ipc.parse_command_text("--volume\n50\n#aurora-cmd-id:abc"),
            (["--volume", "50"], "abc"))


class StaleStatusTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        base = Path(self.td.name)
        self.paths = AppPaths(base, base / "cache", base).ensure()
        self.addCleanup(self.td.cleanup)

    def write_status(self, age_sec, **fields):
        data = {"state": "playing", "title": "Old Song",
                "position_sec": 10, "duration_sec": 200,
                "updated": (datetime.now()
                            - timedelta(seconds=age_sec)).isoformat()}
        data.update(fields)
        self.paths.status.write_text(json.dumps(data))

    def test_dead_gui_status_is_stale_not_now_playing(self):
        self.write_status(age_sec=3600)
        status = ipc.read_status(self.paths)   # no pid.lock -> not running
        self.assertTrue(status["stale"])
        self.assertEqual(status["stale_reason"], "gui-not-running")
        self.assertEqual(status["state"], "not-running")
        self.assertEqual(status["reported_state"], "playing")
        self.assertGreater(status["age_sec"], 3500)

    def test_fresh_status_is_not_stale(self):
        self.write_status(age_sec=1)
        status = ipc.read_status(self.paths)
        self.assertFalse(status["stale"])
        self.assertEqual(status["state"], "playing")

    def test_running_but_overdue_playback_is_stale(self):
        self.write_status(age_sec=1000)        # 190s of track left
        with mock.patch.object(ipc, "is_running", return_value=True):
            status = ipc.read_status(self.paths)
        self.assertTrue(status["stale"])
        self.assertEqual(status["stale_reason"], "playback-overdue")
        self.assertEqual(status["state"], "playing")

    def test_running_paused_old_status_is_not_stale(self):
        self.write_status(age_sec=3600, state="paused")
        with mock.patch.object(ipc, "is_running", return_value=True):
            status = ipc.read_status(self.paths)
        self.assertFalse(status["stale"])

    def test_missing_status(self):
        status = ipc.read_status(self.paths)
        self.assertEqual(status["state"], "not-running")
        self.assertFalse(status["stale"])


class McpValidationTest(unittest.TestCase):
    def assert_invalid(self, name, args, field=None):
        result = call_tool(name, args)
        self.assertFalse(result["ok"], (name, args, result))
        self.assertIn("error", result)
        if field:
            self.assertEqual(result.get("field"), field, (name, args))
        return result

    def test_argument_validation(self):
        self.assert_invalid("nope", {}, "name")
        self.assert_invalid("play", {"bogus": 1}, "bogus")
        self.assert_invalid("play", ["not-a-dict"], "arguments")
        for bad in (101, -1, "50", 50.5, True, None):
            self.assert_invalid("set_volume", {"volume": bad}, "volume")
        self.assert_invalid("set_volume", {}, "volume")
        self.assert_invalid("play_file", {"path": "/nope/song.mp3"}, "path")
        self.assert_invalid("queue_add", {"path": "/nope/song.mp3"}, "path")
        self.assert_invalid("search_library", {"query": "  "}, "query")
        self.assert_invalid("search_library",
                            {"query": "x", "music_dir": "/nope"}, "music_dir")
        self.assert_invalid("list_library", {"limit": 0}, "limit")
        self.assert_invalid("list_library", {"limit": 501}, "limit")
        self.assert_invalid("search_online",
                            {"query": "x", "country": "IND"}, "country")
        self.assert_invalid("download_track", {"track_id": "12a"}, "track_id")
        self.assert_invalid("multimodal", {}, "text")
        with tempfile.TemporaryDirectory() as td:
            notes = Path(td, "notes.txt")
            notes.write_text("hi")
            self.assert_invalid("play_file", {"path": str(notes)}, "path")
            song = Path(td, "Song.mp3")
            song.write_bytes(b"x")
            self.assert_invalid("queue_add",
                                {"path": str(song), "next_up": "yes"},
                                "next_up")

    def test_search_library_count_returned_truncated(self):
        with tempfile.TemporaryDirectory() as td:
            for i in range(3):
                Path(td, f"Love Song {i}.mp3").write_bytes(b"x")
            result = call_tool("search_library",
                               {"query": "love", "music_dir": td, "limit": 2})
        self.assertTrue(result["ok"])
        self.assertEqual((result["count"], result["returned"],
                          result["truncated"]), (3, 2, True))

    def test_now_playing_stale_flag_and_volume_honesty(self):
        with tempfile.TemporaryDirectory() as td:
            status = {"state": "playing", "title": "Old",
                      "updated": (datetime.now()
                                  - timedelta(hours=1)).isoformat()}
            Path(td, "status.json").write_text(json.dumps(status))
            with mock.patch.dict(os.environ, {"AURORA_CONFIG_DIR": td}):
                now = call_tool("now_playing")
                vol = call_tool("set_volume", {"volume": 40})
        self.assertTrue(now["stale"])
        self.assertEqual(now["state"], "not-running")
        self.assertFalse(vol["ok"])            # GUI not running
        self.assertEqual(vol["requested_volume"], 40)
        self.assertNotIn("volume", vol)        # not claimed as applied

    def test_handle_request_validation(self):
        resp = handle_request({"id": 1, "method": "tools/call",
                               "params": "nope"})
        self.assertEqual(resp["error"]["code"], -32602)
        resp = handle_request({"id": 2, "method": "tools/call", "params": {
            "name": "set_volume", "arguments": {"volume": 999}}})
        self.assertTrue(resp["result"]["isError"])
        payload = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(payload["field"], "volume")
        tools = handle_request({"id": 3, "method": "tools/list"})
        for tool in tools["result"]["tools"]:
            self.assertFalse(
                tool["inputSchema"]["additionalProperties"], tool["name"])


if __name__ == "__main__":
    unittest.main()
