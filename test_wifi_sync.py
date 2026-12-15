import datetime
import io
import os
import plistlib
import socket
import ssl
import struct
import tempfile
import threading
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import main

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
except ImportError:  # only needed to make test certificates
    x509 = None

UDID = "00008110-000A45D414D2801E"
OTHER_UDID = "00008030-0011223344556677"


def make_certificate(name, key, issuer_name=None, issuer_key=None, ca=False):
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer_name)]) if issuer_name else subject
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                   .not_valid_after(now + datetime.timedelta(days=30))
                   .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
                   .sign(issuer_key or key, hashes.SHA256()))
    return certificate.public_bytes(serialization.Encoding.PEM)


def key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                             serialization.NoEncryption())


class FakePhone:
    """usbmuxd plus the phone's lockdownd: answers ListDevices, ReadPairRecord and Connect, then speaks lockdown."""

    def __init__(self, directory, wifi_on=False, trusted=True, network_address=None):
        root_key, host_key, device_key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(3))
        self.root_certificate = make_certificate("Root", root_key, ca=True)
        self.pair_record = {
            "HostID": "5E1D1D7A-0B3C-4C39-9A2B-7A3E2A1D0C11", "SystemBUID": "8C2C9E4A-55B1-4C6B-8D1E-1F2A3B4C5D6E",
            "HostCertificate": make_certificate("Host", host_key, "Root", root_key),
            "HostPrivateKey": key_pem(host_key), "RootCertificate": self.root_certificate,
        }
        self.device_certificate, self.device_key = make_certificate("Device", device_key), key_pem(device_key)
        self.wifi_on, self.trusted, self.network_address = wifi_on, trusted, network_address
        self.connects, self.requests = [], []
        self.path = os.path.join(directory, "usbmuxd")
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(self.path)
        self.listener.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()
        # lockdownd over Wi-Fi: what AltServer connects to, at the address netmuxd lists
        self.tcp_listener = socket.socket()
        self.tcp_listener.bind(("127.0.0.1", 0))
        self.tcp_listener.listen(8)
        self.tcp_port = self.tcp_listener.getsockname()[1]
        threading.Thread(target=self.serve_tcp, daemon=True).start()

    def close(self):
        self.listener.close()
        self.tcp_listener.close()

    def serve_tcp(self):
        while True:
            try:
                conn, _ = self.tcp_listener.accept()
            except OSError:
                return
            threading.Thread(target=self.handle_tcp, args=(conn,), daemon=True).start()

    def handle_tcp(self, conn):
        try:
            conn = self.lockdown(conn)
        except (ConnectionError, OSError, ssl.SSLError):
            pass
        finally:
            conn.close()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    @staticmethod
    def exactly(sock, size):
        data = b""
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return data

    def reply(self, conn, tag, answer):
        payload = plistlib.dumps(answer)
        conn.sendall(struct.pack("<IIII", 16 + len(payload), 1, 8, tag) + payload)

    def handle(self, conn):
        try:
            while True:
                length, version, message, tag = struct.unpack("<IIII", self.exactly(conn, 16))
                assert (version, message) == (1, 8), (version, message)
                request = plistlib.loads(self.exactly(conn, length - 16))
                kind = request["MessageType"]
                if kind == "ListDevices":
                    self.reply(conn, tag, {"DeviceList": [
                        {"DeviceID": 3, "MessageType": "Attached",
                         "Properties": {"ConnectionType": "USB", "DeviceID": 3, "SerialNumber": UDID}},
                        {"DeviceID": 9, "MessageType": "Attached",
                         "Properties": {"ConnectionType": "Network", "DeviceID": 9, "SerialNumber": OTHER_UDID}}]
                        + ([{"DeviceID": 11, "MessageType": "Attached",
                             "Properties": {"ConnectionType": "Network", "DeviceID": 11, "SerialNumber": UDID,
                                            "NetworkAddress": self.network_address}}]
                           if self.network_address is not None else [])})
                elif kind == "ReadPairRecord":
                    if request["PairRecordID"] == UDID:
                        self.reply(conn, tag, {"PairRecordData": plistlib.dumps(self.pair_record)})
                    else:
                        self.reply(conn, tag, {"MessageType": "Result", "Number": 2})
                elif kind == "Connect":
                    self.connects.append((request["DeviceID"], request["PortNumber"]))
                    self.reply(conn, tag, {"MessageType": "Result", "Number": 0})
                    conn = self.lockdown(conn)
                    return
        except (ConnectionError, OSError, ssl.SSLError):
            pass
        finally:
            conn.close()

    def lockdown(self, sock):
        def receive():
            length = struct.unpack(">I", self.exactly(sock, 4))[0]
            request = plistlib.loads(self.exactly(sock, length))
            self.requests.append(request)
            return request

        def send(answer):
            payload = plistlib.dumps(answer)
            sock.sendall(struct.pack(">I", len(payload)) + payload)

        assert receive()["Request"] == "QueryType"
        send({"Request": "QueryType", "Type": "com.apple.mobile.lockdown"})
        start = receive()
        if not self.trusted or start.get("HostID") != self.pair_record["HostID"]:
            send({"Request": "StartSession", "Error": "InvalidHostID"})
            return sock
        send({"Request": "StartSession", "SessionID": "SESSION", "EnableSessionSSL": True})
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "device.pem")
            Path(path).write_bytes(self.device_certificate + self.device_key)
            context.load_cert_chain(path)
        # Like the phone: only this computer's host certificate (signed by its root) is accepted
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cadata=self.root_certificate.decode())
        sock = context.wrap_socket(sock, server_side=True)
        while True:
            request = receive()
            if request["Request"] == "GetValue" and "Domain" not in request:
                values = {"DeviceName": "Fake iPhone", "ProductVersion": "26.7.3"}
                send({"Request": "GetValue", "Key": request["Key"], "Value": values.get(request["Key"], "")})
            elif request["Request"] == "GetValue":
                send({"Request": "GetValue", "Domain": request["Domain"], "Key": request["Key"], "Value": self.wifi_on})
            elif request["Request"] == "SetValue":
                assert (request["Domain"], request["Key"]) == ("com.apple.mobile.wireless_lockdown", "EnableWifiConnections")
                self.wifi_on = request["Value"]
                send({"Request": "SetValue"})
            elif request["Request"] == "StopSession":
                send({"Request": "StopSession"})
                return sock


