import io
import os
import plistlib
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import main


class FakeMuxer:
    """A usbmuxd or netmuxd on a unix socket that answers ListDevices with the given (UDID, connection type)s."""

    def __init__(self, path, devices=()):
        self.path, self.devices = path, list(devices)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(path)
        self.listener.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def close(self):
        self.listener.close()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn:
                try:
                    header = conn.recv(16, socket.MSG_WAITALL)
                    length, _, _, tag = struct.unpack("<IIII", header)
                    request = plistlib.loads(conn.recv(length - 16, socket.MSG_WAITALL))
                    assert request["MessageType"] == "ListDevices"
                    answer = plistlib.dumps({"DeviceList": [
                        {"DeviceID": index, "MessageType": "Attached",
                         "Properties": {"ConnectionType": connection, "DeviceID": index, "SerialNumber": udid}}
                        for index, (udid, connection) in enumerate(self.devices, 1)]})
                    conn.sendall(struct.pack("<IIII", 16 + len(answer), 1, 8, tag) + answer)
                except (OSError, struct.error, ValueError):
                    pass


class DeviceDetectionTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.object(main.time, "sleep"))
        self.directory = self.context.enter_context(tempfile.TemporaryDirectory())
        self.context.enter_context(patch.object(main, "LOG_DIRECTORY", self.directory))
        self.usbmuxd_path = os.path.join(self.directory, "usbmuxd")
        self.netmuxd_path = os.path.join(self.directory, "netmuxd")
        self.context.enter_context(patch.object(main, "USBMUXD_SOCKET_PATH", self.usbmuxd_path))
        self.context.enter_context(patch.object(main, "NETMUXD_SOCKET_PATH", self.netmuxd_path))
        self.context.enter_context(patch.object(main, "DeviceValue", lambda udid, network, key: f"{udid}-phone"))
        clock = iter(range(1000))
        self.context.enter_context(patch.object(main.time, "monotonic", side_effect=lambda: next(clock)))

    def muxer(self, path, devices):
        muxer = FakeMuxer(path, devices)
        self.addCleanup(muxer.close)

    def devices(self, wifi_mode):
        with patch.object(main, "Netmuxd_is_on", wifi_mode):
            return [(d.UDID, d.network) for d in main.DeviceManager().getDevices()]

    def test_tethered_mode_lists_usb_phones(self):
        self.muxer(self.usbmuxd_path, [("USB-PHONE", "USB")])
        self.muxer(self.netmuxd_path, [("NET-PHONE", "Network")])
        self.assertEqual(self.devices(wifi_mode=False), [("USB-PHONE", False)])

    def test_wifi_mode_lists_usb_and_network_phones_once(self):
        self.muxer(self.usbmuxd_path, [("BOTH", "USB")])
        self.muxer(self.netmuxd_path, [("BOTH", "Network"), ("NET-ONLY", "Network")])
        self.assertEqual(self.devices(wifi_mode=True), [("BOTH", False), ("NET-ONLY", True)])
        self.assertNotIn("isn't answering", self.output.getvalue())

    def test_wifi_mode_without_usbmuxd_is_not_an_error(self):
        # The system only runs usbmuxd while a phone is plugged in
        self.muxer(self.netmuxd_path, [("NET-ONLY", "Network")])
        self.assertEqual(self.devices(wifi_mode=True), [("NET-ONLY", True)])
        self.assertEqual(self.output.getvalue(), "")

    def test_netmuxd_that_does_not_answer_is_reported_once(self):
        self.assertEqual(self.devices(wifi_mode=True), [])
        output = self.output.getvalue()
        self.assertEqual(output.count("netmuxd isn't answering"), 1)
        self.assertIn("press w to restart it", output)
        self.assertIn("No devices found (Wi-Fi mode)", output)
        self.assertNotIn("usbmuxd isn't answering", output)

    def test_usbmuxd_that_does_not_answer_in_tethered_mode(self):
        self.assertEqual(self.devices(wifi_mode=False), [])
        self.assertIn("usbmuxd isn't answering", self.output.getvalue())
        self.assertIn("press t to start it", self.output.getvalue())

    def test_phone_that_shows_up_a_moment_later_is_found(self):
        lists = iter([[], [], [("00008110-AAAA", False)]])
        with patch.object(main.DeviceManager, "findUDIDs", staticmethod(lambda problems=None: next(lists))):
            self.assertEqual(self.devices(wifi_mode=False), [("00008110-AAAA", False)])
        self.assertNotIn("No devices found", self.output.getvalue())

    def test_no_phone_gives_hints(self):
        with patch.object(main.DeviceManager, "findUDIDs", staticmethod(lambda problems=None: [])):
            self.assertEqual(self.devices(wifi_mode=False), [])
        output = self.output.getvalue()
        self.assertIn("No devices found (USB tethered mode)", output)
        self.assertIn("unplug it and", output)
        self.assertIn("usbmuxd.log", output)


class NetmuxdTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.object(main.time, "sleep"))
        self.logs = self.context.enter_context(tempfile.TemporaryDirectory())
        self.context.enter_context(patch.object(main, "LOG_DIRECTORY", self.logs))
        clock = iter(range(0, 10000, 1))
        self.context.enter_context(patch.object(main.time, "monotonic", side_effect=lambda: next(clock)))
        self.calls = []

    def record(self, answer=None):
        def run(args, **kwargs):
            self.calls.append(args)
            return answer or subprocess.CompletedProcess(args, 0, stdout="4242\n", stderr="")
        return patch.object(main.subprocess, "run", side_effect=run)

    def test_start_runs_netmuxd_on_its_own_socket_through_the_launcher(self):
        with self.record():
            self.assertTrue(main.Netmuxd.start(main.Netmuxd.__new__(main.Netmuxd)))
        log = os.path.join(self.logs, "netmuxd.log")
        self.assertEqual(self.calls, [["sudo", sys.executable, "-c", main.NETMUXD_LAUNCHER, log, main.NETMUXD_LOG_FILTER,
                                       main.NETMUXD_PATH, "--disable-usb", "--socket-path", main.NETMUXD_SOCKET_PATH]])
        self.assertNotIn("-b", self.calls[0])
        # Each start is marked in the log, which belongs to the user
        self.assertIn(f"{main.NETMUXD_PATH} --disable-usb", Path(log).read_text())

    def test_start_reports_a_failure(self):
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="sudo: a password is required\n")
        with self.record(failed):
            self.assertFalse(main.Netmuxd.start(main.Netmuxd.__new__(main.Netmuxd)))
        self.assertIn("Could not start netmuxd : sudo: a password is required", self.output.getvalue())

    def test_kill_falls_back_to_sigkill_for_a_stuck_netmuxd(self):
        with self.record(), patch.object(main, "PIDsOf", return_value=["77"]):
            main.Netmuxd.kill(main.Netmuxd.__new__(main.Netmuxd))
        self.assertEqual(self.calls, [["sudo", "killall", "netmuxd"], ["sudo", "killall", "-9", "netmuxd"]])

    def test_wifi_switch_leaves_usbmuxd_alone(self):
        running = iter([["5"], ["5"], []])
        with self.record(), patch.object(main, "PIDsOf", side_effect=lambda name: next(running)), \
                patch.object(main, "Netmuxd_is_on", False):
            netmuxd = main.Netmuxd.__new__(main.Netmuxd)
            main.Netmuxd.switchWiFi(netmuxd)
            self.assertTrue(main.Netmuxd_is_on)
        self.assertEqual(self.calls[0], ["sudo", "killall", "netmuxd"])
        self.assertEqual(self.calls[1][:2], ["sudo", sys.executable])
        self.assertFalse([call for call in self.calls if "usbmuxd" in call or "kill" in call and "-9" in call])

    def test_tether_switch_stops_netmuxd_and_starts_usbmuxd_if_needed(self):
        running = {"netmuxd": iter([["123"], []]), "usbmuxd": iter([[]])}
        with self.record(), patch.object(main, "PIDsOf", side_effect=lambda name: next(running[name])), \
                patch.object(main, "Netmuxd_is_on", True):
            main.Netmuxd.switchTether(main.Netmuxd.__new__(main.Netmuxd))
        self.assertEqual(self.calls, [["sudo", "killall", "netmuxd"],
                                      ["sudo", "usbmuxd", "--verbose", f"--logfile={self.logs}/usbmuxd.log"]])

    def test_tether_switch_keeps_the_system_usbmuxd(self):
        running = {"netmuxd": iter([[]]), "usbmuxd": iter([["9"]])}
        with self.record(), patch.object(main, "PIDsOf", side_effect=lambda name: next(running[name])), \
                patch.object(main, "MuxerAnswers", return_value=True), patch.object(main, "Netmuxd_is_on", True):
            main.Netmuxd.switchTether(main.Netmuxd.__new__(main.Netmuxd))
        self.assertEqual(self.calls, [])

    def test_usbmuxd_that_lost_its_socket_is_started_again(self):
        running = iter([["9"], [], []])
        with self.record(), patch.object(main, "PIDsOf", side_effect=lambda name: next(running)), \
                patch.object(main, "MuxerAnswers", return_value=False):
            main.StartUsbmuxd()
        self.assertEqual(self.calls, [["sudo", "killall", "usbmuxd"],
                                      ["sudo", "usbmuxd", "--verbose", f"--logfile={self.logs}/usbmuxd.log"]])

    def test_new_log_is_what_netmuxd_wrote_since_its_start(self):
        with self.record():
            netmuxd = main.Netmuxd.__new__(main.Netmuxd)
            main.Netmuxd.start(netmuxd)
        with open(os.path.join(self.logs, "netmuxd.log"), "a") as log:
            log.write("Starting netmuxd\nListening on /var/run/netmuxd\n")
        self.assertEqual(netmuxd.newLog(), "Starting netmuxd\nListening on /var/run/netmuxd\n")


