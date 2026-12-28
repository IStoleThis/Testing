import base64
import hashlib
import io
import json
import os
import plistlib
import socket
import struct
import tempfile
import threading
import unittest
import uuid
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import main

CLIENT_INFO = "<MacBookPro17,1> <Mac OS X;27.2.1;26B131> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
USER_AGENT = "akd/1.0 CFNetwork/3896.200.61 Darwin/27.2.0"
# What the public Mac servers report, which main.py replaces with ANISETTE_MODERN_CLIENT_INFO
LEGACY_CLIENT_INFO = "<MacBookPro13,3> <Mac OS X;10.12.6;16G29> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
LEGACY_USER_AGENT = "akd/1.0 CFNetwork/811.5.4 Darwin/16.7.0"
# What mac-ani.jkcoxson.com reports since December 2026, which Apple answers with HTTP 503
MACOS_CLIENT_INFO = "<Mac15,7> <macOS;27.0;26A5378j> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
MACOS_USER_AGENT = "akd/1.0 CFNetwork/808.1.4"
START_URL = "https://gsa.apple.com/grandslam/MidService/startMachineProvisioning"
FINISH_URL = "https://gsa.apple.com/grandslam/MidService/finishMachineProvisioning"
# Every field AltServer-Linux's AnisetteDataManager reads with jsonVal.at(), so a missing one makes it throw
ALTSERVER_KEYS = ["X-Apple-I-MD-M", "X-Apple-I-MD", "X-Apple-I-MD-LU", "X-Apple-I-MD-RINFO", "X-Mme-Device-Id",
                  "X-Apple-I-SRL-NO", "X-MMe-Client-Info", "X-Apple-I-Client-Time", "X-Apple-Locale", "X-Apple-I-TimeZone"]


def read_http_request(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            return None, {}, b""
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    request_line, *lines = head.decode().split("\r\n")
    headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines)}
    while len(body) < int(headers.get("content-length", 0)):
        body += conn.recv(65536)
    return request_line, headers, body


def send_json(conn, answer, status="200 OK"):
    body = json.dumps(answer).encode()
    conn.sendall(f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)


class ServerSocket:
    """The server side of a websocket: unmasked frames out, masked frames in."""

    def __init__(self, conn, headers):
        accept = base64.b64encode(hashlib.sha1((headers["sec-websocket-key"] + main.WebSocket.GUID).encode()).digest())
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        self.conn = conn
        self.buffer = b""

    def exactly(self, size):
        while len(self.buffer) < size:
            chunk = self.conn.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buffer += chunk
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def frame(self, opcode, payload, fin=True):
        length = len(payload)
        first = (0x80 if fin else 0) | opcode
        if length < 126:
            header = struct.pack("!BB", first, length)
        elif length < 1 << 16:
            header = struct.pack("!BBH", first, 126, length)
        else:
            header = struct.pack("!BBQ", first, 127, length)
        self.conn.sendall(header + payload)

    def send(self, answer):
        self.frame(0x1, json.dumps(answer).encode())

    def receive_frame(self):
        first, second = self.exactly(2)
        assert second & 0x80, "client frames must be masked"
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self.exactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.exactly(8))[0]
        mask = self.exactly(4)
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(self.exactly(length)))
        return first & 0x0F, payload

    def receive(self):
        """The next JSON message, or None when the client closed the session."""
        opcode, payload = self.receive_frame()
        if opcode == 0x8:
            return None
        assert opcode == 0x1, opcode
        return json.loads(payload)


