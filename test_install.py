import io
import os
import subprocess
import tempfile
import unittest
import hashlib
import io
import plistlib
import zipfile
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import main


class QuietTestCase(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))


class InstallCommandTests(QuietTestCase):
    def test_password_quotes_and_spaces_reach_altserver_intact(self):
        manager = main.InstallationManager()
        manager.selectedDevice = main.iDevice("iPhone", "00008110-AAAA")
        manager.account = "me@icloud.com"
        manager.password = "it's a \"secret\" $HOME"
        manager.filePath = "/home/me/My Apps/Delta.ipa"
        with patch.object(main.subprocess, "run") as run:
            manager.run()
        args, kwargs = run.call_args
        self.assertEqual(args[0], [main.ALTSERVER_PATH, "-u", "00008110-AAAA", "-a", "me@icloud.com",
                                   "-p", "it's a \"secret\" $HOME", "/home/me/My Apps/Delta.ipa"])
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["cwd"], main.CURRENT_DIRECTORY)

    def test_debug_info_hides_password(self):
        manager = main.InstallationManager()
        manager.selectedDevice = main.iDevice("iPhone", "UDID")
        manager.account, manager.password, manager.filePath = "a", "hunter2", "/x.ipa"
        self.assertNotIn("hunter2", manager.getInfo())

    def test_dragged_in_path_with_quotes_and_tilde(self):
        with tempfile.TemporaryDirectory() as home:
            ipa = Path(home, "My Apps", "Delta.ipa")
            ipa.parent.mkdir()
            ipa.write_bytes(b"PK")
            manager = main.InstallationManager()
            answers = iter(["'~/My Apps/Delta.ipa' "])
            with patch.dict(os.environ, {"HOME": home}), patch.object(main, "getAnswer", lambda _: next(answers)):
                manager.selectFile()
            self.assertEqual(manager.filePath, str(ipa))

    def test_missing_file_is_rejected_before_signing_in(self):
        manager = main.InstallationManager()
        answers = iter(["/does/not/exist.ipa"])
        with patch.object(main, "getAnswer", lambda _: next(answers)):
            manager.selectFile()
        self.assertIsNone(manager.filePath)

    def test_negative_index_is_invalid(self):
        manager = main.InstallationManager()
        with patch.object(main, "getAnswer", return_value="-1"):
            manager.selectDevice([main.iDevice("a", "1"), main.iDevice("b", "2")])
        self.assertIsNone(manager.selectedDevice)


