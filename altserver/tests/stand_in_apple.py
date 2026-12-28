"""Signs in with a built AltServer against stand-ins for Apple's GrandSlam and for main.py's anisette bridge, and checks
what AltServer sent and how it recovered.

Usage (as root: it listens on port 443 and gsa.apple.com must point to 127.0.0.1 in /etc/hosts):
    python3 stand_in_apple.py ./AltServer-x86_64

The stand-in GrandSlam refuses the first anisette identity with -29004 ("possible environment mismatch"), as Apple has
refused most new identities since 22 December 2026. AltServer should ask the bridge for a new identity (GET
/?reset=1), sign in again with it 12 seconds later, and name Xcode in its requests. The second sign-in ends at the
password step with a wrong-password answer, since nothing here can check SRP.
"""
import json
import os
import plistlib
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

requests_seen = []
resets = []
lock = threading.Lock()


def record(entry):
    with lock:
        requests_seen.append(entry)


class GrandSlam(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        request = plistlib.loads(body)["Request"]
        cpd = request.get("cpd") or {}
        operation = request.get("o")
        if operation == "init" and cpd.get("X-Mme-Device-Id", "").endswith("-0"):
            status = {"ec": -29004, "hsc": 433, "em": "This action could not be completed due to possible environment mismatch."}
            answer = {"Status": status}
        elif operation == "init":
            answer = {"Status": {"ec": 0, "em": "", "hsc": 200}, "sp": "s2k", "c": "challenge", "s": os.urandom(16),
                      "i": 1000, "B": os.urandom(256)}
        else:
            answer = {"Status": {"ec": -20101, "em": "Your Apple ID or password was entered incorrectly.", "hsc": 200}}
        record({"o": operation, "headers": dict(self.headers.items()), "cpd": cpd,
                "ec": answer["Status"]["ec"]})
        payload = plistlib.dumps({"Response": answer}, fmt=plistlib.FMT_XML)
        self.send_response(200)
        self.send_header("Content-Type", "text/x-xml-plist")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class Bridge(BaseHTTPRequestHandler):
    """Like main.py's AnisetteBridge: v1 anisette JSON, a new identity after GET /?reset=1."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if "reset=1" in self.path:
            resets.append(time.time())
        identity = len(resets)
        answer = {
            "X-Apple-I-Client-Time": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "X-Apple-I-MD": f"one-time-password-{time.time()}",
            "X-Apple-I-MD-M": f"machine-{identity}",
            "X-Apple-I-MD-RINFO": "17106176",
            "X-Apple-I-MD-LU": "5c1e4b1fa3a7f2b6d0c9e8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7",
            "X-Apple-I-SRL-NO": "0",
            "X-MMe-Client-Info": "<MacBookPro17,1> <Mac OS X;27.2.1;26B131> <com.apple.AuthKit/1 (com.apple.akd/1.0)>",
            "X-Apple-I-TimeZone": "UTC",
            "X-Apple-Locale": "en_US",
            "X-Mme-Device-Id": f"0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0-{identity}",
            "User-Agent": "akd/1.0 CFNetwork/3896.200.61 Darwin/27.2.0",
        }
        payload = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main():
    altserver = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as work:
        cert, key = os.path.join(work, "cert.pem"), os.path.join(work, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                        "-days", "1", "-subj", "/CN=gsa.apple.com"], check=True, capture_output=True)
        grandslam = ThreadingHTTPServer(("127.0.0.1", 443), GrandSlam)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        grandslam.socket = context.wrap_socket(grandslam.socket, server_side=True)
        bridge = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
        serve(grandslam)
        serve(bridge)
        assert socket.gethostbyname("gsa.apple.com") == "127.0.0.1", "gsa.apple.com must point to 127.0.0.1"

        ipa = os.path.join(work, "app.ipa")
        open(ipa, "wb").close()
        environment = {"PATH": "/usr/bin:/bin", "HOME": work, "TMPDIR": work,
                       "ALTSERVER_ANISETTE_SERVER": f"http://127.0.0.1:{bridge.server_address[1]}"}
        started = time.time()
        result = subprocess.run([altserver, "-u", "00008030-001A2B3C4D5E602E", "-a", "test@example.com",
                                 "-p", "password", ipa], env=environment, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, errors="replace", timeout=180, cwd=work)
        log = result.stdout + result.stderr
        elapsed = time.time() - started

    checks = []

    def check(condition, what):
        checks.append((bool(condition), what))

    inits = [entry for entry in requests_seen if entry["o"] == "init"]
    completes = [entry for entry in requests_seen if entry["o"] == "complete"]
    check("GrandSlam error -29004 (hsc 433)" in log, "AltServer logged Apple's -29004")
    check(len(resets) == 1, f"AltServer asked for a new identity once (asked {len(resets)} times)")
    check("Asked the anisette server for a new identity: HTTP 200" in log, "AltServer logged the new identity")
    check("filesystem error" not in log and "iTunes" not in log, "no Windows adi folder error")
    check([entry["ec"] for entry in inits] == [-29004, 0], f"init refused, then accepted ({[e['ec'] for e in inits]})")
    check(len(inits) == 2 and inits[1]["cpd"].get("X-Mme-Device-Id", "").endswith("-1"),
          "the second sign-in used the new identity")
    check(len(completes) == 1, f"one password proof was sent ({len(completes)})")
    check("Your Apple ID or password was entered incorrectly." in log, "the sign-in ended with Apple's answer")
    check(elapsed >= 12, f"AltServer waited before signing in again ({elapsed:.0f} s)")
    for entry in requests_seen:
        check(entry["cpd"].get("capp") == "Xcode", f"{entry['o']}: cpd names Xcode")
        check(entry["headers"].get("X-Apple-Client-App-Name") == "Xcode", f"{entry['o']}: X-Apple-Client-App-Name")
        check(entry["headers"].get("X-Apple-I-Client-Bundle-Id") == "com.apple.dt.Xcode",
              f"{entry['o']}: X-Apple-I-Client-Bundle-Id")

    failed = [what for passed, what in checks if not passed]
    for passed, what in checks:
        print(("ok      " if passed else "FAILED  ") + what)
    if failed:
        print("\nAltServer's output:\n" + log)
        sys.exit(1)
    print(f"\nAll {len(checks)} checks passed ({elapsed:.0f} s)")


if __name__ == "__main__":
    main()
