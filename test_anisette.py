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

CLIENT_INFO = "<MacBookPro13,3> <Mac OS X;10.12.6;16G29> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
USER_AGENT = "akd/1.0 CFNetwork/811.5.4 Darwin/16.7.0"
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
                send_json(conn, {"client_info": CLIENT_INFO, "user_agent": USER_AGENT})
            elif path == "/v3/get_headers" and method == "POST":
                request = json.loads(body)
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

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers=None, data=None, timeout=None, verify=None):
        self.calls.append((method, url, headers, verify))
        assert headers["X-Mme-Client-Info"] == CLIENT_INFO and headers["User-Agent"] == USER_AGENT
        assert verify and main.APPLE_ROOT_CA_PEM in Path(verify).read_text()
        if url.endswith("/lookup"):
            answer = {"urls": {"midStartProvisioning": START_URL, "midFinishProvisioning": FINISH_URL}}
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

    def test_identity_the_server_forgot_is_provisioned_again(self):
        server = self.server()
        main.AnisetteV3([server.url], self.state_path).anisette()
        server.provisioned.clear()
        answer = main.AnisetteV3([server.url], self.state_path).anisette()
        self.assertEqual(server.sessions, 2)
        self.assertTrue(answer["X-Apple-I-MD"].startswith("otp"))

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
        self.assertNotIn("adi_pb", json.loads(Path(self.state_path).read_text())[server.url])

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
