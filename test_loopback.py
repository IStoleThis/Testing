import io
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import main


class LoopbackTests(unittest.TestCase):
    """The v option and the WireGuard loopback that answers the phone's tunnel while the script runs."""

    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.helper = self.root / "altserver-loopback"
        self.state = self.root / "wireguard-loopback.conf"
        for name, value in {
            "LOOPBACK_HELPER_PATH": str(self.helper),
            "LOOPBACK_STATE_PATH": str(self.state),
            "LOOPBACK_HELPER_IS_AVAILABLE": True,
            "LOG_DIRECTORY": str(self.root / "logs"),
        }.items():
            self.context.enter_context(patch.object(main, name, value))
        # The shell scripts below stand in for the helper
        self.context.enter_context(patch.object(main, "IsValidResource",
                                                lambda path: path == str(self.helper) and self.helper.exists()))
        self.loopback = main.Loopback()
        self.addCleanup(self.loopback.kill)

    def fake_helper(self, script):
        self.helper.write_text("#!/bin/sh\n" + script)
        self.helper.chmod(0o755)

    def test_lan_address_is_the_one_of_the_default_route(self):
        probe = Mock()
        probe.__enter__ = Mock(return_value=probe)
        probe.__exit__ = Mock(return_value=False)
        probe.getsockname.return_value = ("192.168.1.60", 40000)
        with patch.object(main.socket, "socket", return_value=probe):
            self.assertEqual(main.LanAddress(), "192.168.1.60")
        probe.connect.assert_called_once_with(("192.0.2.1", 9))
        probe.send.assert_not_called()
        with patch.object(main.socket, "socket", side_effect=OSError("no network")):
            self.assertEqual(main.LanAddress(), "")

    def test_endpoint_host(self):
        for endpoint, host in [("192.168.1.50:51820", "192.168.1.50"), ("home.example.net:4500", "home.example.net"),
                               ("[fd00::5]:51820", "fd00::5"), ("fd00::5", "fd00::5"), ("192.168.1.50", "192.168.1.50"),
                               ("", "")]:
            with self.subTest(endpoint=endpoint):
                self.assertEqual(main.EndpointHost(endpoint), host)

    def test_start_answers_the_tunnel_until_stopped(self):
        self.fake_helper('echo "$@"; exec sleep 30\n')
        self.state.write_text("keys")
        self.assertTrue(self.loopback.start())
        self.assertTrue(self.loopback.isRunning())
        self.assertTrue(self.loopback.start())  # Already running: nothing more is started
        process = self.loopback.process
        self.loopback.kill()
        self.assertIsNotNone(process.poll())
        self.assertFalse(self.loopback.isRunning())
        log = (self.root / "logs" / "loopback.log").read_text()
        self.assertIn(f"serve {self.state}", log)
        self.assertIn("WireGuard loopback started", self.output.getvalue())

    def test_a_loopback_that_stops_right_away_is_reported(self):
        self.fake_helper('echo "Couldn\'t listen on UDP port 51820: Address in use"; exit 1\n')
        self.state.write_text("keys")
        self.assertFalse(self.loopback.start())
        self.assertIsNone(self.loopback.process)
        self.assertIn("stopped right away", self.output.getvalue())
        self.assertIn("Address in use", (self.root / "logs" / "loopback.log").read_text())

    def test_nothing_starts_before_the_tunnel_is_set_up(self):
        self.fake_helper("exec sleep 30\n")
        self.assertFalse(self.loopback.start())
        self.assertIsNone(self.loopback.process)

    def test_saved_endpoint_comes_from_the_helper(self):
        self.fake_helper('[ "$1" = endpoint ] && [ "$2" = "' + str(self.state) + '" ] && echo 192.168.1.50:51820\n')
        self.assertEqual(main.Loopback.savedEndpoint(), "")  # Not set up yet
        self.state.write_text("keys")
        self.assertEqual(main.Loopback.savedEndpoint(), "192.168.1.50:51820")

    def check_address(self, saved, current):
        output = io.StringIO()
        with patch.object(main.Loopback, "savedEndpoint", return_value=saved), \
                patch.object(main, "LanAddress", return_value=current), redirect_stdout(output):
            self.loopback.checkAddress()
        return output.getvalue()

    def test_a_changed_local_address_is_reported(self):
        output = self.check_address("192.168.1.50:51820", "192.168.1.60")
        self.assertIn("changed from 192.168.1.50 to 192.168.1.60", output)
        self.assertIn("Press v", output)

    def test_same_address_names_and_public_addresses_are_fine(self):
        for saved in ["192.168.1.60:51820", "home.example.net:51820", "93.184.216.34:51820", ""]:
            with self.subTest(saved=saved):
                self.assertEqual(self.check_address(saved, "192.168.1.60"), "")
        self.assertEqual(self.check_address("192.168.1.50:51820", ""), "")

    def set_up(self, answer, saved="", show_status=0):
        self.fake_helper("exec sleep 30\n")
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, show_status)

        with patch.object(main.Loopback, "savedEndpoint", return_value=saved), \
                patch.object(main, "LanAddress", return_value="192.168.1.60"), \
                patch.object(main, "getAnswer", return_value=answer) as ask, \
                patch.object(main.subprocess, "run", side_effect=run), \
                patch.object(main, "FirewallHint") as hint, \
                patch.object(main.Loopback, "start") as start:
            self.loopback.setUp()
        return calls, ask, start, hint

    def test_v_suggests_this_computers_address_and_shows_the_tunnel(self):
        calls, ask, start, hint = self.set_up("")
        self.assertIn("[192.168.1.60:51820]", ask.call_args.args[0])
        self.assertEqual(calls, [[str(self.helper), "show", str(self.state), "192.168.1.60:51820"]])
        start.assert_called_once_with()
        hint.assert_called_once_with(main.LOOPBACK_PORT)
        output = self.output.getvalue()
        self.assertIn("Create from QR code", output)
        self.assertIn("Turn LocalDevVPN off", output)
        self.assertIn("forward UDP port 51820", output)

    def test_v_keeps_the_saved_address_or_takes_a_new_one(self):
        calls, ask, _, _ = self.set_up("", saved="home.example.net:51820")
        self.assertIn("[home.example.net:51820]", ask.call_args.args[0])
        self.assertEqual(calls[0][-1], "home.example.net:51820")
        calls, _, _, _ = self.set_up(" 203.0.113.7 ")
        self.assertEqual(calls[0][-1], "203.0.113.7")

    def test_v_starts_nothing_when_the_helper_refuses_the_address(self):
        _, _, start, _ = self.set_up("not an address", show_status=1)
        start.assert_not_called()

    def test_v_without_the_helper(self):
        with patch.object(main, "LOOPBACK_HELPER_IS_AVAILABLE", False), patch.object(main, "ARCH", "armv7"):
            self.loopback.setUp()
        self.assertIn("isn't built for armv7", self.output.getvalue())
        self.output.truncate(0)
        self.loopback.setUp()  # Not downloaded
        self.assertIn("press u to download it", self.output.getvalue())

    def firewall(self, status, which="/usr/sbin/ufw"):
        result = subprocess.CompletedProcess([], 0, stdout=status)
        with patch.object(main.shutil, "which", return_value=which), \
                patch.object(main.subprocess, "run", return_value=result) as run:
            main.FirewallHint(51820)
        return self.output.getvalue(), run

    def test_firewall_hint_only_when_ufw_is_on_without_the_port(self):
        output, run = self.firewall("Status: active\n\nTo   Action   From\n22/tcp   ALLOW   Anywhere\n")
        self.assertIn("sudo ufw allow 51820/udp", output)
        run.assert_called_once_with(["sudo", "-n", "ufw", "status"], capture_output=True, text=True)
        for status in ["Status: inactive\n", "Status: active\n\n51820/udp    ALLOW    Anywhere\n",
                       "Status: active\n\n51820        ALLOW    Anywhere\n"]:
            with self.subTest(status=status):
                self.output.truncate(0)
                self.output.seek(0)
                self.assertEqual(self.firewall(status)[0], "")
        self.output.truncate(0)
        output, run = self.firewall("", which=None)
        self.assertEqual(output, "")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
