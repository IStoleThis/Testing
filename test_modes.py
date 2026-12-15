import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import main


class ModeSwitchTests(unittest.TestCase):
    """Messages for the w (Wi-Fi) and t (USB tethered) options."""

    def switch(self, function, wifi_on, available=True, plugged_in=False, wifi_sync=None, found=(),
               netmuxd_answers=True, usbmuxd_answers=True, netmuxd_answers_after_start=None, connection_problem=""):
        netmuxd, daemon = Mock(), Mock()
        netmuxd.newLog.return_value = "Starting netmuxd\n"
        output = io.StringIO()
        self.wait = Mock(return_value=set(found))
        self.wifi_sync = Mock(return_value=dict(wifi_sync or {}))
        self.start_usbmuxd = Mock()
        self.diagnose = Mock()
        self.check = Mock(return_value=connection_problem)
        answers = {main.NETMUXD_SOCKET_PATH: netmuxd_answers, main.USBMUXD_SOCKET_PATH: usbmuxd_answers}
        after_start = dict(answers)
        if netmuxd_answers_after_start is not None:
            after_start[main.NETMUXD_SOCKET_PATH] = netmuxd_answers_after_start
        with patch.object(main, "Netmuxd_is_on", wifi_on), patch.object(main, "NETMUXD_IS_AVAILABLE", available), \
                patch.object(main, "USBPhonePresent", return_value=plugged_in), \
                patch.object(main, "StartUsbmuxd", self.start_usbmuxd), \
                patch.object(main, "EnableWifiSync", self.wifi_sync), \
                patch.object(main, "DeviceValue", return_value="iPhone"), \
                patch.object(main, "MuxerAnswers", side_effect=lambda path: answers[path]), \
                patch.object(main, "WaitForMuxer", side_effect=lambda path: after_start[path]), \
                patch.object(main, "DiagnoseNetmuxd", self.diagnose), \
                patch.object(main, "CheckWifiConnection", self.check), \
                patch.object(main, "WaitForWifiDevices", self.wait), redirect_stdout(output):
            function(netmuxd, daemon)
        return output.getvalue(), netmuxd, daemon

    def test_w_turns_on_wifi_sync_and_finds_the_phone_over_wifi(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=False, plugged_in=True,
                                         wifi_sync={"UDID1": "turned on"}, found={"UDID1"})
        self.assertIn("Turned on Wi-Fi sync on iPhone", output)
        self.assertIn("Now in Wi-Fi mode", output)
        self.assertIn("Found iPhone over Wi-Fi and connected to it. You can unplug it", output)
        self.wait.assert_called_once_with(["UDID1"])
        self.check.assert_called_once_with("UDID1")
        netmuxd.switchWiFi.assert_called_once()
        # usbmuxd is started if an earlier version of the script stopped it
        self.start_usbmuxd.assert_called_once()
        self.wifi_sync.assert_called_once_with(wait=main.DEVICE_WAIT)

    def test_w_says_when_the_phone_shows_up_but_cannot_be_connected_to(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True, plugged_in=True, wifi_sync={"UDID1": "on"},
                                   found={"UDID1"}, connection_problem="netmuxd lists its address in a layout "
                                                                       "AltServer can't read")
        self.assertIn("Found iPhone over Wi-Fi, but couldn't connect to it there : netmuxd lists its address", output)
        self.assertIn("AltServer.ServerError 2001", output)
        self.assertNotIn("You can unplug it", output)

    def test_w_in_wifi_mode_with_a_phone_that_does_not_show_up(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=True, plugged_in=True, wifi_sync={"UDID1": "on"})
        self.assertIn("Wi-Fi sync is on for iPhone", output)
        self.assertIn("Already in Wi-Fi mode", output)
        self.assertIn("has not shown up over Wi-Fi yet", output)
        # What netmuxd saw, from its log
        self.assertIn("hasn't seen any iPhone or iPad announce itself", output)
        self.assertIn("UDP port 5353", output)
        netmuxd.switchWiFi.assert_not_called()

    def test_w_without_a_phone_plugged_in(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True)
        self.assertIn("No phone is plugged in", output)
        self.assertIn("plug it in once and press w again", output)
        self.wifi_sync.assert_not_called()
        self.start_usbmuxd.assert_not_called()
        self.wait.assert_not_called()

    def test_w_with_a_phone_that_usbmuxd_does_not_list(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True, plugged_in=True)
        self.assertIn("A phone is plugged in, but usbmuxd doesn't list it", output)
        self.wait.assert_not_called()

    def test_w_does_not_wait_for_a_phone_it_could_not_set_up(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True, plugged_in=True,
                                   wifi_sync={"UDID1": "the phone no longer trusts this computer: unplug it"})
        self.assertIn("no longer trusts this computer", output)
        self.wait.assert_not_called()

    def test_w_when_already_in_wifi_mode(self):
        output, netmuxd, daemon = self.switch(main.SwitchToWiFi, wifi_on=True)
        self.assertIn("Already in Wi-Fi mode", output)
        netmuxd.switchWiFi.assert_not_called()
        daemon.restart.assert_not_called()

    def test_w_restarts_netmuxd_that_does_not_answer(self):
        output, netmuxd, daemon = self.switch(main.SwitchToWiFi, wifi_on=True, netmuxd_answers=False,
                                              netmuxd_answers_after_start=True)
        self.assertIn("netmuxd isn't answering, restarting it", output)
        self.assertIn("Now in Wi-Fi mode", output)
        netmuxd.switchWiFi.assert_called_once()
        daemon.restart.assert_called_once()

    def test_w_switches_from_tethered_mode(self):
        output, netmuxd, daemon = self.switch(main.SwitchToWiFi, wifi_on=False)
        self.assertIn("Switching from USB tethered mode to Wi-Fi mode", output)
        self.assertIn("Now in Wi-Fi mode", output)
        netmuxd.switchWiFi.assert_called_once()
        daemon.restart.assert_called_once()

    def test_w_explains_when_netmuxd_does_not_answer_after_starting(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=False, netmuxd_answers=False)
        self.assertNotIn("Now in Wi-Fi mode", output)
        self.assertIn("netmuxd isn't answering", output)
        self.diagnose.assert_called_once_with(netmuxd)

    def test_w_without_netmuxd_for_this_architecture(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=False, available=False)
        self.assertIn("Staying in USB tethered mode", output)
        netmuxd.switchWiFi.assert_not_called()

    def test_t_when_already_tethered(self):
        output, netmuxd, daemon = self.switch(main.SwitchToTether, wifi_on=False)
        self.assertIn("Already in USB tethered mode", output)
        netmuxd.switchTether.assert_not_called()
        daemon.restart.assert_not_called()

    def test_t_switches_from_wifi_mode(self):
        output, netmuxd, daemon = self.switch(main.SwitchToTether, wifi_on=True)
        self.assertIn("Switching from Wi-Fi mode to USB tethered mode", output)
        self.assertIn("Now in USB tethered mode", output)
        netmuxd.switchTether.assert_called_once()
        daemon.restart.assert_called_once()

    def test_t_reports_when_usbmuxd_does_not_answer(self):
        output, _, _ = self.switch(main.SwitchToTether, wifi_on=True, usbmuxd_answers=False)
        self.assertIn("usbmuxd isn't answering", output)
        self.assertIn("usbmuxd.log", output)

    def test_wait_for_process_gives_up(self):
        with patch.object(main, "PIDsOf", return_value=[]), patch.object(main.time, "sleep"), \
                patch.object(main.time, "monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(main.WaitForProcess("netmuxd", timeout=5))

    def test_wait_for_muxer_gives_up(self):
        with patch.object(main, "MuxerAnswers", return_value=False), patch.object(main.time, "sleep"), \
                patch.object(main.time, "monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(main.WaitForMuxer("/nowhere", timeout=5))


class AltServerEnvironmentTests(unittest.TestCase):
    """In Wi-Fi mode AltServer reaches phones through netmuxd, on its own socket."""

    def test_daemon_uses_netmuxd_in_wifi_mode(self):
        for wifi_on, expected in [(True, "UNIX:" + main.NETMUXD_SOCKET_PATH), (False, None)]:
            with self.subTest(wifi_on=wifi_on), patch.object(main, "Netmuxd_is_on", wifi_on), \
                    patch.dict(main.os.environ, {}, clear=False), \
                    patch.object(main, "StartLogged") as start, redirect_stdout(io.StringIO()):
                main.os.environ.pop("USBMUXD_SOCKET_ADDRESS", None)
                main.AltServerDaemon()
            env = start.call_args.kwargs["env"]
            self.assertEqual(env.get("USBMUXD_SOCKET_ADDRESS"), expected)

    def test_daemon_gets_the_pairing_helper_in_both_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = os.path.join(directory, "altserver-pairing")
            with open(helper, "wb") as output:
                output.write(b"\x7fELFhelper")
            for wifi_on in (True, False):
                with self.subTest(wifi_on=wifi_on), patch.object(main, "Netmuxd_is_on", wifi_on), \
                        patch.object(main, "PAIRING_HELPER_PATH", helper), \
                        patch.object(main, "StartLogged") as start, redirect_stdout(io.StringIO()):
                    main.AltServerDaemon()
                self.assertEqual(start.call_args.kwargs["env"]["ALTSERVER_PAIRING_HELPER"], helper)
            with patch.object(main, "PAIRING_HELPER_PATH", os.path.join(directory, "missing")), \
                    patch.object(main, "StartLogged") as start, redirect_stdout(io.StringIO()):
                main.AltServerDaemon()
            self.assertNotIn("ALTSERVER_PAIRING_HELPER", start.call_args.kwargs["env"])

    def test_install_to_a_phone_on_wifi_uses_netmuxd(self):
        manager = main.InstallationManager()
        manager.account, manager.password, manager.filePath = "me@example.com", "pw", "/tmp/AltStore.ipa"
        for network, expected in [(True, "UNIX:" + main.NETMUXD_SOCKET_PATH), (False, None)]:
            manager.selectedDevice = main.iDevice("iPhone", "UDID1", network=network)
            with self.subTest(network=network), patch.object(main.subprocess, "run") as run:
                manager.run()
            env = run.call_args.kwargs["env"]
            self.assertEqual(env and env["USBMUXD_SOCKET_ADDRESS"], expected)


if __name__ == "__main__":
    unittest.main()