class PatchedAltStoreDownloadTests(QuietTestCase):
    def make_ipa(self):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("Payload/AltStore.app/Info.plist", plistlib.dumps({
                "CFBundleIdentifier": main.ALTSTORE_BUNDLE_ID,
                "CFBundleShortVersionString": "2.3.4",
            }))
        return content.getvalue()

    def test_downloads_release_asset_checks_digest_and_app_identity(self):
        data = self.make_ipa()
        release = Mock()
        release.json.return_value = {"assets": [{
            "name": main.ALTSTORE_PATCHED_ASSET,
            "state": "uploaded",
            "browser_download_url": "https://example.invalid/AltStore-patched.ipa",
            "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        }]}
        download = Mock(content=data)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(main, "RESOURCE_DIRECTORY", directory), \
                patch.object(main, "PATCHED_ALTSTORE_PATH", os.path.join(directory, main.ALTSTORE_PATCHED_ASSET)), \
                patch.object(main.requests, "get", side_effect=[release, download]) as get:
            path = main.DownloadPatchedAltStore()
            self.assertEqual(Path(path).read_bytes(), data)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(get.call_args_list[1].args[0], "https://example.invalid/AltStore-patched.ipa")

    def test_rejects_a_download_with_the_wrong_digest(self):
        data = self.make_ipa()
        release = Mock()
        release.json.return_value = {"assets": [{
            "name": main.ALTSTORE_PATCHED_ASSET,
            "state": "uploaded",
            "browser_download_url": "https://example.invalid/AltStore-patched.ipa",
            "digest": "sha256:" + ("0" * 64),
        }]}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(main, "RESOURCE_DIRECTORY", directory), \
                patch.object(main, "PATCHED_ALTSTORE_PATH", os.path.join(directory, main.ALTSTORE_PATCHED_ASSET)), \
                patch.object(main.requests, "get", side_effect=[release, Mock(content=data)]):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                main.DownloadPatchedAltStore()


class CompatibilityTests(QuietTestCase):
    def check(self, ios, answer="n", file_path=None, arch="armv7"):
        manager = main.InstallationManager()
        manager.selectedDevice = main.iDevice("iPhone", "UDID")
        manager.filePath = file_path or main.ALTSTORE_PATH
        prompt = Mock(return_value=answer)
        with patch.object(main, "DeviceValue", return_value=ios), patch.object(main, "getAnswer", prompt), \
                patch.object(main, "Latest_AltStore_MinOS", "14.0"), patch.object(main, "Latest_AltStore_Version", "2.2.1"), \
                patch.object(main, "ARCH", arch):
            result = manager.confirmCompatibility()
        return result, prompt.called

    def test_ios_26_4_and_later_needs_confirmation_with_v0_0_5(self):
        for ios in ["26.4", "26.4.1", "27.0"]:
            with self.subTest(ios=ios):
                self.assertEqual(self.check(ios, answer="n"), (False, True))
                self.assertEqual(self.check(ios, answer="y"), (True, True))

    def test_patched_build_installs_on_ios_26_4_and_later_without_prompt(self):
        for arch in main.PATCHED_ALTSERVER_ARCHS:
            for ios in ["26.4", "26.4.1", "27.0", "18.2"]:
                with self.subTest(arch=arch, ios=ios):
                    self.assertEqual(self.check(ios, arch=arch), (True, False))

    def test_older_ios_installs_without_prompt(self):
        for ios in ["17.5.1", "18.2", "26.3.1"]:
            with self.subTest(ios=ios):
                self.assertEqual(self.check(ios), (True, False))

    def test_altstore_minimum_ios(self):
        self.assertEqual(self.check("13.7"), (False, True))
        self.assertEqual(self.check("13.7", file_path=main.PATCHED_ALTSTORE_PATH), (False, True))
        # Your own IPA is not held to AltStore's minimum
        self.assertEqual(self.check("13.7", file_path="/tmp/app.ipa"), (True, False))

    def test_unreadable_version_skips_checks(self):
        self.assertEqual(self.check(""), (True, False))

    def test_parse_version(self):
        self.assertEqual(main.ParseVersion("26.4.1"), (26, 4, 1))
        self.assertEqual(main.ParseVersion("18.0"), (18, 0))
        self.assertEqual(main.ParseVersion("ERROR: No device"), ())


class DeviceListTests(QuietTestCase):
    def test_missing_ideviceinfo_is_reported_once(self):
        with patch.object(main.subprocess, "run", side_effect=FileNotFoundError("ideviceinfo")), \
                patch.object(main, "Ideviceinfo_missing_reported", False):
            self.assertEqual(main.DeviceValue("UDID1", False, "DeviceName"), "")
            self.assertEqual(main.DeviceValue("UDID1", False, "DeviceName"), "")
        self.assertEqual(self.output.getvalue().count("libimobiledevice-utils"), 1)

    def test_names_of_phones_on_wifi_come_through_the_connection_altserver_uses(self):
        with patch.object(main, "WifiDeviceValue", return_value="iPhone") as wifi, \
                patch.object(main.subprocess, "run") as run:
            self.assertEqual(main.DeviceValue("UDID1", True, "DeviceName"), "iPhone")
        wifi.assert_called_once_with("UDID1", "DeviceName")
        run.assert_not_called()

    def test_names_of_phones_on_usb_come_from_ideviceinfo(self):
        with patch.object(main.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "iPhone\n", "")) as run:
            self.assertEqual(main.DeviceValue("UDID1", False, "DeviceName"), "iPhone")
        self.assertEqual(run.call_args[0][0], ["ideviceinfo", "-u", "UDID1", "-k", "DeviceName"])


class ScriptUpdateTests(QuietTestCase):
    def setUp(self):
        super().setUp()
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.script = self.root / "main.py"
        self.script.write_text("def main():\n    pass\n")
        self.context.enter_context(patch.object(main, "SCRIPT_PATH", str(self.script)))
        # Which URL main.py comes from is tested in test_self_update.py
        self.context.enter_context(patch.object(main, "ScriptURL", return_value=main.SCRIPT_URL))

    def download(self, content):
        with patch.object(main.requests, "get", return_value=Mock(content=content)):
            main.DownloadScript()

    def test_error_page_does_not_replace_main_py(self):
        for content in [b"404: Not Found", b"<html>rate limited</html>", b"def main(:\n"]:
            with self.subTest(content=content):
                with self.assertRaises((SyntaxError, ValueError)):
                    self.download(content)
                self.assertEqual(self.script.read_text(), "def main():\n    pass\n")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["main.py"])

    def test_valid_script_replaces_main_py(self):
        self.download(b"def main():\n    print('new')\n")
        self.assertIn("new", self.script.read_text())

    def test_altstore_is_picked_by_bundle_id(self):
        responses = [
            Mock(json=Mock(return_value={"apps": [
                {"bundleIdentifier": "com.rileytestut.AltStore.Beta", "versions": [{"version": "beta", "downloadURL": "beta.ipa"}]},
                {"bundleIdentifier": "com.rileytestut.AltStore", "versions": [{"version": "2.2.1", "downloadURL": "2_2_1.ipa", "minOSVersion": "14.0"}]},
            ]})),
            Mock(json=Mock(return_value={"tag_name": "v0.4.3", "assets": []})),
            Mock(json=Mock(return_value={"tag_name": "2.2.0"})),
        ]
        with patch.object(main.requests, "get", side_effect=responses), patch.object(main, "ARCH", "x86_64"), \
                patch.object(main, "NETMUXD_IS_AVAILABLE", True), patch.object(main, "Netmuxd_is_on", True):
            versions = main.FetchVersion()
            self.assertEqual(main.AltStore_URL, "2_2_1.ipa")
            self.assertEqual(main.Latest_AltStore_MinOS, "14.0")
        self.assertEqual(versions["AltStore"], "2.2.1")


class BackgroundProcessTests(QuietTestCase):
    def test_daemon_runs_from_script_folder_without_terminal_input(self):
        with tempfile.TemporaryDirectory() as logs, patch.object(main, "LOG_DIRECTORY", logs), \
                patch.object(main.subprocess, "Popen") as popen:
            main.AltServerDaemon()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [main.ALTSERVER_PATH])
        self.assertEqual(kwargs["cwd"], main.CURRENT_DIRECTORY)
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)


if __name__ == "__main__":
    unittest.main()
