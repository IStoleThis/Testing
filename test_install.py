import io
import os
import subprocess
import tempfile
import unittest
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
            answers = iter(["n", "'~/My Apps/Delta.ipa' "])
            with patch.dict(os.environ, {"HOME": home}), patch.object(main, "getAnswer", lambda _: next(answers)):
                manager.selectFile()
            self.assertEqual(manager.filePath, str(ipa))

    def test_missing_file_is_rejected_before_signing_in(self):
        manager = main.InstallationManager()
        answers = iter(["n", "/does/not/exist.ipa"])
        with patch.object(main, "getAnswer", lambda _: next(answers)):
            manager.selectFile()
        self.assertIsNone(manager.filePath)

    def test_negative_index_is_invalid(self):
        manager = main.InstallationManager()
        with patch.object(main, "getAnswer", return_value="-1"):
            manager.selectDevice([main.iDevice("a", "1"), main.iDevice("b", "2")])
        self.assertIsNone(manager.selectedDevice)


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
        # Your own IPA is not held to AltStore's minimum
        self.assertEqual(self.check("13.7", file_path="/tmp/app.ipa"), (True, False))

    def test_unreadable_version_skips_checks(self):
        self.assertEqual(self.check(""), (True, False))

    def test_parse_version(self):
        self.assertEqual(main.ParseVersion("26.4.1"), (26, 4, 1))
        self.assertEqual(main.ParseVersion("18.0"), (18, 0))
        self.assertEqual(main.ParseVersion("ERROR: No device"), ())


class DeviceListTests(QuietTestCase):
    def test_missing_libimobiledevice_is_reported(self):
        with patch.object(main.subprocess, "run", side_effect=FileNotFoundError("idevice_id")):
            self.assertEqual(main.DeviceManager().getDevices(), [])
        self.assertIn("libimobiledevice-utils", self.output.getvalue())

    def test_wifi_mode_lists_usb_and_network_devices_once(self):
        def fake_list(network):
            return ["NET-ONLY", "BOTH"] if network else ["BOTH"]
        with patch.object(main, "Netmuxd_is_on", True), patch.object(main, "ListUDIDs", fake_list), \
                patch.object(main, "DeviceValue", lambda udid, network, key: f"{udid}-phone"):
            devices = main.DeviceManager().getDevices()
        self.assertEqual([(d.UDID, d.network) for d in devices], [("BOTH", False), ("NET-ONLY", True)])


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

    def test_tether_switch_stops_netmuxd_before_starting_usbmuxd(self):
        calls = []
        # netmuxd is running when the switch starts, then gone after killall
        running = iter([["123"], ["123"], []])
        with tempfile.TemporaryDirectory() as logs, patch.object(main, "LOG_DIRECTORY", logs), \
                patch.object(main, "PIDsOf", side_effect=lambda name: calls.append(("pidof", name)) or next(running)), \
                patch.object(main.subprocess, "run", side_effect=lambda args, **_: calls.append(args)), \
                patch.object(main.time, "sleep"), patch.object(main, "Netmuxd_is_on", True):
            main.Netmuxd.switchTether(main.Netmuxd.__new__(main.Netmuxd))
        self.assertEqual(calls, [("pidof", "netmuxd"), ["sudo", "killall", "netmuxd"],
                                 ("pidof", "netmuxd"), ("pidof", "netmuxd"),
                                 ["sudo", "usbmuxd", "--verbose", f"--logfile={logs}/usbmuxd.log"]])


if __name__ == "__main__":
    unittest.main()