class FakeV3Server:
    """Answers like an anisette v3 server (Dadoum's anisette-v3-server protocol) on 127.0.0.1."""

    def __init__(self, provisioning_result=None):
        self.provisioning_result = provisioning_result
        self.client_info, self.user_agent = CLIENT_INFO, USER_AGENT
        self.header_requests = []
        self.provisioned = {}
        self.sessions = 0
        self.otp_count = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self.serve, daemon=True).start()

    def close(self):
        self.sock.close()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn):
        with conn:
            request_line, headers, body = read_http_request(conn)
            if request_line is None:
                return
            method, path, _ = request_line.split(" ")
            if path == "/v3/client_info":
                send_json(conn, {"client_info": self.client_info, "user_agent": self.user_agent})
            elif path == "/v3/get_headers" and method == "POST":
                request = json.loads(body)
                self.header_requests.append(request)
                if self.provisioned.get(request["identifier"]) != request["adi_pb"]:
                    send_json(conn, {"result": "GetHeadersError", "message": "ADIOTPRequest failed: -45061"})
                    return
                self.otp_count += 1
                send_json(conn, {"result": "Headers", "X-Apple-I-MD": f"otp{self.otp_count}",
                                 "X-Apple-I-MD-M": "machine-id", "X-Apple-I-MD-RINFO": "17106176"})
            elif path == "/v3/provisioning_session" and headers.get("upgrade", "").lower() == "websocket":
                self.sessions += 1
                websocket = ServerSocket(conn, headers)
                # A ping in between, which the client must answer and skip
                websocket.frame(0x9, b"ping")
                websocket.send({"result": "GiveIdentifier"})
                opcode, payload = websocket.receive_frame()
                assert opcode == 0xA and payload == b"ping", (opcode, payload)
                identifier = websocket.receive()["identifier"]
                assert len(base64.b64decode(identifier)) == 16
                if self.provisioning_result:
                    websocket.send(self.provisioning_result)
                    return
                websocket.send({"result": "GiveStartProvisioningData"})
                spim = websocket.receive()
                if spim is None:
                    return
                assert spim == {"spim": "c3BpbQ=="}
                # A fragmented message with a 16-bit length, like a long cpim
                cpim = base64.b64encode(os.urandom(600)).decode()
                text = json.dumps({"result": "GiveEndProvisioningData", "cpim": cpim}).encode()
                websocket.frame(0x1, text[:100], fin=False)
                websocket.frame(0x0, text[100:])
                assert websocket.receive() == {"ptm": "cHRt", "tk": "dGs=:" + cpim[:8]}
                adi_pb = base64.b64encode(b"adi-" + base64.b64decode(identifier)).decode()
                self.provisioned[identifier] = adi_pb
                websocket.send({"result": "ProvisioningSuccess", "adi_pb": adi_pb})
                opcode, _ = websocket.receive_frame()
                assert opcode == 0x8
            else:
                send_json(conn, {"error": "not found"}, "404 Not Found")


class FakeApple:
    """Apple's lookup and machine provisioning endpoints, as main.requests.request sees them."""

    def __init__(self, client_info=CLIENT_INFO, user_agent=USER_AGENT, lookup=None):
        self.client_info, self.user_agent, self.lookup = client_info, user_agent, lookup
        self.calls = []

    def __call__(self, method, url, headers=None, data=None, timeout=None, verify=None):
        self.calls.append((method, url, headers, verify))
        assert (headers["X-Mme-Client-Info"], headers["User-Agent"]) == (self.client_info, self.user_agent), headers
        assert verify and main.APPLE_ROOT_CA_PEM in Path(verify).read_text()
        if url.endswith("/lookup"):
            answer = self.lookup or {"urls": {"midStartProvisioning": START_URL, "midFinishProvisioning": FINISH_URL}}
        elif url == START_URL:
            assert plistlib.loads(data) == {"Header": {}, "Request": {}}
            answer = {"Response": {"spim": "c3BpbQ==", "Status": {"ec": 0}}}
        elif url == FINISH_URL:
            cpim = plistlib.loads(data)["Request"]["cpim"]
            answer = {"Response": {"ptm": "cHRt", "tk": "dGs=:" + cpim[:8], "Status": {"ec": 0}}}
        else:
            raise AssertionError(url)
        return Mock(ok=True, status_code=200, content=plistlib.dumps(answer))


