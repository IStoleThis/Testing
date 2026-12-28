import io
import unittest
from contextlib import ExitStack, redirect_stdout
from unittest.mock import Mock, patch

import main


class MainLoopTests(unittest.TestCase):
    """The menu: i and f install without a y/n question, u restarts by itself, updates at start are installed."""

    def run_main(self, answers, devices=None, update_available=False, update_result=False, netmuxd_answers=True,
                 loopback_set_up=False):
        self.events = []
        self.prompts = []
        answers = iter(answers)

        def answer(prompt):
            self.prompts.append(prompt)
            return next(answers)

        devices = devices if devices is not None else [main.iDevice("iPhone", "UDID1")]
        self.daemon = Mock(kill=Mock(side_effect=lambda: self.events.append("kill AltServer")))
        self.loopback = Mock(isSetUp=Mock(return_value=loopback_set_up),
                             start=Mock(side_effect=lambda: self.events.append("start loopback")),
                             kill=Mock(side_effect=lambda: self.events.append("kill loopback")))
        self.installer_runs = []
        self.anisette = Mock()
        self.wifi_sync = Mock(return_value={"UDID1": "on"})
        output = io.StringIO()
        with ExitStack() as stack:
            for name, value in {
                "CheckNetworkConnection": Mock(return_value=True),
                "SelfUpdate": Mock(),
                "CheckResource": Mock(),
                "DownloadPatchedAltStore": Mock(return_value=main.PATCHED_ALTSTORE_PATH),
                "CheckUpdate": Mock(return_value=update_available),
                "DownloadUpdates": Mock(side_effect=lambda: self.events.append("download") or False),
                "getSUDO": Mock(),
                "AnisetteBridge": Mock(return_value=self.anisette),
                "AnisetteV3": Mock(),
                "AnisetteV3Servers": Mock(),
                "Netmuxd": Mock(side_effect=lambda: self.events.append("start netmuxd") or Mock()),
                "AltServerDaemon": Mock(return_value=self.daemon),
                "Loopback": Mock(return_value=self.loopback),
                "getAnswer": answer,
                "getSecret": Mock(return_value="hunter2"),
                "EnableWifiSync": self.wifi_sync,
                "Update": Mock(return_value=update_result),
                "WaitForMuxer": Mock(return_value=netmuxd_answers),
                "RestartScript": Mock(side_effect=lambda: self.events.append("restart") or (_ for _ in ()).throw(SystemExit)),
            }.items():
                stack.enter_context(patch.object(main, name, value))
            stack.enter_context(patch.object(main, "Netmuxd_is_on", True))
            stack.enter_context(patch.object(main, "NETMUXD_IS_AVAILABLE", True))
            stack.enter_context(patch.object(main.atexit, "register"))
            stack.enter_context(patch.object(main.signal, "signal"))
            stack.enter_context(patch.object(main.DeviceManager, "getDevices", return_value=devices))
            stack.enter_context(patch.object(main.InstallationManager, "confirmCompatibility", return_value=True))
            stack.enter_context(patch.object(main.InstallationManager, "run",
                                             lambda manager: self.installer_runs.append(manager.filePath)))
            stack.enter_context(redirect_stdout(output))
            try:
                main.main()
            except SystemExit:
                pass
        return output.getvalue()

    def test_i_installs_altstore_without_asking_which_file_or_phone(self):
        output = self.run_main(["i", "me@example.com", "e"])
        self.assertEqual(self.installer_runs, [main.PATCHED_ALTSTORE_PATH])
        self.assertIn("Installing to iPhone (UDID1)", output)
        self.assertFalse([prompt for prompt in self.prompts if "y/n" in prompt or "index" in prompt], self.prompts)

    def test_i_asks_which_phone_when_there_are_several(self):
        devices = [main.iDevice("iPhone", "UDID1"), main.iDevice("iPad", "UDID2")]
        self.run_main(["i", "1", "me@example.com", "e"], devices=devices)
        self.assertEqual(self.installer_runs, [main.PATCHED_ALTSTORE_PATH])
        self.assertTrue(any("index" in prompt for prompt in self.prompts))

    def test_f_installs_the_file_entered(self):
        with patch.object(main.os.path, "isfile", return_value=True):
            self.run_main(["f", "/home/me/Delta.ipa", "me@example.com", "e"])
        self.assertEqual(self.installer_runs, ["/home/me/Delta.ipa"])

    def test_v_sets_up_the_wireguard_loopback(self):
        self.run_main(["v", "e"])
        self.loopback.setUp.assert_called_once_with()

    def test_a_sets_up_new_anisette_data(self):
        output = self.run_main(["a", "e"])
        self.anisette.reset.assert_called_once_with()
        self.assertNotIn("Invalid option", output)

    def test_a_set_up_loopback_runs_while_the_script_does(self):
        self.run_main(["e"], loopback_set_up=True)
        self.loopback.checkAddress.assert_called_once_with()
        self.assertEqual(self.events[-3:], ["start loopback", "kill AltServer", "kill loopback"])

    def test_no_loopback_is_started_before_it_is_set_up(self):
        self.run_main(["e"])
        self.assertNotIn("start loopback", self.events)
        self.loopback.checkAddress.assert_not_called()

    def test_f_with_a_missing_file_does_not_sign_in(self):
        self.run_main(["f", "/does/not/exist.ipa", "e"])
        self.assertEqual(self.installer_runs, [])
        self.assertFalse([prompt for prompt in self.prompts if "Apple ID" in prompt])

    def test_installing_over_usb_turns_on_wifi_sync(self):
        self.run_main(["i", "me@example.com", "e"])
        self.wifi_sync.assert_called_once_with(["UDID1"])

    def test_installing_over_wifi_leaves_wifi_sync_alone(self):
        self.run_main(["i", "me@example.com", "e"], devices=[main.iDevice("iPhone", "UDID1", network=True)])
        self.wifi_sync.assert_not_called()

    def test_u_stops_the_background_programs_and_restarts(self):
        self.run_main(["u"], update_result=True)
        self.assertEqual(self.events[-3:], ["kill AltServer", "kill loopback", "restart"])

    def test_u_without_anything_to_restart_for(self):
        self.run_main(["u", "e"], update_result=False)
        self.assertNotIn("restart", self.events)

    def test_updates_found_at_start_are_installed_before_anything_runs(self):
        self.run_main(["e"], update_available=True)
        self.assertEqual(self.events[:2], ["download", "start netmuxd"])

    def test_netmuxd_that_does_not_answer_at_start_is_explained(self):
        with patch.object(main, "DiagnoseNetmuxd") as diagnose:
            output = self.run_main(["e"], netmuxd_answers=False)
        self.assertIn("Wi-Fi mode : netmuxd isn't answering", output)
        diagnose.assert_called_once()

    def test_nothing_is_downloaded_when_everything_is_current(self):
        self.run_main(["e"], update_available=False)
        self.assertNotIn("download", self.events)


if __name__ == "__main__":
    unittest.main()
