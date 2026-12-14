import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import main


class ModeSwitchTests(unittest.TestCase):
    """Messages for the w (Wi-Fi) and t (USB tethered) options."""

    def switch(self, function, wifi_on, running=("123",), available=True, wifi_sync=None, found=()):
        netmuxd, daemon = Mock(), Mock()
        output = io.StringIO()
        self.wait = Mock(return_value=set(found))
        with patch.object(main, "Netmuxd_is_on", wifi_on), patch.object(main, "NETMUXD_IS_AVAILABLE", available), \
                patch.object(main, "PIDsOf", return_value=list(running)), patch.object(main.time, "sleep"), \
                patch.object(main, "EnableWifiSync", return_value=dict(wifi_sync or {})), \
                patch.object(main, "DeviceValue", return_value="iPhone"), \
                patch.object(main, "WaitForWifiDevices", self.wait), redirect_stdout(output):
            function(netmuxd, daemon)
        return output.getvalue(), netmuxd, daemon

    def test_w_turns_on_wifi_sync_and_finds_the_phone_over_wifi(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=False, wifi_sync={"UDID1": "turned on"},
                                         found={"UDID1"})
        self.assertIn("Turned on Wi-Fi sync on iPhone", output)
        self.assertIn("Now in Wi-Fi mode", output)
        self.assertIn("Found iPhone over Wi-Fi. You can unplug it", output)
        self.wait.assert_called_once_with(["UDID1"])
        netmuxd.switchWiFi.assert_called_once()

    def test_w_in_wifi_mode_with_a_phone_that_does_not_show_up(self):
        output, netmuxd, _ = self.switch(main.SwitchToWiFi, wifi_on=True, wifi_sync={"UDID1": "on"})
        self.assertIn("Wi-Fi sync is on for iPhone", output)
        self.assertIn("Already in Wi-Fi mode", output)
        self.assertIn("has not shown up over Wi-Fi yet", output)
        self.assertIn("UDP port 5353", output)
        netmuxd.switchWiFi.assert_not_called()

    def test_w_without_a_phone_plugged_in(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True)
        self.assertIn("plug it in once and press w again", output)
        self.wait.assert_not_called()

    def test_w_does_not_wait_for_a_phone_it_could_not_set_up(self):
        output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=True,
                                   wifi_sync={"UDID1": "the phone no longer trusts this computer: unplug it"})
        self.assertIn("no longer trusts this computer", output)
        self.wait.assert_not_called()

    def test_w_when_already_in_wifi_mode(self):
        output, netmuxd, daemon = self.switch(main.SwitchToWiFi, wifi_on=True)
        self.assertIn("Already in Wi-Fi mode", output)
        netmuxd.switchWiFi.assert_not_called()
        daemon.restart.assert_not_called()

    def test_w_switches_from_tethered_mode(self):
        output, netmuxd, daemon = self.switch(main.SwitchToWiFi, wifi_on=False)
        self.assertIn("Switching from USB tethered mode to Wi-Fi mode", output)
        self.assertIn("Now in Wi-Fi mode", output)
        netmuxd.switchWiFi.assert_called_once()
        daemon.restart.assert_called_once()

    def test_w_reports_when_netmuxd_did_not_start(self):
        with patch.object(main, "WaitForProcess", return_value=False):
            output, _, _ = self.switch(main.SwitchToWiFi, wifi_on=False)
        self.assertNotIn("Now in Wi-Fi mode", output)
        self.assertIn("netmuxd is not running", output)
        self.assertIn("netmuxd.log", output)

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

    def test_t_reports_when_usbmuxd_is_not_running(self):
        with patch.object(main, "WaitForProcess", return_value=False):
            output, _, _ = self.switch(main.SwitchToTether, wifi_on=True)
        self.assertIn("usbmuxd is not running", output)

    def test_wait_for_process_gives_up(self):
        with patch.object(main, "PIDsOf", return_value=[]), patch.object(main.time, "sleep"), \
                patch.object(main.time, "monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(main.WaitForProcess("netmuxd", timeout=5))


if __name__ == "__main__":
    unittest.main()
