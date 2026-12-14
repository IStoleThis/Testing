import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import main


class ModeSwitchTests(unittest.TestCase):
    """Messages for the w (Wi-Fi) and t (USB tethered) options."""

    def switch(self, function, wifi_on, running=("123",), available=True):
        netmuxd, daemon = Mock(), Mock()
        output = io.StringIO()
        with patch.object(main, "Netmuxd_is_on", wifi_on), patch.object(main, "NETMUXD_IS_AVAILABLE", available), \
                patch.object(main, "PIDsOf", return_value=list(running)), patch.object(main.time, "sleep"), \
                redirect_stdout(output):
            function(netmuxd, daemon)
        return output.getvalue(), netmuxd, daemon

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
