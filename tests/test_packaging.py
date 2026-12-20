"""Packaging manifests/specs parse + version consistency (audit P0-5/CI).

Stdlib only. Version single source of truth: pyproject.toml (21.1.0).
"""
import json
import re
import shutil
import subprocess
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class VersionConsistencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version = tomllib.loads(read("pyproject.toml"))["project"]["version"]

    def test_version_is_21_1_0(self):
        self.assertEqual(self.version, "21.1.0")

    def test_all_manifests_match_pyproject(self):
        v = re.escape(self.version)
        checks = {
            "linux-packages/PKGBUILD": rf"^pkgver={v}$",
            "linux-packages/aurora-music.spec": rf"^Version:\s+{v}$",
            "linux-packages/build-appimage.sh": rf'VERSION="{v}"',
            "linux-packages/com.aurora.Music.metainfo.xml": rf'version="{v}"',
            "packaging/aurora.spec": rf'VERSION = "{v}"',
            "linux-packages/README.md": v,
            "CROSS_PLATFORM.md": v,
        }
        for rel, pattern in checks.items():
            with self.subTest(file=rel):
                self.assertRegex(read(rel), re.compile(pattern, re.M))

    def test_briefcase_version_matches(self):
        data = tomllib.loads(read("pyproject.toml"))
        self.assertEqual(data["tool"]["briefcase"]["version"], self.version)


class DebTest(unittest.TestCase):
    def test_bundled_binary_no_system_pyside6_deps(self):
        # python3-pyside6.* does not exist on Debian 12 / Ubuntu <=24.04;
        # the .deb ships the PyInstaller onefile binary instead.
        script = read("packaging/build_deb.sh")
        self.assertIn("dist/aurora-music", script)
        self.assertIn("libegl1", script)
        self.assertNotIn("Depends: python3-pyside6", script)

    def test_no_root_pip_and_correct_homepage(self):
        script = read("packaging/build_deb.sh")
        self.assertNotRegex(script, r"pip3?\s+install")
        self.assertNotIn("python3-pip", script)
        self.assertIn("https://github.com/sarvesh173/aurora-music-player", script)
        self.assertIn("version drift", script)  # fails on APP_VERSION mismatch


class RpmArchTest(unittest.TestCase):
    def test_rpm_sources_files_and_deps(self):
        spec = read("linux-packages/aurora-music.spec")
        for token in ("Source0:", "Source3:", "python3-pyside6",
                      "python3-mutagen", "python3-numpy",
                      "/usr/share/applications/aurora-music.desktop",
                      "icon-512.png", "%build", "%changelog"):
            self.assertIn(token, spec)

    def test_pkgbuild_no_broken_local_source(self):
        pkg = read("linux-packages/PKGBUILD")
        self.assertNotIn("file:///opt", pkg)
        self.assertIn("archive/refs/tags/v$pkgver.tar.gz", pkg)
        self.assertIn("aurora-player/aurora_player.py", pkg)
        for dep in ("pyside6", "qt6-multimedia", "qt6-svg", "python-mutagen", "python-numpy",
                    "python-platformdirs", "ffmpeg", "yt-dlp"):
            self.assertIn(dep, pkg)


class AppImageFlatpakTest(unittest.TestCase):
    def test_appimage_verifies_tool_or_fails(self):
        script = read("linux-packages/build-appimage.sh")
        self.assertIn("APPIMAGETOOL_SHA256", script)
        self.assertIn("sha256sum -c", script)
        self.assertIn("Refusing to download and run an unverified", script)
        self.assertIn("ffmpeg NOT bundled", script)
        self.assertIn("aarch64", script)

    def test_flatpak_manifest(self):
        manifest = json.loads(read("linux-packages/com.aurora.Music.json"))
        self.assertEqual(manifest["app-id"], "com.aurora.Music")
        self.assertEqual(manifest["runtime-version"], "6.8")
        args = manifest["finish-args"]
        self.assertNotIn("--filesystem=home", args)
        self.assertIn("--filesystem=xdg-music", args)
        blob = json.dumps(manifest)
        self.assertIn("PySide6", blob)
        self.assertIn("mutagen", blob)
        self.assertIn("com.aurora.Music.metainfo.xml", blob)

    def test_metainfo_parses(self):
        root = ET.fromstring(read("linux-packages/com.aurora.Music.metainfo.xml"))
        self.assertEqual(root.findtext("id"), "com.aurora.Music")

    def test_desktop_entry(self):
        desktop = read("linux-packages/com.aurora.Music.desktop")
        self.assertIn("Exec=aurora-music", desktop)
        self.assertIn("Categories=AudioVideo;Audio;Player;", desktop)


class PyInstallerAndCiTest(unittest.TestCase):
    def test_spec_parses_and_notes_platform_icons(self):
        spec = read("packaging/aurora.spec")
        compile(spec, "aurora.spec", "exec")  # syntax only, not executed
        for token in ("aurora.ico", "aurora.icns", "AURORA_FFMPEG",
                      "SmartScreen", "notarization", "PySide6.QtNetwork",
                      "CFBundleShortVersionString"):
            self.assertIn(token, spec)

    def test_workflows_fail_on_no_artifact(self):
        for rel in (".github/workflows/build.yml", ".github/workflows/mobile.yml"):
            with self.subTest(file=rel):
                wf = read(rel)
                self.assertNotIn("if-no-files-found: warn", wf)
                self.assertIn("if-no-files-found: error", wf)
        build = read(".github/workflows/build.yml")
        self.assertIn("unittest discover", build)
        self.assertIn("no .deb produced", build)
        self.assertIn("dist/ empty", build)
        mobile = read(".github/workflows/mobile.yml")
        self.assertIn("no APK produced", mobile)
        self.assertIn("no .app produced", mobile)

    def test_requirements(self):
        base = read("requirements/base.txt")
        for dep in ("PySide6", "numpy", "mutagen", "yt-dlp", "platformdirs"):
            self.assertIn(dep, base)
        self.assertIn("mpris_server", read("requirements/linux.txt"))

    @unittest.skipUnless(shutil.which("bash"), "bash required")
    def test_shell_scripts_syntax(self):
        for rel in ("linux-packages/build-appimage.sh",
                    "linux-packages/build-debian.sh",
                    "packaging/build_deb.sh"):
            with self.subTest(file=rel):
                result = subprocess.run(["bash", "-n", str(ROOT / rel)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