class AnisetteV3Tests(unittest.TestCase):
    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.object(main, "APPLE_CA_BUNDLE_PATH", str(self.root / "apple-ca-bundle.pem")))
        self.apple = FakeApple()
        self.context.enter_context(patch.object(main.requests, "request", self.apple))
        self.state_path = str(self.root / "anisette-v3.json")

    def server(self, **kwargs):
        server = FakeV3Server(**kwargs)
        self.addCleanup(server.close)
        return server

    def test_provisions_once_then_serves_fresh_one_time_passwords(self):
        server = self.server()
        provider = main.AnisetteV3([server.url], self.state_path)
        first = provider.anisette()
        second = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 1)
        self.assertEqual((first["X-Apple-I-MD"], second["X-Apple-I-MD"]), ("otp1", "otp2"))
        self.assertEqual([call[1] for call in self.apple.calls],
                         ["https://gsa.apple.com/grandslam/GsService2/lookup", START_URL, FINISH_URL])
        identity = json.loads(Path(self.state_path).read_text())[server.url]
        self.assertEqual(Path(self.state_path).stat().st_mode & 0o777, 0o600)
        identifier = base64.b64decode(identity["identifier"])
        self.assertEqual(server.provisioned[identity["identifier"]], identity["adi_pb"])
        # Apple saw the same identity during provisioning as AltServer sends when signing in
        self.assertEqual(first["X-Mme-Device-Id"], str(uuid.UUID(bytes=identifier)))
        self.assertEqual(first["X-Apple-I-MD-LU"], hashlib.sha256(identifier).hexdigest())
        self.assertEqual(self.apple.calls[0][2]["X-Mme-Device-Id"], first["X-Mme-Device-Id"])
        self.assertEqual(self.apple.calls[0][2]["X-Apple-I-MD-LU"], first["X-Apple-I-MD-LU"])

    def test_answer_has_everything_altserver_reads(self):
        answer = main.AnisetteV3([self.server().url], self.state_path).anisette()
        for key in ALTSERVER_KEYS:
            self.assertIsInstance(answer[key], str, key)
        self.assertEqual(answer["X-MMe-Client-Info"], CLIENT_INFO)
        self.assertEqual(answer["User-Agent"], USER_AGENT)
        self.assertEqual(answer["X-Apple-I-MD-M"], "machine-id")
        self.assertRegex(answer["X-Apple-I-Client-Time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(answer["X-Apple-I-MD-RINFO"].isdigit())

    def identifier(self, server):
        return json.loads(Path(self.state_path).read_text())[server.url]["identifier"]

    def serials(self):
        """The serial number each of Apple's set-up requests carried (None: no X-Apple-I-SRL-NO header)."""
        return [call[2].get("X-Apple-I-SRL-NO") for call in self.apple.calls]

    def test_set_up_sends_the_serial_apple_accepts_and_sign_in_sends_zero(self):
        server = self.server()
        answer = main.AnisetteV3([server.url], self.state_path).anisette()
        # Lookup, start and finish of the machine provisioning, as Sidelight 1.4.3 sends them
        self.assertEqual(self.serials(), ["C02000000000"] * 3)
        self.assertEqual(answer["X-Apple-I-SRL-NO"], "0")
        self.assertEqual(json.loads(Path(self.state_path).read_text())[server.url]["serial"], "C02000000000")

    def test_identity_apple_refused_is_replaced_with_a_new_one(self):
        server = self.server()
        provider = main.AnisetteV3([server.url], self.state_path)
        provider.anisette()
        refused = self.identifier(server)
        answer = provider.reset()
        self.assertEqual(server.sessions, 2)
        self.assertNotEqual(self.identifier(server), refused)
        self.assertNotIn(refused, server.header_requests[-1]["identifier"])
        self.assertEqual(answer["X-Mme-Device-Id"],
                         str(uuid.UUID(bytes=base64.b64decode(self.identifier(server)))))
        self.assertEqual(self.serials(), ["C02000000000"] * 6)
        self.assertIn("Apple refused this computer's anisette identity", self.output.getvalue())
        # The new identity is kept for the next run
        self.assertEqual(main.AnisetteV3([server.url], self.state_path).anisette()["X-Mme-Device-Id"],
                         answer["X-Mme-Device-Id"])
        self.assertEqual(server.sessions, 2)

    def test_after_two_refused_identities_new_ones_are_set_up_without_the_serial(self):
        server = self.server()
        provider = main.AnisetteV3([server.url], self.state_path)
        provider.anisette()
        provider.reset()
        provider.reset()
        self.assertEqual(server.sessions, 3)
        self.assertEqual(self.serials(), ["C02000000000"] * 6 + [None] * 3)
        self.assertEqual(json.loads(Path(self.state_path).read_text())[server.url]["serial"], "")

    def test_reset_before_any_anisette_data_sets_up_an_identity(self):
        server = self.server()
        answer = main.AnisetteV3([server.url], self.state_path).reset()
        self.assertEqual(server.sessions, 1)
        self.assertTrue(answer["X-Apple-I-MD"].startswith("otp"))

    def test_identity_the_server_forgot_is_replaced(self):
        server = self.server()
        main.AnisetteV3([server.url], self.state_path).anisette()
        first = self.identifier(server)
        server.provisioned.clear()
        answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 2)
        self.assertTrue(answer["X-Apple-I-MD"].startswith("otp"))
        # Like AltServer: a new identity, not the old identifier provisioned again
        self.assertNotEqual(self.identifier(server), first)

    def test_new_identity_when_the_client_info_changes(self):
        server = self.server()
        main.AnisetteV3([server.url], self.state_path).anisette()
        first = self.identifier(server)
        server.client_info = CLIENT_INFO.replace("26B131", "26C60")
        self.apple.client_info = server.client_info
        answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 2)
        self.assertNotEqual(self.identifier(server), first)
        self.assertEqual(answer["X-MMe-Client-Info"], server.client_info)
        self.assertEqual(json.loads(Path(self.state_path).read_text())[server.url]["client_info"], server.client_info)
        self.assertIn("set up for different client info, setting up a new one", self.output.getvalue())
        # Same client info again: the identity is kept
        main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 2)

    def test_identity_from_before_client_info_was_recorded_is_replaced(self):
        server = self.server()
        main.AnisetteV3([server.url], self.state_path).anisette()
        state = json.loads(Path(self.state_path).read_text())
        old = state[server.url]
        del old["client_info"]
        Path(self.state_path).write_text(json.dumps(state))
        main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 2)
        self.assertNotEqual(self.identifier(server), old["identifier"])

    def test_legacy_server_profile_is_replaced_before_provisioning_and_sign_in(self):
        server = self.server()
        server.client_info, server.user_agent = LEGACY_CLIENT_INFO, LEGACY_USER_AGENT
        self.apple.client_info, self.apple.user_agent = main.ANISETTE_MODERN_CLIENT_INFO, main.ANISETTE_MODERN_USER_AGENT
        with patch.dict(os.environ):
            os.environ.pop("ALTSERVER_ANISETTE_CLIENT_INFO", None)
            os.environ.pop("ALTSERVER_ANISETTE_USER_AGENT", None)
            answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual((answer["X-MMe-Client-Info"], answer["User-Agent"]),
                         (main.ANISETTE_MODERN_CLIENT_INFO, main.ANISETTE_MODERN_USER_AGENT))
        self.assertEqual(len(self.apple.calls), 3)

    def test_macos_server_profile_is_replaced_before_provisioning_and_sign_in(self):
        server = self.server()
        server.client_info, server.user_agent = MACOS_CLIENT_INFO, MACOS_USER_AGENT
        self.apple.client_info, self.apple.user_agent = main.ANISETTE_MODERN_CLIENT_INFO, main.ANISETTE_MODERN_USER_AGENT
        with patch.dict(os.environ):
            os.environ.pop("ALTSERVER_ANISETTE_CLIENT_INFO", None)
            os.environ.pop("ALTSERVER_ANISETTE_USER_AGENT", None)
            answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual((answer["X-MMe-Client-Info"], answer["User-Agent"]),
                         (main.ANISETTE_MODERN_CLIENT_INFO, main.ANISETTE_MODERN_USER_AGENT))
        self.assertEqual(len(self.apple.calls), 3)

    def test_identity_set_up_as_the_refused_mac_is_replaced(self):
        # The state a failed attempt with mac-ani's new client info left behind
        server = self.server()
        with patch.object(main.AnisetteV3, "authenticationInfo", staticmethod(lambda info: dict(info))):
            server.client_info = self.apple.client_info = MACOS_CLIENT_INFO
            main.AnisetteV3([server.url], self.state_path).anisette()
        self.apple.client_info, self.apple.user_agent = main.ANISETTE_MODERN_CLIENT_INFO, main.ANISETTE_MODERN_USER_AGENT
        server.user_agent = MACOS_USER_AGENT
        answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(answer["X-MMe-Client-Info"], main.ANISETTE_MODERN_CLIENT_INFO)
        self.assertEqual(server.sessions, 2)
        self.assertEqual(json.loads(Path(self.state_path).read_text())[server.url]["client_info"],
                         main.ANISETTE_MODERN_CLIENT_INFO)

    def test_which_macs_apple_refuses(self):
        refused = [MACOS_CLIENT_INFO, LEGACY_CLIENT_INFO,
                   "<MacBookPro13,2> <macOS;13.1;22C65> <com.apple.AuthKit/1 (com.apple.dt.Xcode/3594.4.19)>",
                   "<MacBookPro18,3> <macOS;26.6;25F84> <com.apple.AuthKit/1 (com.apple.akd/1.0)>",
                   "<iMac21,1> <Mac OS X;10.15.7;19H2> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"]
        accepted = [CLIENT_INFO, main.ANISETTE_MODERN_CLIENT_INFO,
                    "<MacBookPro17,1> <Mac OS X;26.6;25F84> <com.apple.AuthKit/1 (com.apple.akd/1.0)>",
                    "<iMac21,1> <Mac OS X;11.0;20A2411> <com.apple.AuthKit/1 (com.apple.akd/1.0)>",
                    "something else entirely"]
        for client_info in refused:
            with self.subTest(client_info=client_info):
                self.assertTrue(main.AnisetteV3.isRefusedMac(client_info))
        for client_info in accepted:
            with self.subTest(client_info=client_info):
                self.assertFalse(main.AnisetteV3.isRefusedMac(client_info))

    def test_an_accepted_mac_keeps_the_servers_user_agent(self):
        info = {"client_info": CLIENT_INFO, "user_agent": "akd/1.0 CFNetwork/808.1.4"}
        with patch.dict(os.environ):
            os.environ.pop("ALTSERVER_ANISETTE_CLIENT_INFO", None)
            os.environ.pop("ALTSERVER_ANISETTE_USER_AGENT", None)
            self.assertEqual(main.AnisetteV3.authenticationInfo(info), info)

    def test_resync_goes_to_the_server_that_made_the_data(self):
        server = self.server()
        provider = main.AnisetteV3([server.url], self.state_path)
        first = provider.anisette()
        provider.anisette(sim="c2ltLWRhdGE=")
        request = server.header_requests[-1]
        self.assertEqual(request["sim"], "c2ltLWRhdGE=")
        self.assertEqual((request["device_id"], request["md_lu"]), (first["X-Mme-Device-Id"], first["X-Apple-I-MD-LU"]))
        self.assertNotIn("sim", server.header_requests[0])

    def test_provisioning_urls_must_be_apples(self):
        self.apple.lookup = {"urls": {"midStartProvisioning": "https://evil.example/start", "midFinishProvisioning": FINISH_URL}}
        with self.assertRaises(main.AnisetteError) as raised:
            main.AnisetteV3([self.server().url], self.state_path).anisette()
        self.assertIn("unexpected provisioning URL", str(raised.exception))

    def test_next_server_is_used_when_one_is_down(self):
        down = socket.socket()
        down.bind(("127.0.0.1", 0))
        down_url = f"http://127.0.0.1:{down.getsockname()[1]}"
        down.close()
        server = self.server()
        provider = main.AnisetteV3([down_url, server.url], self.state_path)
        self.assertEqual(provider.anisette()["X-MMe-Client-Info"], CLIENT_INFO)
        self.assertEqual(provider.server, server.url)
        self.assertIn(f"Anisette data from {server.url}", self.output.getvalue())

    def test_provisioning_errors_name_every_server(self):
        server = self.server(provisioning_result={"result": "StartProvisioningError", "message": "ADI error -45054"})
        with self.assertRaises(main.AnisetteError) as raised:
            main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertIn("ADI error -45054", str(raised.exception))
        self.assertIn(server.url, str(raised.exception))
        # Nothing is kept from a provisioning that failed
        self.assertFalse(Path(self.state_path).exists())

    def test_apple_refusing_to_provision_is_reported(self):
        def refuse(method, url, **kwargs):
            if url == START_URL:
                return Mock(ok=True, status_code=200, content=plistlib.dumps(
                    {"Response": {"Status": {"ec": -45061, "em": "Machine provisioning failed"}}}))
            return self.apple(method, url, **kwargs)
        with patch.object(main.requests, "request", refuse):
            with self.assertRaises(main.AnisetteError) as raised:
                main.AnisetteV3([self.server().url], self.state_path).anisette()
        self.assertIn("Machine provisioning failed", str(raised.exception))

    def test_custom_server_from_the_environment(self):
        with patch.dict(os.environ, {"ALTSERVER_ANISETTE_V3_SERVER": "https://anisette.example/"}):
            self.assertEqual(main.AnisetteV3Servers(), ("https://anisette.example",))
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ALTSERVER_ANISETTE_V3_SERVER", None)
            self.assertEqual(main.AnisetteV3Servers(), main.ANISETTE_V3_SERVERS)


