import io
import subprocess
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from unittest.mock import patch

import main


class DeviceDetectionTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.object(main.time, "sleep"))
        self.context.enter_context(patch.object(main, "LOG_DIRECTORY", self.context.enter_context(tempfile.TemporaryDirectory())))

    def test_idevice_id_error_is_shown(self):
        failed = subprocess.CompletedProcess(["idevice_id", "-l"], 255, stdout="",
                                             stderr="ERROR: Unable to retrieve device list!\n")
        with patch.object(main.subprocess, "run", return_value=failed):
            self.assertEqual(main.ListUDIDs(network=False), [])
        self.assertIn("idevice_id -l failed : ERROR: Unable to retrieve device list!", self.output.getvalue())

    def test_empty_list_is_not_an_error(self):
        empty = subprocess.CompletedProcess(["idevice_id", "-l"], 0, stdout="", stderr="")
        with patch.object(main.subprocess, "run", return_value=empty):
            self.assertEqual(main.ListUDIDs(network=False), [])
        self.assertEqual(self.output.getvalue(), "")

    def test_phone_that_shows_up_a_moment_later_is_found(self):
        lists = iter([[], [], ["00008110-AAAA"]])
        with patch.object(main, "Netmuxd_is_on", False), patch.object(main, "ListUDIDs", lambda network: next(lists)), \
                patch.object(main, "DeviceValue", return_value="iPhone"):
            devices = main.DeviceManager().getDevices()
        self.assertEqual([d.UDID for d in devices], ["00008110-AAAA"])
        self.assertNotIn("No devices found", self.output.getvalue())

    def test_no_phone_gives_hints(self):
        clock = iter(range(100))
        with patch.object(main, "Netmuxd_is_on", False), patch.object(main, "ListUDIDs", return_value=[]), \
                patch.object(main.time, "monotonic", side_effect=lambda: next(clock)):
            self.assertEqual(main.DeviceManager().getDevices(), [])
        output = self.output.getvalue()
        self.assertIn("No devices found (USB tethered mode)", output)
        self.assertIn("unplug it and", output)
        self.assertIn("usbmuxd.log", output)

    def test_wifi_switch_waits_for_both_muxers_to_exit(self):
        calls = []
        running = {"usbmuxd": iter([["1"], ["1"], []]), "netmuxd": iter([[], []])}
        with patch.object(main, "PIDsOf", side_effect=lambda name: calls.append(("pidof", name)) or next(running[name])), \
                patch.object(main.subprocess, "run", side_effect=lambda args, **_: calls.append(args)):
            main.Netmuxd.switchWiFi(main.Netmuxd.__new__(main.Netmuxd))
        start = calls.index(["sudo", "-b", main.NETMUXD_PATH])
        self.assertEqual(calls[:2], [("pidof", "usbmuxd"), ["sudo", "kill", "-9", "1"]])
        # Started only after the last check found neither program running
        self.assertEqual(calls[start - 2:start], [("pidof", "usbmuxd"), ("pidof", "netmuxd")])


if __name__ == "__main__":
    unittest.main()