class LauncherTests(unittest.TestCase):
    """NETMUXD_LAUNCHER, run without sudo: netmuxd must end up in a session of its own, writing to its log."""

    def test_command_runs_in_its_own_session_with_its_output_in_the_log(self):
        with tempfile.TemporaryDirectory() as directory:
            log = os.path.join(directory, "netmuxd.log")
            script = 'echo "started $RUST_LOG"; read line || echo "stdin is empty"; exec sleep 30'
            result = subprocess.run([sys.executable, "-c", main.NETMUXD_LAUNCHER, log, "info", "/bin/sh", "-c", script],
                                    capture_output=True, text=True, timeout=30)
            pid = int(result.stdout.strip())
            try:
                self.assertEqual(os.getsid(pid), pid)
                deadline = time.monotonic() + 10
                while "stdin is empty" not in Path(log).read_text() and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertEqual(Path(log).read_text(), "started info\nstdin is empty\n")
            finally:
                os.kill(pid, 9)


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.directory = self.context.enter_context(tempfile.TemporaryDirectory())
        self.context.enter_context(patch.object(main, "LOG_DIRECTORY", self.directory))
        self.netmuxd = main.Netmuxd.__new__(main.Netmuxd)
        self.netmuxd.log_offset = 0

    def log(self, text):
        Path(self.directory, "netmuxd.log").write_text(text)

    def test_not_running_with_a_glibc_error(self):
        self.log("/home/me/resource/netmuxd: /lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found\n")
        with patch.object(main, "NetmuxdProcesses", return_value=[]), \
                patch.object(main, "RequiredGlibc", return_value=(2, 38)), \
                patch.object(main, "SystemGlibc", return_value=(2, 35)):
            main.DiagnoseNetmuxd(self.netmuxd)
        output = self.output.getvalue()
        self.assertIn("netmuxd is not running", output)
        self.assertIn("needs glibc 2.38 or newer, and this system has 2.35", output)
        self.assertIn("GLIBC_2.38' not found", output)

    def test_empty_log_runs_netmuxd_help_to_see_whether_it_starts(self):
        self.log("")
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="cannot execute binary file\n")
        with patch.object(main, "NetmuxdProcesses", return_value=[]), \
                patch.object(main.subprocess, "run", return_value=failed) as run, \
                patch.object(main, "RequiredGlibc", return_value=None):
            main.DiagnoseNetmuxd(self.netmuxd)
        self.assertEqual(run.call_args[0][0], [main.NETMUXD_PATH, "--help"])
        self.assertIn("cannot execute binary file", self.output.getvalue())

    def test_netmuxd_that_crashes_with_an_illegal_instruction(self):
        self.log("")
        crashed = subprocess.CompletedProcess([], -4, stdout="", stderr="")
        with patch.object(main, "NetmuxdProcesses", return_value=[]), \
                patch.object(main.subprocess, "run", return_value=crashed), \
                patch.object(main, "RequiredGlibc", return_value=None):
            main.DiagnoseNetmuxd(self.netmuxd)
        output = self.output.getvalue()
        self.assertIn("netmuxd crashes with an illegal instruction", output)
        self.assertIn("was killed by SIGILL (Illegal instruction)", output)

    def test_stopped_netmuxd(self):
        self.log("")
        with patch.object(main, "NetmuxdProcesses", return_value=[("321", "Tl", "/home/me/resource/netmuxd")]), \
                patch.object(main, "RequiredGlibc", return_value=None):
            main.DiagnoseNetmuxd(self.netmuxd)
        output = self.output.getvalue()
        self.assertIn("PID 321, state Tl, stopped", output)
        self.assertIn("netmuxd wrote nothing", output)

    def test_device_lists_are_left_out_of_the_last_lines(self):
        self.log("Starting netmuxd\nListening on /var/run/netmuxd\n{\nDeviceList: [\n\n  ]\n}\n"
                 "[2026-12-14T21:27:59Z DEBUG netmuxd::mdns] Resolved service: fullname=x addrs={192.168.1.5}\n")
        self.assertEqual(main.NetmuxdMessages(self.netmuxd.newLog()), [
            "Starting netmuxd", "Listening on /var/run/netmuxd",
            "[2026-12-14T21:27:59Z DEBUG netmuxd::mdns] Resolved service: fullname=x addrs={192.168.1.5}"])
        self.assertEqual(main.NetmuxdMessages(self.netmuxd.newLog(), only_discovery=True), [
            "[2026-12-14T21:27:59Z DEBUG netmuxd::mdns] Resolved service: fullname=x addrs={192.168.1.5}"])

    def test_running_netmuxd_shows_its_last_lines(self):
        self.log("Starting netmuxd\nRefusing to bind /var/run/netmuxd: a daemon is already listening there.\n")
        with patch.object(main, "NetmuxdProcesses", return_value=[]), patch.object(main, "RequiredGlibc", return_value=None):
            main.DiagnoseNetmuxd(self.netmuxd)
        self.assertIn("Refusing to bind", self.output.getvalue())

    def test_glibc_versions(self):
        with tempfile.NamedTemporaryFile() as program:
            program.write(b"\x00GLIBC_2.2.5\x00GLIBC_2.34\x00GLIBC_2.38\x00GLIBC_PRIVATE\x00")
            program.flush()
            self.assertEqual(main.RequiredGlibc(program.name), (2, 38))
        self.assertIsNone(main.RequiredGlibc("/does/not/exist"))
        with patch.object(main.os, "confstr", return_value="glibc 2.35"):
            self.assertEqual(main.SystemGlibc(), (2, 35))
        with patch.object(main.os, "confstr", side_effect=ValueError):
            self.assertIsNone(main.SystemGlibc())

    def test_wifi_discovery_from_the_log(self):
        main.DescribeWifiDiscovery("Starting netmuxd\n")
        self.assertIn("hasn't seen any iPhone or iPad announce itself", self.output.getvalue())
        self.output.seek(0)
        self.output.truncate()
        main.DescribeWifiDiscovery("Resolved service: fullname=x._apple-mobdev2._tcp.local.\n"
                                   "No paired device matched service x (identifier=true, authTags=1)\n")
        self.assertIn("none matches a phone paired with this", self.output.getvalue())
        self.output.seek(0)
        self.output.truncate()
        main.DescribeWifiDiscovery("Resolved service: fullname=x\nTXT record matched UDID 0000\n")
        self.assertEqual(self.output.getvalue(), "")

    def test_usb_phone_detection_from_sysfs(self):
        root = Path(self.directory, "usb")
        for name, vendor, product in [("1-1", "05ac", "12a8"), ("1-2", "046d", "c52b"), ("1-3", "05ac", "8102")]:
            Path(root, name).mkdir(parents=True)
            Path(root, name, "idVendor").write_text(vendor + "\n")
            Path(root, name, "idProduct").write_text(product + "\n")
        self.assertTrue(main.USBPhonePresent(str(root)))
        Path(root, "1-1", "idProduct").write_text("8102\n")
        self.assertFalse(main.USBPhonePresent(str(root)))
        self.assertFalse(main.USBPhonePresent(str(Path(self.directory, "missing"))))


if __name__ == "__main__":
    unittest.main()