class AnisetteBridgeTests(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.dict(os.environ))

    def bridge(self, provider):
        bridge = main.AnisetteBridge(provider)
        self.addCleanup(bridge.kill)
        return bridge

    def test_altserver_gets_the_provider_answer(self):
        provider = Mock(anisette=Mock(return_value={"X-Apple-I-MD": "otp", "User-Agent": USER_AGENT}))
        bridge = self.bridge(provider)
        self.assertEqual(os.environ["ALTSERVER_ANISETTE_SERVER"], bridge.url)
        response = requests.get(bridge.url, headers={"User-Agent": "Xcode"}, timeout=5)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"X-Apple-I-MD": "otp", "User-Agent": USER_AGENT})
        provider.anisette.assert_called_with(sim=None)
        # AltServer asks for a resync with ?sim= (URL encoded)
        requests.get(bridge.url + "/?sim=c2lt%2BZGF0YQ%3D%3D", timeout=5)
        provider.anisette.assert_called_with(sim="c2lt+ZGF0YQ==")

    def test_altserver_asks_for_a_new_identity_after_apple_refused_one(self):
        provider = Mock(reset=Mock(return_value={"X-Apple-I-MD": "new-otp"}))
        response = requests.get(self.bridge(provider).url + "/?reset=1", timeout=5)
        self.assertEqual((response.status_code, response.json()), (200, {"X-Apple-I-MD": "new-otp"}))
        provider.reset.assert_called_once_with()
        provider.anisette.assert_not_called()

    def test_a_new_identity_that_cannot_be_set_up_is_reported(self):
        provider = Mock(reset=Mock(side_effect=main.AnisetteError("no anisette server worked (x : down)")))
        bridge = self.bridge(provider)
        self.assertEqual(requests.get(bridge.url + "/?reset=1", timeout=5).status_code, 502)
        bridge.reset()
        self.assertIn("Could not set up a new anisette identity : no anisette server worked", self.output.getvalue())

    def test_failure_is_shown_in_the_terminal(self):
        provider = Mock(anisette=Mock(side_effect=main.AnisetteError("no anisette server worked (x : down)")))
        response = requests.get(self.bridge(provider).url, timeout=5)
        self.assertEqual(response.status_code, 502)
        self.assertIn("Could not get anisette data, so Apple sign-in will fail : no anisette server worked",
                      self.output.getvalue())

    def test_end_to_end_with_a_fake_v3_server(self):
        with tempfile.TemporaryDirectory() as root, patch.object(main.requests, "request", FakeApple()), \
                patch.object(main, "APPLE_CA_BUNDLE_PATH", os.path.join(root, "bundle.pem")):
            server = FakeV3Server()
            self.addCleanup(server.close)
            bridge = self.bridge(main.AnisetteV3([server.url], os.path.join(root, "state.json")))
            answers = [requests.get(bridge.url, timeout=10).json() for _ in range(2)]
        self.assertEqual([answer["X-Apple-I-MD"] for answer in answers], ["otp1", "otp2"])
        self.assertEqual(server.sessions, 1)