@unittest.skipIf(x509 is None, "needs the cryptography package to make test certificates")
class WifiSyncTests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.directory = self.context.enter_context(tempfile.TemporaryDirectory())
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))

    def phone(self, **kwargs):
        phone = FakePhone(self.directory, **kwargs)
        self.addCleanup(phone.close)
        self.context.enter_context(patch.object(main, "USBMUXD_SOCKET_PATH", phone.path))
        return phone

    def test_turns_wifi_sync_on_over_usb(self):
        phone = self.phone()
        self.assertEqual(main.EnableWifiSync(), {UDID: "turned on"})
        self.assertTrue(phone.wifi_on)
        # lockdownd's port, in network byte order like libusbmuxd sends it
        self.assertEqual(phone.connects, [(3, socket.htons(62078))])
        start = next(request for request in phone.requests if request["Request"] == "StartSession")
        self.assertEqual((start["HostID"], start["SystemBUID"]),
                         (phone.pair_record["HostID"], phone.pair_record["SystemBUID"]))
        self.assertEqual(phone.requests[-1]["Request"], "StopSession")

    def test_leaves_it_alone_when_it_is_on(self):
        phone = self.phone(wifi_on=True)
        self.assertEqual(main.EnableWifiSync(), {UDID: "on"})
        self.assertNotIn("SetValue", [request["Request"] for request in phone.requests])

    def test_phone_that_no_longer_trusts_this_computer(self):
        phone = self.phone(trusted=False)
        result = main.EnableWifiSync()[UDID]
        self.assertIn("no longer trusts this computer", result)
        self.assertFalse(phone.wifi_on)

    def test_only_the_requested_phones(self):
        phone = self.phone()
        self.assertEqual(main.EnableWifiSync([OTHER_UDID]), {})
        self.assertEqual(phone.connects, [])

    def test_no_muxer_running(self):
        with patch.object(main, "USBMUXD_SOCKET_PATH", os.path.join(self.directory, "missing")):
            self.assertEqual(main.EnableWifiSync(), {})

    def test_finds_phones_listed_over_the_network(self):
        phone = self.phone()
        self.context.enter_context(patch.object(main, "NETMUXD_SOCKET_PATH", phone.path))
        # The fake muxer lists OTHER_UDID over the network and UDID over USB only
        self.assertEqual(main.WaitForWifiDevices([OTHER_UDID.replace("-", "").lower()], timeout=0),
                         {OTHER_UDID.replace("-", "").lower()})
        with patch.object(main.time, "sleep"):
            self.assertEqual(main.WaitForWifiDevices([UDID, OTHER_UDID], timeout=0), {OTHER_UDID})

    def test_network_address_is_read_like_altserver_reads_it(self):
        bsd_v4 = bytes([0x10, 0x02, 0, 0, 192, 168, 1, 23]) + bytes(120)
        bsd_v6 = bytes([0x1C, 0x1E, 0, 0, 0, 0, 0, 0]) + socket.inet_pton(socket.AF_INET6, "fd00::17") + bytes(104)
        linux_v4 = bytes([0x02, 0x00, 0, 0, 192, 168, 1, 23]) + bytes(120)
        self.assertEqual(main.NetworkAddress(bsd_v4), "192.168.1.23")
        self.assertEqual(main.NetworkAddress(bsd_v6), "fd00::17")
        # netmuxd's own build on Linux: AltServer's libimobiledevice rejects it ("Unsupported address family")
        self.assertIsNone(main.NetworkAddress(linux_v4))
        self.assertIsNone(main.NetworkAddress(b""))
        self.assertIsNone(main.NetworkAddress(None))

    def wifi_phone(self, address):
        phone = self.phone(network_address=address)
        self.context.enter_context(patch.object(main, "NETMUXD_SOCKET_PATH", phone.path))
        return phone

    def test_connects_over_wifi_like_altserver(self):
        phone = self.wifi_phone(bytes([0x10, 0x02, 0, 0, 127, 0, 0, 1]) + bytes(120))
        self.assertEqual(main.CheckWifiConnection(UDID, port=phone.tcp_port), "")
        self.assertEqual(main.WifiDeviceValue(UDID, "DeviceName", port=phone.tcp_port), "Fake iPhone")
        # Straight to the phone, not through the muxer
        self.assertEqual(phone.connects, [])
        self.assertIn({"Label": "AltServer-Linux-PyScript", "Request": "GetValue", "Key": "DeviceName"}, phone.requests)

    def test_address_altserver_cannot_read_is_reported(self):
        phone = self.wifi_phone(bytes([0x02, 0x00, 0, 0, 127, 0, 0, 1]) + bytes(120))
        problem = main.CheckWifiConnection(UDID, port=phone.tcp_port)
        self.assertIn("layout AltServer can't read", problem)
        self.assertEqual(main.WifiDeviceValue(UDID, "DeviceName", port=phone.tcp_port), "")

    def test_phone_that_refuses_the_connection(self):
        self.wifi_phone(bytes([0x10, 0x02, 0, 0, 127, 0, 0, 1]) + bytes(120))
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            closed_port = unused.getsockname()[1]
        self.assertIn("refused", main.CheckWifiConnection(UDID, port=closed_port).lower())

    def test_phone_that_no_longer_trusts_this_computer_over_wifi(self):
        phone = self.wifi_phone(bytes([0x10, 0x02, 0, 0, 127, 0, 0, 1]) + bytes(120))
        phone.trusted = False
        self.assertEqual(main.CheckWifiConnection(UDID, port=phone.tcp_port), "InvalidHostID")

    def test_phone_not_listed_over_wifi(self):
        self.wifi_phone(None)
        self.assertIn("doesn't list it over Wi-Fi", main.CheckWifiConnection(UDID, port=1))

    def test_report(self):
        main.ReportWifiSync({UDID: "turned on", OTHER_UDID: "on"}, {UDID: "iPhone", OTHER_UDID: "iPad"})
        self.assertIn("Turned on Wi-Fi sync on iPhone", self.output.getvalue())
        self.assertIn("Wi-Fi sync is on for iPad", self.output.getvalue())
        self.output.seek(0)
        self.output.truncate()
        main.ReportWifiSync({OTHER_UDID: "on"}, {OTHER_UDID: "iPad"}, quiet_when_on=True)
        self.assertEqual(self.output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
