import pathlib, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp.aurora_mcp import call_tool
SRC = (ROOT/"aurora-player/aurora_player.py").read_text()
class P0Material(unittest.TestCase):
    def test_cookie_not_persisted_and_opt_in(self):
        self.assertIn('os.environ.get("AURORA_YT_COOKIES_STR"', SRC)
        self.assertIn('k != "yt_cookies_str"', SRC)
        self.assertIn('yt_auth_strategy",  "none"', SRC)
        self.assertIn("os.chmod(CONFIG_FILE, 0o600)", SRC)
    def test_qt_optional_audio_buffer(self):
        self.assertIn("HAS_AUDIO_BUFFER_OUTPUT", SRC)
    def test_material_expressive_tokens(self):
        for token in ("DEFAULT_M3_LIGHT","M3_SHAPE","M3_MOTION","glass_surface",
                      "state_focus_on_surface","#chip","#snackbar","border-radius:24px"):
            self.assertIn(token, SRC)
    def test_mcp_download_validation(self):
        self.assertFalse(call_tool("download_track", {"track_id": "abc"})["ok"])
    def test_deb_no_root_pip(self):
        deb = (ROOT/"packaging/build_deb.sh").read_text()
        self.assertNotIn("pip3 install", deb)
    def test_version_unified(self):
        self.assertNotIn("19.1.0", (ROOT/"INSTALL.md").read_text())
        self.assertIn('APP_VERSION = "21.1.0"', SRC)
if __name__ == "__main__":
    unittest.main()