class WebSocketTests(unittest.TestCase):
    def test_large_messages_both_ways(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        received = []
        big = "x" * 70000

        def serve():
            conn, _ = listener.accept()
            with conn:
                _, headers, _ = read_http_request(conn)
                websocket = ServerSocket(conn, headers)
                received.append(websocket.receive_frame())
                websocket.frame(0x1, big.encode())
                websocket.frame(0x8, struct.pack("!H", 1000))
                received.append(websocket.receive_frame())

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        websocket = main.WebSocket(f"ws://127.0.0.1:{listener.getsockname()[1]}/v3/provisioning_session")
        websocket.sendText(big)
        self.assertEqual(websocket.receiveText(), big)
        self.assertIsNone(websocket.receiveText())
        websocket.sock.close()
        thread.join(5)
        self.assertEqual(received[0], (0x1, big.encode()))
        self.assertEqual(received[1][0], 0x8)

    def test_handshake_must_be_accepted(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)

        def serve():
            conn, _ = listener.accept()
            with conn:
                read_http_request(conn)
                send_json(conn, {"error": "no websocket here"}, "404 Not Found")

        threading.Thread(target=serve, daemon=True).start()
        with self.assertRaises(main.AnisetteError) as raised:
            main.WebSocket(f"ws://127.0.0.1:{listener.getsockname()[1]}/")
        self.assertIn("404", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
