import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import main

ROOT = Path(__file__).resolve().parent


def versions_env():
    values = {}
    for line in (ROOT / "altserver" / "versions.env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key] = value
    return values


class PatchedAltServerTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        for name, value in {
            "RESOURCE_DIRECTORY": str(self.root),
            "VERSION_JSON_PATH": str(self.root / "version.json"),
            "ALTSERVER_PATH": str(self.root / "AltServer"),
            "ANISETTE_SERVER_PATH": str(self.root / "anisette-server"),
            "NETMUXD_PATH": str(self.root / "netmuxd"),
            "ALTSTORE_PATH": str(self.root / "AltStore.ipa"),
            "NETMUXD_IS_AVAILABLE": True,
            "Netmuxd_is_on": True,
            "Version_Fetched": False,
            "ARCH": "x86_64",
        }.items():
            self.context.enter_context(patch.object(main, name, value))

    def fake_get(self, url, **kwargs):
        self.requested.append(url)
        if url.endswith("apps.json"):
            return Mock(json=Mock(return_value={"apps": [{"bundleIdentifier": "com.rileytestut.AltStore",
                                                          "versions": [{"version": "2.2.1", "downloadURL": "ipa"}]}]}))
        if "/repos/jkcoxson/netmuxd/" in url:
            return Mock(json=Mock(return_value={"tag_name": "v0.4.3", "assets": [
                {"name": "netmuxd-x86_64-unknown-linux-gnu.tar.gz", "browser_download_url": "netmuxd-url"}]}))
        if "/repos/Dadoum/Provision/" in url:
            return Mock(json=Mock(return_value={"tag_name": "2.2.0"}))
        if f"/repos/{main.SCRIPT_REPO}/" in url:
            return Mock(status_code=404)
        if url.endswith("/AltServer-x86_64"):
            return Mock(content=b"\x7fELFpatched")
        raise AssertionError(f"unexpected request {url}")

    def test_release_tag_matches_versions_env(self):
        self.assertEqual(versions_env()["RELEASE_TAG"], main.ALTSERVER_RELEASE)

    def test_patched_architectures_download_from_this_repository(self):
        self.requested = []
        with patch.object(main.requests, "get", self.fake_get):
            versions = main.FetchVersion()
        self.assertEqual(main.Altserver_URL, f"https://github.com/{main.ALTSERVER_REPO}/releases/download/"
                                             f"{main.ALTSERVER_RELEASE}/AltServer-x86_64")
        self.assertEqual(versions["AltServer"], main.ALTSERVER_RELEASE)
        self.assertFalse(any("NyaMisty" in url for url in self.requested))

    def test_other_architectures_keep_nyamisty_release(self):
        with patch.object(main, "ARCH", "armv7"):
            self.assertFalse(main.UsesPatchedAltServer())
            self.assertTrue(main.AltServerIsCurrent({"AltServer": "v0.0.5"}))

    def test_existing_v0_0_5_binary_is_replaced_on_start(self):
        Path(main.VERSION_JSON_PATH).write_text(json.dumps({
            "AltServer": "v0.0.5", "AltStore": "2.2.1", "Netmuxd": "v0.4.3", "Anisette-Server": "2.2.0", "Script": ""}))
        for path in [main.ALTSERVER_PATH, main.ANISETTE_SERVER_PATH, main.NETMUXD_PATH]:
            Path(path).write_bytes(b"\x7fELFold")
        Path(main.ALTSTORE_PATH).write_bytes(b"PKold")
        self.requested = []
        with patch.object(main.requests, "get", self.fake_get):
            main.CheckResource()
        self.assertEqual(Path(main.ALTSERVER_PATH).read_bytes(), b"\x7fELFpatched")
        self.assertEqual(json.loads(Path(main.VERSION_JSON_PATH).read_text())["AltServer"], main.ALTSERVER_RELEASE)
        # Only AltServer is downloaded again
        self.assertEqual([url for url in self.requested if not url.startswith("https://api.github.com")
                          and not url.endswith("apps.json")], [main.Altserver_URL])
        self.assertIn("Replacing AltServer v0.0.5", self.output.getvalue())

    def test_previous_patched_release_is_replaced_on_start(self):
        # r1 fixed the iOS 26.4 crash but still got HTTP 503 from Apple's sign-in servers
        self.assertNotIn(main.ALTSERVER_RELEASE, ("altserver-ldid-1.7.4-r1", "altserver-ldid-1.7.4-r2"))
        Path(main.VERSION_JSON_PATH).write_text(json.dumps({
            "AltServer": "altserver-ldid-1.7.4-r1", "AltStore": "2.2.1", "Netmuxd": "v0.4.3",
            "Anisette-Server": "2.2.0", "Script": ""}))
        for path in [main.ALTSERVER_PATH, main.ANISETTE_SERVER_PATH, main.NETMUXD_PATH]:
            Path(path).write_bytes(b"\x7fELFold")
        Path(main.ALTSTORE_PATH).write_bytes(b"PKold")
        self.requested = []
        with patch.object(main.requests, "get", self.fake_get):
            main.CheckResource()
        self.assertEqual(Path(main.ALTSERVER_PATH).read_bytes(), b"\x7fELFpatched")
        self.assertEqual(json.loads(Path(main.VERSION_JSON_PATH).read_text())["AltServer"], main.ALTSERVER_RELEASE)
        self.assertIn(f"Replacing AltServer altserver-ldid-1.7.4-r1 with {main.ALTSERVER_RELEASE}", self.output.getvalue())

    def test_current_patched_binary_is_left_alone(self):
        Path(main.VERSION_JSON_PATH).write_text(json.dumps({
            "AltServer": main.ALTSERVER_RELEASE, "AltStore": "2.2.1", "Netmuxd": "v0.4.3",
            "Anisette-Server": "2.2.0", "Script": ""}))
        for path in [main.ALTSERVER_PATH, main.ANISETTE_SERVER_PATH, main.NETMUXD_PATH]:
            Path(path).write_bytes(b"\x7fELFcurrent")
        Path(main.ALTSTORE_PATH).write_bytes(b"PKcurrent")
        with patch.object(main.requests, "get", side_effect=AssertionError("no network expected")):
            main.CheckResource()
        self.assertEqual(Path(main.ALTSERVER_PATH).read_bytes(), b"\x7fELFcurrent")


if __name__ == "__main__":
    unittest.main()
