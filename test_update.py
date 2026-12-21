import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import main


class UpdateOptionTests(unittest.TestCase):
    """The `u` option, used while the script keeps running."""

    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        versions = {"AltServer": "r1", "AltStore": "2.3", "Netmuxd": "v0.4.4", "Pairing": "altserver-pairing-v1.0.0",
                    "Loopback": "altserver-loopback-v1.0.0", "Anisette-Server": "2.2.0", "Script": ""}
        (self.root / "version.json").write_text(json.dumps(versions))
        (self.root / "AltStore.ipa").write_bytes(b"PKold")
        for name, value in {
            "VERSION_JSON_PATH": str(self.root / "version.json"),
            "ALTSTORE_PATH": str(self.root / "AltStore.ipa"),
            "ALTSERVER_PATH": str(self.root / "AltServer"),
            "NETMUXD_PATH": str(self.root / "netmuxd"),
            "NETMUXD_IS_AVAILABLE": True,
            "PAIRING_HELPER_PATH": str(self.root / "altserver-pairing"),
            "PAIRING_HELPER_IS_AVAILABLE": True,
            "Latest_Pairing_Version": "altserver-pairing-v1.0.0",
            "Pairing_Helper_URL": "https://example.invalid/altserver-pairing-x86_64-unknown-linux-musl.tar.gz",
            "LOOPBACK_HELPER_PATH": str(self.root / "altserver-loopback"),
            "LOOPBACK_HELPER_IS_AVAILABLE": True,
            "LOOPBACK_STATE_PATH": str(self.root / "wireguard-loopback.conf"),
            "Latest_Loopback_Version": "altserver-loopback-v1.0.0",
            "Loopback_Helper_URL": "https://example.invalid/altserver-loopback-x86_64-unknown-linux-musl.tar.gz",
            "Version_Fetched": True,
            "Latest_AltServer_Version": "r1",
            "Latest_AltStore_Version": "2.3.4",
            "Latest_Netmuxd_Version": "v0.4.4",
            "AltStore_URL": "https://example.invalid/2_3_4.ipa",
        }.items():
            self.context.enter_context(patch.object(main, name, value))
        self.context.enter_context(patch.object(main, "current_version_json", dict(versions), create=True))
        self.context.enter_context(patch.object(main, "getAnswer", return_value="y"))
        # The copy of main.py on GitHub is the same as this one
        script = self.root / "main.py"
        script.write_bytes(b"def main():\n    pass\n")
        self.context.enter_context(patch.object(main, "SCRIPT_PATH", str(script)))
        self.context.enter_context(patch.object(main, "FetchScript", return_value=script.read_bytes()))

    @staticmethod
    def helper_archive(name="altserver-pairing"):
        import tarfile
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            member = tarfile.TarInfo(name)
            member.size = len(b"\x7fELFhelper")
            archive.addfile(member, io.BytesIO(b"\x7fELFhelper"))
        return output.getvalue()

    def update_loopback(self):
        current = json.loads((self.root / "version.json").read_text())
        current["AltStore"] = "2.3.4"
        current["Loopback"] = "altserver-loopback-v0.9.0"
        (self.root / "version.json").write_text(json.dumps(current))
        with patch.object(main, "current_version_json", dict(current)), \
                patch.object(main.requests, "get",
                             return_value=Mock(content=self.helper_archive("altserver-loopback"))) as get:
            restarted = main.Update()
        get.assert_called_once_with("https://example.invalid/altserver-loopback-x86_64-unknown-linux-musl.tar.gz",
                                    timeout=120)
        self.assertEqual((self.root / "altserver-loopback").read_bytes(), b"\x7fELFhelper")
        self.assertEqual((self.root / "altserver-loopback").stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.stored()["Loopback"], "altserver-loopback-v1.0.0")
        return restarted

    def test_new_loopback_restarts_the_script_when_it_runs(self):
        (self.root / "wireguard-loopback.conf").write_text("keys")
        self.assertTrue(self.update_loopback())

    def test_new_loopback_needs_no_restart_before_it_is_set_up(self):
        self.assertFalse(self.update_loopback())

    def test_new_pairing_helper_is_downloaded_without_a_restart(self):
        current = json.loads((self.root / "version.json").read_text())
        current["AltStore"] = "2.3.4"
        current["Pairing"] = "altserver-pairing-v0.9.0"
        (self.root / "version.json").write_text(json.dumps(current))
        with patch.object(main, "current_version_json", dict(current)), \
                patch.object(main.requests, "get", return_value=Mock(content=self.helper_archive())) as get:
            self.assertFalse(main.Update())
        get.assert_called_once_with("https://example.invalid/altserver-pairing-x86_64-unknown-linux-musl.tar.gz",
                                    timeout=120)
        self.assertEqual((self.root / "altserver-pairing").read_bytes(), b"\x7fELFhelper")
        self.assertEqual((self.root / "altserver-pairing").stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.stored()["Pairing"], "altserver-pairing-v1.0.0")

    def stored(self):
        return json.loads((self.root / "version.json").read_text())

    def test_update_downloads_now_and_is_not_reported_again(self):
        with patch.object(main.requests, "get", return_value=Mock(content=b"PKnew")) as get:
            main.Update()
            get.assert_called_once_with("https://example.invalid/2_3_4.ipa", timeout=120)
            self.assertEqual((self.root / "AltStore.ipa").read_bytes(), b"PKnew")
            self.assertEqual(self.stored()["AltStore"], "2.3.4")

            self.output.truncate(0)
            self.assertFalse(main.CheckUpdate())
            main.Update()
        self.assertEqual(get.call_count, 1)
        self.assertIn("up to date", self.output.getvalue())
        self.assertNotIn("is updatable", self.output.getvalue())

    def test_answering_yes_twice_does_not_crash(self):
        with patch.object(main.requests, "get", return_value=Mock(content=b"PKnew")):
            main.Update()
            main.Update()

    def test_failed_download_keeps_the_old_file_and_still_reports_the_update(self):
        response = Mock(raise_for_status=Mock(side_effect=requests.HTTPError("503")))
        with patch.object(main.requests, "get", return_value=response):
            main.Update()
        self.assertEqual((self.root / "AltStore.ipa").read_bytes(), b"PKold")
        self.assertEqual(self.stored()["AltStore"], "2.3")
        self.assertIn("AltStore update failed", self.output.getvalue())
        self.assertTrue(main.CheckUpdate())

    def test_check_clears_flags_left_from_an_earlier_check(self):
        with patch.object(main, "Latest_AltStore_Version", "2.3"), patch.object(main, "AltServer_Is_Updatable", True), \
                patch.object(main, "AltStore_Is_Updatable", True):
            self.assertFalse(main.CheckUpdate())
            self.assertFalse(main.AltServer_Is_Updatable)
            self.assertFalse(main.AltStore_Is_Updatable)

    def test_replacing_a_running_program_asks_for_a_restart(self):
        with patch.object(main, "Latest_AltServer_Version", "r2"), \
                patch.object(main, "Altserver_URL", "https://example.invalid/AltServer-x86_64"), \
                patch.object(main, "Latest_AltStore_Version", "2.3"), \
                patch.object(main.requests, "get", return_value=Mock(content=b"\x7fELFnew")):
            self.assertTrue(main.Update())
        self.assertEqual((self.root / "AltServer").stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.stored()["AltServer"], "r2")
        self.assertIn("restarting to use the new version", self.output.getvalue())

    def test_new_altstore_alone_needs_no_restart(self):
        with patch.object(main.requests, "get", return_value=Mock(content=b"PKnew")):
            self.assertFalse(main.Update())
        self.assertEqual(self.stored()["AltStore"], "2.3.4")
        self.assertIn("Update done", self.output.getvalue())

    def test_u_never_asks(self):
        with patch.object(main, "getAnswer") as answer, \
                patch.object(main.requests, "get", return_value=Mock(content=b"PKnew")):
            main.Update()
        answer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
