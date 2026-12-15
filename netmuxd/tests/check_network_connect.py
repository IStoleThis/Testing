"""Checks that libimobiledevice can connect to a phone on the network through a netmuxd build.

AltServer-Linux's copy of libimobiledevice, like libimobiledevice 1.3.0's ideviceinfo, connects to a phone on the
network itself, at the address in the NetworkAddress that netmuxd lists, so that address has to be in the layout it
reads. This starts a fake phone (lockdownd with TLS on 127.0.0.1:62078 and a pairing record), runs netmuxd with it
added as a network device, and asks ideviceinfo for the phone's name.

Usage: python3 check_network_connect.py <netmuxd binary>    (needs ideviceinfo and python3-cryptography)
"""
import datetime
import os
import plistlib
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

UDID = "00008110-000A45D414D2801E"
NAME = "Fake iPhone"


def certificate(name, key, issuer_name=None, issuer_key=None, ca=False):
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer_name)]) if issuer_name else subject
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(issuer_key or key, hashes.SHA256())).public_bytes(serialization.Encoding.PEM)


def private_key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                             serialization.NoEncryption())


def exactly(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


class FakePhone:
    def __init__(self, storage):
        root_key, host_key, device_key = (rsa.generate_private_key(public_exponent=65537, key_size=2048)
                                          for _ in range(3))
        self.root = certificate("Root", root_key, ca=True)
        self.record = {"HostID": "5E1D1D7A-0B3C-4C39-9A2B-7A3E2A1D0C11",
                       "SystemBUID": "8C2C9E4A-55B1-4C6B-8D1E-1F2A3B4C5D6E",
                       "HostCertificate": certificate("Host", host_key, "Root", root_key),
                       "HostPrivateKey": private_key_pem(host_key), "RootCertificate": self.root,
                       "RootPrivateKey": private_key_pem(root_key),
                       "DeviceCertificate": certificate("Device", device_key, "Root", root_key),
                       # Like a pairing record from usbmuxd, which netmuxd needs to add the phone
                       "WiFiMACAddress": "aa:bb:cc:dd:ee:ff", "EscrowBag": b"\x00" * 16}
        with open(os.path.join(storage, UDID + ".plist"), "wb") as record:
            plistlib.dump(self.record, record)
        self.tls_identity = os.path.join(storage, "device-identity.pem")
        with open(self.tls_identity, "wb") as identity:
            identity.write(certificate("Device", device_key, "Root", root_key) + private_key_pem(device_key))
        self.requests = []
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 62078))
        self.listener.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.lockdown, args=(conn,), daemon=True).start()

    def lockdown(self, sock):
        def receive():
            return plistlib.loads(exactly(sock, struct.unpack(">I", exactly(sock, 4))[0]))

        def send(answer):
            payload = plistlib.dumps(answer)
            sock.sendall(struct.pack(">I", len(payload)) + payload)

        values = {"ProductVersion": "26.7.3", "DeviceName": NAME, "UniqueDeviceID": UDID, "DeviceClass": "iPhone"}
        try:
            while True:
                request = receive()
                kind = request.get("Request")
                self.requests.append(kind)
                if kind == "QueryType":
                    send({"Request": kind, "Type": "com.apple.mobile.lockdown"})
                elif kind == "GetValue" and request.get("Key") in values:
                    send({"Request": kind, "Key": request["Key"], "Value": values[request["Key"]]})
                elif kind == "StartSession":
                    if request.get("HostID") != self.record["HostID"]:
                        send({"Request": kind, "Error": "InvalidHostID"})
                        return
                    send({"Request": kind, "SessionID": "SESSION", "EnableSessionSSL": True})
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.load_cert_chain(self.tls_identity)
                    # Like the phone: only the host certificate from the pairing record is accepted
                    context.verify_mode = ssl.CERT_REQUIRED
                    context.load_verify_locations(cadata=self.root.decode())
                    sock = context.wrap_socket(sock, server_side=True)
                elif kind == "StopSession":
                    send({"Request": kind})
                    return
                else:
                    send({"Request": kind, "Error": "MissingValue"})
        except (ConnectionError, OSError, ssl.SSLError):
            pass
        finally:
            sock.close()


def add_device(socket_path):
    payload = plistlib.dumps({"MessageType": "AddDevice", "ConnectionType": "Network",
                              "ServiceName": "_apple-mobdev2._tcp.local", "IPAddress": "127.0.0.1",
                              "DeviceID": UDID})
    with socket.socket(socket.AF_UNIX) as mux:
        mux.settimeout(5)
        mux.connect(socket_path)
        mux.sendall(struct.pack("<IIII", 16 + len(payload), 1, 8, 1) + payload)
        mux.recv(4096)


def main(netmuxd):
    with tempfile.TemporaryDirectory() as directory:
        storage = os.path.join(directory, "lockdown")
        os.makedirs(storage)
        phone = FakePhone(storage)
        socket_path = os.path.join(directory, "netmuxd")
        log = open(os.path.join(directory, "netmuxd.log"), "w+")
        daemon = subprocess.Popen([netmuxd, "--disable-usb", "--disable-mdns", "--disable-heartbeat",
                                   "--socket-path", socket_path, "--plist-storage", storage],
                                  stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, RUST_LOG="info"))
        try:
            deadline = time.monotonic() + 10
            while not os.path.exists(socket_path) and time.monotonic() < deadline:
                time.sleep(0.1)
            add_device(socket_path)
            env = dict(os.environ, USBMUXD_SOCKET_ADDRESS="UNIX:" + socket_path)
            listed = subprocess.run(["idevice_id", "-n"], capture_output=True, text=True, env=env, timeout=30)
            result = subprocess.run(["ideviceinfo", "-n", "-u", UDID, "-k", "DeviceName"], capture_output=True,
                                    text=True, env=env, timeout=30)
        finally:
            daemon.terminate()
            daemon.wait(timeout=10)
            phone.listener.close()
            log.seek(0)
            netmuxd_log = log.read()
            log.close()
        print(f"idevice_id -n: {listed.stdout.strip() or listed.stderr.strip()}")
        print(f"ideviceinfo -n DeviceName: {result.stdout.strip() or result.stderr.strip()}")
        print(f"lockdownd requests: {phone.requests}")
        if UDID not in listed.stdout or result.stdout.strip() != NAME:
            print("netmuxd log:\n" + netmuxd_log)
            print("FAILED: libimobiledevice could not connect to the phone on the network through this netmuxd")
            return 1
        print("OK: libimobiledevice connected to the phone on the network through this netmuxd")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
