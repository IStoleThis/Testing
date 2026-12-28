import os
import re
import sys
import json
import time
import atexit
import shutil
import signal
import socket
import getpass
import datetime
import platform
import requests
import subprocess
import io
import tarfile
import tempfile
import base64
import hashlib
import plistlib
import ssl
import struct
import threading
import uuid
import http.server
import urllib.parse
import requests.certs
import ipaddress
import zipfile


# Developer settings
GITHUB_API_TOKEN = ""
headers = {'Authorization': 'token ' + GITHUB_API_TOKEN}
CUSTOM_HEADERS_ENABLED = False
DEBUGGING = False
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
HTTP_TIMEOUT = 30

# Repository this script updates itself from when it starts (and with the `u` option).
# If you fork this repository, point this at your fork, otherwise main.py is replaced with this one's.
SCRIPT_REPO = "IStoleThis/Testing"
SCRIPT_BRANCH = "rewrite"

# Latest successfully built AltStore with the Apple GrandSlam client identity fix.
ALTSTORE_PATCHED_REPO = SCRIPT_REPO
ALTSTORE_PATCHED_RELEASE_TAG = "altstore-patched"
ALTSTORE_PATCHED_ASSET = "AltStore-patched.ipa"

# AltServer
# NyaMisty's AltServer-Linux v0.0.5 is built on AltServer-Windows 1.5.0 (2022): apps it signs crash on launch on
# iOS 26.4 and later, and Apple's sign-in servers answer its requests with HTTP 503. This repository builds
# AltServer-Linux with the ldid from AltServer-Windows 1.7.4, the iOS 18 provisioning profile fix and the sign-in
# requests that work with Apple in December 2026 (see the altserver folder) and publishes it as a release. Keep ALTSERVER_RELEASE equal to
# RELEASE_TAG in altserver/versions.env. Architectures without a patched build still get v0.0.5.
ALTSERVER_REPO = "IStoleThis/Testing"
ALTSERVER_RELEASE = "altserver-ldid-1.7.4-r8"
PATCHED_ALTSERVER_ARCHS = ("x86_64", "aarch64")

# NETMUXD
# netmuxd's own x86_64 release crashes with "Illegal instruction" before it prints anything on processors without AVX
# (Atom, Celeron, Pentium Silver, and Core processors older than Haswell) and needs glibc 2.38 or newer, and on Linux
# it lists phones on the network with an address AltServer can't read, so AltServer can't connect to them. This
# repository builds the same version, patched, as static binaries that start on any x86-64 or ARMv8 processor (see
# the netmuxd folder) and publishes them as a release. Keep NETMUXD_RELEASE equal to RELEASE_TAG in netmuxd/versions.env.
NETMUXD_REPO = "IStoleThis/Testing"
NETMUXD_RELEASE = "netmuxd-v0.4.4-r2"

# PAIRING HELPER
# AltStore's Remote AltServer setup asks AltServer, over a wired connection, for a remote pairing file (iOS 17+). The
# patched AltServer runs this helper (built from the pairing folder with jkcoxson's idevice) to make it. Keep
# PAIRING_HELPER_RELEASE equal to RELEASE_TAG in pairing/versions.env.
PAIRING_HELPER_REPO = "IStoleThis/Testing"
PAIRING_HELPER_RELEASE = "altserver-pairing-v1.0.0"

# WIREGUARD LOOPBACK
# After setup, AltStore's Remote AltServer installs apps by connecting to the phone's own pairing service at 10.7.0.1,
# which an app can only reach through a VPN that sends the packets straight back to the phone. LocalDevVPN did that on
# the phone, but Apple removed it from the App Store in December 2026. The WireGuard app can't do it by itself: the
# other end of its tunnel has to send the packets back. AltStore doesn't do that (SideStore and StikDebug now do it in
# their own apps), so this helper (built from the loopback folder) does it on this computer, while the script runs.
# Keep LOOPBACK_HELPER_RELEASE equal to RELEASE_TAG in loopback/versions.env.
LOOPBACK_HELPER_REPO = "IStoleThis/Testing"
LOOPBACK_HELPER_RELEASE = "altserver-loopback-v1.0.0"
# The UDP port the phone's WireGuard tunnel connects to, unless ListenPort in the keys file says otherwise
LOOPBACK_PORT = 51820

# ANISETTE
# Apple requires anisette data (a device identity and fresh one-time passwords) for account sign-in. This client
# speaks Dadoum's anisette-v3 protocol, so it can use a self-hosted Dadoum server on this Linux machine as well as
# compatible remote servers. Start the local server with:
#   docker compose -f compose.anisette.yml up -d
# The local endpoint is tried first; if it is unavailable, the compatible public servers are tried next.
# The server receives a random identity and provisioning data, never your Apple ID, password or verification codes.
# Keep resource/anisette-v3.json: it stores the identity provisioned for each server. An identity is tied to the
# server's client_info; when that changes, a fresh identity is provisioned to avoid Apple's identity mismatch.
# Set ALTSERVER_ANISETTE_V3_SERVER to use only your own server instead of the default list.
# Set both ALTSERVER_ANISETTE_CLIENT_INFO and ALTSERVER_ANISETTE_USER_AGENT together to override the matched pair.
ANISETTE_V3_SERVERS = ("http://127.0.0.1:6969", "https://mac-ani.jkcoxson.com", "https://new.ani.sidestore.io", "https://ani3.stikstore.app")
ANISETTE_HOST = "127.0.0.1"
# (connect, read) timeouts for anisette servers and Apple's provisioning service. AltServer waits 30 seconds for
# anisette data, so one server that is down must not use all of it.
ANISETTE_TIMEOUT = (8, 20)
# The Mac (client info) and matching User-Agent sent to Apple in place of one it refuses (see
# AnisetteV3.isRefusedMac), for provisioning and sign-in alike. Apple accepts a current Mac written "Mac OS X": this
# pair (macOS 27.2.1, a release build) is the one Sidelight measured SRP init accepting in December 2026
# (docs/sign-in.md), that iloader uses (nab138/iloader@f4a605d), and that PlumeImpactor's fix for mac-ani's macOS
# identity logged in with on 20 December 2026 (bitxeno/PlumeImpactor#7, bitxeno/atvloadly#340). The pair used before,
# "<MacBookAir10,1> <Mac OS X;27.3;26C5035r>" (a 27.3 beta build), still got HTTP 503 with mac-ani's anisette data on
# 21 December. Servers reporting a Mac Apple accepts are left as they are.
ANISETTE_MODERN_CLIENT_INFO = "<MacBookPro17,1> <Mac OS X;27.2.1;26B131> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
ANISETTE_MODERN_USER_AGENT = "akd/1.0 CFNetwork/3896.200.61 Darwin/27.2.0"
# The serial number a new identity's set-up sends to Apple (lookup and machine provisioning). Since 22 December 2026
# Apple has refused more and more new identities at sign-in with -29004 ("possible environment mismatch"), about 19 of
# 20 by the 25th. The answer belongs to the identity, so a refused one is refused at every sign-in. On 26 December it
# accepted 43 of 43 identities set up with this serial and 0 of 26 without (second-light/Sidelight 1.4.3,
# docs/apple-changes.md; iloader and isideload send it too). It is nobody's Mac: the fourth character of a real
# 12-character serial is a letter. Sign-ins still send "0" (X-Apple-I-SRL-NO in AnisetteV3.anisetteFrom).
ANISETTE_SET_UP_SERIAL = "C02000000000"
# After this many identities Apple refused, new ones are set up without the serial, in case Apple stops taking it
# (Sidelight's REFUSED_WITH_SERIAL; the first may be one set up before the serial was sent)
ANISETTE_REFUSED_WITH_SERIAL = 2
# gsa.apple.com's certificate is issued under Apple Root CA, which the usual CA bundles don't include. Requests to
# Apple's provisioning service are verified against the usual bundle plus this certificate
# (SHA-256 B0:B1:73:0E:CB:C7:FF:45:05:14:2C:49:F1:29:5E:6E:DA:6B:CA:ED:7E:2C:68:C5:BE:91:B5:A1:10:01:F0:24).
APPLE_ROOT_CA_PEM = """\
-----BEGIN CERTIFICATE-----
MIIEuzCCA6OgAwIBAgIBAjANBgkqhkiG9w0BAQUFADBiMQswCQYDVQQGEwJVUzET
MBEGA1UEChMKQXBwbGUgSW5jLjEmMCQGA1UECxMdQXBwbGUgQ2VydGlmaWNhdGlv
biBBdXRob3JpdHkxFjAUBgNVBAMTDUFwcGxlIFJvb3QgQ0EwHhcNMDYwNDI1MjE0
MDM2WhcNMzUwMjA5MjE0MDM2WjBiMQswCQYDVQQGEwJVUzETMBEGA1UEChMKQXBw
bGUgSW5jLjEmMCQGA1UECxMdQXBwbGUgQ2VydGlmaWNhdGlvbiBBdXRob3JpdHkx
FjAUBgNVBAMTDUFwcGxlIFJvb3QgQ0EwggEiMA0GCSqGSIb3DQEBAQUAA4IBDwAw
ggEKAoIBAQDkkakJH5HbHkdQ6wXtXnmELes2oldMVeyLGYne+Uts9QerIjAC6Bg+
+FAJ039BqJj50cpmnCRrEdCju+QbKsMflZ56DKRHi1vUFjczy8QPTc4UadHJGXL1
XQ7Vf1+b8iUDulWPTV0N8WQ1IxVLFVkds5T39pyez1C6wVhQZ48ItCD3y6wsIG9w
tj8BMIy3Q88PnT3zK0koGsj+zrW5DtleHNbLPbU6rfQPDgCSC7EhFi501TwN22IW
q6NxkkdTVcGvL0Gz+PvjcM3mo0xFfh9Ma1CWQYnEdGILEINBhzOKgbEwWOxaBDKM
aLOPHd5lc/9nXmW8Sdh2nzMUZaF3lMktAgMBAAGjggF6MIIBdjAOBgNVHQ8BAf8E
BAMCAQYwDwYDVR0TAQH/BAUwAwEB/zAdBgNVHQ4EFgQUK9BpR5R2Cf70a40uQKb3
R01/CF4wHwYDVR0jBBgwFoAUK9BpR5R2Cf70a40uQKb3R01/CF4wggERBgNVHSAE
ggEIMIIBBDCCAQAGCSqGSIb3Y2QFATCB8jAqBggrBgEFBQcCARYeaHR0cHM6Ly93
d3cuYXBwbGUuY29tL2FwcGxlY2EvMIHDBggrBgEFBQcCAjCBthqBs1JlbGlhbmNl
IG9uIHRoaXMgY2VydGlmaWNhdGUgYnkgYW55IHBhcnR5IGFzc3VtZXMgYWNjZXB0
YW5jZSBvZiB0aGUgdGhlbiBhcHBsaWNhYmxlIHN0YW5kYXJkIHRlcm1zIGFuZCBj
b25kaXRpb25zIG9mIHVzZSwgY2VydGlmaWNhdGUgcG9saWN5IGFuZCBjZXJ0aWZp
Y2F0aW9uIHByYWN0aWNlIHN0YXRlbWVudHMuMA0GCSqGSIb3DQEBBQUAA4IBAQBc
NplMLXi37Yyb3PN3m/J20ncwT8EfhYOFG5k9RzfyqZtAjizUsZAS2L70c5vu0mQP
y3lPNNiiPvl4/2vIB+x9OYOLUyDTOMSxv5pPCmv/K/xZpwUJfBdAVhEedNO3iyM7
R6PVbyTi69G3cN8PReEnyvFteO3ntRcXqNx+IjXKJdXZD9Zr1KIkIxH3oayPc4Fg
xhtbCS+SsvhESPBgOJ4V9T0mZyCKM2r3DYLP3uujL/lTaltkwGMzd/c6ByxW69oP
IQ7aunMZT7XZNn/Bh1XZp5m5MkL72NVxnn6hUrcbvZNCJBIqxw8dtk2cXmPIS4AX
UKqK1drk/NAJBzewdXUh
-----END CERTIFICATE-----
"""

# AltStore
ALTSTORE_BUNDLE_ID = "com.rileytestut.AltStore"

# iOS versions with known problems in AltServer-Linux v0.0.5 (not in the patched build)
# - iOS 18: removing free provisioning profiles during install leaves apps unverified (fixed upstream in AltServer 1.7.2)
# - iOS 26.4: signatures from the bundled ldid are rejected, apps crash on launch (fixed upstream in AltServer 1.7.4)
IOS_PROFILE_REMOVAL_BREAKS = (18, 0)
IOS_SIGNATURE_REJECTED = (26, 4)

# How long to keep looking when no device is found
DEVICE_WAIT = 3

# usbmuxd serves phones connected over USB on this socket. The system starts it when a phone is plugged in.
USBMUXD_SOCKET_PATH = "/var/run/usbmuxd"
# netmuxd serves phones on the network (Wi-Fi mode) on a socket of its own, without USB. On /var/run/usbmuxd it
# would compete with usbmuxd, which the system starts again whenever a phone is plugged in and which then takes
# the socket over.
NETMUXD_SOCKET_PATH = "/var/run/netmuxd"
NETMUXD_ARGS = ["--disable-usb", "--socket-path", NETMUXD_SOCKET_PATH]
# libimobiledevice programs (AltServer, ideviceinfo) use netmuxd instead of usbmuxd with this
NETMUXD_ENVIRONMENT = {"USBMUXD_SOCKET_ADDRESS": "UNIX:" + NETMUXD_SOCKET_PATH}
# What netmuxd writes to its log: info, and the phones it sees announcing themselves on the network
NETMUXD_LOG_FILTER = "info,netmuxd::mdns=debug,netmuxd::pairing_file=debug"
# How long to wait for a muxer to answer after starting it
MUXER_WAIT = 5
# lockdownd on the phone, and the lockdown domain that holds the Wi-Fi sync setting
LOCKDOWN_PORT = 62078
WIRELESS_LOCKDOWN_DOMAIN = "com.apple.mobile.wireless_lockdown"
# How long w waits for a plugged-in phone to show up over Wi-Fi
WIFI_DISCOVERY_WAIT = 15

# ARCH
ARCH = platform.machine()
if ARCH == "armv7l":
    ARCH = "armv7"
NETMUXD_AVAILABLE_ARCHS = ("x86_64", "aarch64")
NETMUXD_IS_AVAILABLE = ARCH in NETMUXD_AVAILABLE_ARCHS
PAIRING_HELPER_IS_AVAILABLE = ARCH in ("x86_64", "aarch64")
LOOPBACK_HELPER_IS_AVAILABLE = ARCH in ("x86_64", "aarch64")
Netmuxd_is_on = True if NETMUXD_IS_AVAILABLE else False


# DIRECTORY
CURRENT_DIRECTORY = os.path.dirname(os.path.realpath(__file__))
RESOURCE_DIRECTORY = os.path.join(CURRENT_DIRECTORY, "resource")
LOG_DIRECTORY = os.path.join(CURRENT_DIRECTORY, "logs")

# VERSIONS
"""
Versions will be fetch with FetchVersion()
"""
Latest_AltServer_Version = ""
Latest_AltStore_Version = ""
Latest_AltStore_MinOS = ""
Latest_Netmuxd_Version = ""
Latest_Pairing_Version = ""
Latest_Loopback_Version = ""

# PATH AND URL
"""
URL value default is "" , value will be update with FetchVersion()
"""
VERSION_JSON_PATH = os.path.join(CURRENT_DIRECTORY, "version.json")

ALTSERVER_PATH = os.path.join(RESOURCE_DIRECTORY, "AltServer")
Altserver_URL = ""

ALTSTORE_PATH = os.path.join(RESOURCE_DIRECTORY, "AltStore.ipa")
PATCHED_ALTSTORE_PATH = os.path.join(RESOURCE_DIRECTORY, ALTSTORE_PATCHED_ASSET)
AltStore_URL = ""

NETMUXD_PATH = os.path.join(RESOURCE_DIRECTORY, "netmuxd")
Netmuxd_URL = ""

PAIRING_HELPER_PATH = os.path.join(RESOURCE_DIRECTORY, "altserver-pairing")
Pairing_Helper_URL = ""

LOOPBACK_HELPER_PATH = os.path.join(RESOURCE_DIRECTORY, "altserver-loopback")
Loopback_Helper_URL = ""
# The WireGuard keys of the loopback. Next to main.py rather than in resource, which is deleted when version.json is
# missing: new keys would need the phone's tunnel to be set up again.
LOOPBACK_STATE_PATH = os.path.join(CURRENT_DIRECTORY, "wireguard-loopback.conf")

# The anisette identity this script provisioned with each anisette v3 server
ANISETTE_STATE_PATH = os.path.join(RESOURCE_DIRECTORY, "anisette-v3.json")
APPLE_CA_BUNDLE_PATH = os.path.join(RESOURCE_DIRECTORY, "apple-ca-bundle.pem")

SCRIPT_PATH = os.path.realpath(__file__)
SCRIPT_URL = f"https://raw.githubusercontent.com/{SCRIPT_REPO}/{SCRIPT_BRANCH}/main.py"

# UPDATABLE BOOLS
"""
Default is false , value will be update with CheckUpdate()
"""
AltServer_Is_Updatable = False
AltStore_Is_Updatable = False
Nermuxd_Is_Updatable = False
Pairing_Is_Updatable = False
Loopback_Is_Updatable = False


Version_Fetched = False


def getAnswer(text):
    try:
        return input(text)
    except (KeyboardInterrupt, EOFError):
        print("\nCtrl+C pressed, aborting")
        sys.exit(-2)


def getSecret(text):
    try:
        return getpass.getpass(text)
    except (KeyboardInterrupt, EOFError):
        print("\nCtrl+C pressed, aborting")
        sys.exit(-2)


def DebugPrint(msg):
    now = datetime.datetime.now().strftime(TIME_FORMAT)
    if DEBUGGING:
        print(f"[DEBUG] {now}\n== {msg} ==")


def UsesPatchedAltServer() -> bool:
    return ARCH in PATCHED_ALTSERVER_ARCHS


def AltServerIsCurrent(version_json) -> bool:
    # On architectures with a patched build, a binary recorded as anything else (e.g. v0.0.5) gets replaced
    return not UsesPatchedAltServer() or version_json.get("AltServer") == ALTSERVER_RELEASE


def GitHubLatestRelease(repo, optional=False):
    response = requests.get(f"https://api.github.com/repos/{repo}/releases/latest",
                            headers=headers if CUSTOM_HEADERS_ENABLED else None, timeout=HTTP_TIMEOUT)
    if optional and response.status_code == 404:
        return None
    try:
        response.raise_for_status()
    except requests.HTTPError as error:
        raise RuntimeError(f"GitHub API request for {repo} failed ({error}). Without a token GitHub allows "
                           "60 requests per hour; wait a bit or set GITHUB_API_TOKEN") from error
    release = response.json()
    if "tag_name" not in release:
        raise RuntimeError(f"Unexpected GitHub API response for {repo}: {release.get('message', release)}")
    return release


def FetchVersion() -> dict:
    print("Fetching version ...")

    global Latest_AltServer_Version, Latest_AltStore_Version, Latest_AltStore_MinOS, Latest_Netmuxd_Version
    global Latest_Pairing_Version, Latest_Loopback_Version

    AltStore_Source = requests.get(
        "https://cdn.altstore.io/file/altstore/apps.json", timeout=HTTP_TIMEOUT)
    AltStore_Source.raise_for_status()
    apps = AltStore_Source.json()["apps"]
    # Pick AltStore by bundle ID instead of trusting the order of apps.json (the beta build is listed right after it)
    AltStore_App = next((app for app in apps if app.get("bundleIdentifier") == ALTSTORE_BUNDLE_ID), apps[0])
    AltStore_Response = AltStore_App["versions"][0]
    Latest_AltStore_Version = AltStore_Response["version"]
    Latest_AltStore_MinOS = AltStore_Response.get("minOSVersion", "")

    if UsesPatchedAltServer():
        Latest_AltServer_Version = ALTSERVER_RELEASE
    else:
        Latest_AltServer_Version = GitHubLatestRelease("NyaMisty/AltServer-Linux")["tag_name"]
    Latest_Netmuxd_Version = NETMUXD_RELEASE
    Latest_Pairing_Version = PAIRING_HELPER_RELEASE if PAIRING_HELPER_IS_AVAILABLE else ""
    Latest_Loopback_Version = LOOPBACK_HELPER_RELEASE if LOOPBACK_HELPER_IS_AVAILABLE else ""

    global Altserver_URL, AltStore_URL, Netmuxd_URL, Pairing_Helper_URL, Loopback_Helper_URL, Version_Fetched

    if UsesPatchedAltServer():
        Altserver_URL = f"https://github.com/{ALTSERVER_REPO}/releases/download/{ALTSERVER_RELEASE}/AltServer-{ARCH}"
    else:
        Altserver_URL = f"https://github.com/NyaMisty/AltServer-Linux/releases/download/{Latest_AltServer_Version}/AltServer-{ARCH}"
    # Only built for NETMUXD_AVAILABLE_ARCHS; other architectures use USB tethered mode
    Netmuxd_URL = (f"https://github.com/{NETMUXD_REPO}/releases/download/{NETMUXD_RELEASE}/"
                   f"netmuxd-{ARCH}-unknown-linux-musl.tar.gz") if NETMUXD_IS_AVAILABLE else ""
    Pairing_Helper_URL = (f"https://github.com/{PAIRING_HELPER_REPO}/releases/download/{PAIRING_HELPER_RELEASE}/"
                          f"altserver-pairing-{ARCH}-unknown-linux-musl.tar.gz") if PAIRING_HELPER_IS_AVAILABLE else ""
    Loopback_Helper_URL = (f"https://github.com/{LOOPBACK_HELPER_REPO}/releases/download/{LOOPBACK_HELPER_RELEASE}/"
                           f"altserver-loopback-{ARCH}-unknown-linux-musl.tar.gz") if LOOPBACK_HELPER_IS_AVAILABLE else ""
    AltStore_URL = AltStore_Response["downloadURL"]

    Version_Fetched = True

    print("Done")
    json_data = {"AltServer": Latest_AltServer_Version, "AltStore": Latest_AltStore_Version, "Netmuxd": Latest_Netmuxd_Version}
    if PAIRING_HELPER_IS_AVAILABLE:
        json_data["Pairing"] = Latest_Pairing_Version
    if LOOPBACK_HELPER_IS_AVAILABLE:
        json_data["Loopback"] = Latest_Loopback_Version
    DebugPrint(json_data)
    return json_data


def IsValidResource(path):
    if not os.path.isfile(path):
        return False
    expected = b"PK" if path == ALTSTORE_PATH else b"\x7fELF"
    with open(path, "rb") as resource:
        return resource.read(len(expected)) == expected


def DownloadResource(url, path):
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    data = response.content
    if url.endswith(".tar.gz"):
        # netmuxd and the helpers: one executable, named like the file it replaces
        name = os.path.basename(path)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = [member for member in archive.getmembers()
                       if member.isfile() and os.path.basename(member.name) == name]
            if len(members) != 1:
                raise ValueError(f"Expected one {name} executable in the release archive")
            data = archive.extractfile(members[0]).read()
    expected = b"PK" if path == ALTSTORE_PATH else b"\x7fELF"
    if not data.startswith(expected):
        raise ValueError(f"Invalid resource download: {os.path.basename(path)}")
    temporary = path + ".part"
    try:
        with open(temporary, "wb") as output:
            output.write(data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def DownloadPatchedAltStore() -> str:
    """Download and validate the latest successfully published patched AltStore release."""
    os.makedirs(RESOURCE_DIRECTORY, exist_ok=True)
    release_url = (f"https://api.github.com/repos/{ALTSTORE_PATCHED_REPO}/releases/tags/"
                   f"{ALTSTORE_PATCHED_RELEASE_TAG}")
    response = requests.get(release_url, headers=headers if CUSTOM_HEADERS_ENABLED else None,
                            timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    release = response.json()
    asset = next((item for item in release.get("assets", [])
                  if item.get("name") == ALTSTORE_PATCHED_ASSET and item.get("state") == "uploaded"), None)
    if asset is None or not asset.get("browser_download_url"):
        raise RuntimeError(f"The {ALTSTORE_PATCHED_RELEASE_TAG} release has no uploaded {ALTSTORE_PATCHED_ASSET}")

    download = requests.get(asset["browser_download_url"], timeout=120)
    download.raise_for_status()
    data = download.content
    digest = asset.get("digest", "")
    if digest.startswith("sha256:") and hashlib.sha256(data).hexdigest() != digest.split(":", 1)[1]:
        raise ValueError("The patched AltStore download failed its GitHub SHA-256 check")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError("The patched AltStore download is not a valid IPA archive")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = plistlib.loads(archive.read("Payload/AltStore.app/Info.plist"))
    except (KeyError, zipfile.BadZipFile, plistlib.InvalidFileException) as error:
        raise ValueError("The patched AltStore IPA is missing a valid app Info.plist") from error
    if info.get("CFBundleIdentifier") != ALTSTORE_BUNDLE_ID:
        raise ValueError("The downloaded IPA is not the official AltStore app")

    temporary = PATCHED_ALTSTORE_PATH + ".part"
    try:
        with open(temporary, "wb") as output:
            output.write(data)
        os.replace(temporary, PATCHED_ALTSTORE_PATH)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    print(f"Downloaded patched AltStore {info.get('CFBundleShortVersionString', '')} "
          f"({len(data):,} bytes)")
    return PATCHED_ALTSTORE_PATH


def CheckResource():
    resources = [ALTSERVER_PATH, ALTSTORE_PATH]
    if NETMUXD_IS_AVAILABLE:
        resources.append(NETMUXD_PATH)
    if PAIRING_HELPER_IS_AVAILABLE:
        resources.append(PAIRING_HELPER_PATH)
    if LOOPBACK_HELPER_IS_AVAILABLE:
        resources.append(LOOPBACK_HELPER_PATH)
    stored_version_json = {}
    if os.path.exists(VERSION_JSON_PATH):
        with open(VERSION_JSON_PATH) as version_file:
            stored_version_json = json.load(version_file)
    Resource_Missed = not all(IsValidResource(path) for path in resources) or not AltServerIsCurrent(stored_version_json)
    latest_version_json = {}

    DebugPrint(f"RESOURCE_MISSED : {Resource_Missed}")

    if not os.path.exists(VERSION_JSON_PATH):
        print("version.json does not exist")
        latest_version_json: dict = FetchVersion()
        DebugPrint(latest_version_json)
        with open(VERSION_JSON_PATH, "w") as outfile:
            json.dump(latest_version_json, outfile)
        # Remove all executable binaries to get new binaries
        if os.path.exists(RESOURCE_DIRECTORY):
            shutil.rmtree(RESOURCE_DIRECTORY)

    if Resource_Missed and not Version_Fetched:
        latest_version_json: dict = FetchVersion()

    global current_version_json
    with open(VERSION_JSON_PATH) as version_file:
        current_version_json = json.load(version_file)
    # Resource dir
    if not os.path.exists(RESOURCE_DIRECTORY):
        print("Creating 'resource' directory")
        os.mkdir(RESOURCE_DIRECTORY)
    # AltServer
    if not IsValidResource(ALTSERVER_PATH) or not AltServerIsCurrent(current_version_json):
        if IsValidResource(ALTSERVER_PATH):
            print(f"Replacing AltServer {current_version_json.get('AltServer', 'unknown')} with {Latest_AltServer_Version}")
        print(f"Downloading AltServer {Latest_AltServer_Version}")
        DebugPrint(Altserver_URL)
        DownloadResource(Altserver_URL, ALTSERVER_PATH)
        current_version_json["AltServer"] = Latest_AltServer_Version
    # AltStore
    if not IsValidResource(ALTSTORE_PATH):
        print(f"Downloading AltStore ipa {Latest_AltStore_Version}")
        DebugPrint(AltStore_URL)
        DownloadResource(AltStore_URL, ALTSTORE_PATH)
        current_version_json["AltStore"] = Latest_AltStore_Version
    # Netmuxd
    if NETMUXD_IS_AVAILABLE and not IsValidResource(NETMUXD_PATH):
        print(f"Downloading netmuxd {Latest_Netmuxd_Version}")
        DebugPrint(Netmuxd_URL)
        DownloadResource(Netmuxd_URL, NETMUXD_PATH)
        current_version_json["Netmuxd"] = Latest_Netmuxd_Version
    # Pairing helper
    if PAIRING_HELPER_IS_AVAILABLE and not IsValidResource(PAIRING_HELPER_PATH):
        print(f"Downloading the pairing helper {Latest_Pairing_Version}")
        DebugPrint(Pairing_Helper_URL)
        DownloadResource(Pairing_Helper_URL, PAIRING_HELPER_PATH)
        current_version_json["Pairing"] = Latest_Pairing_Version
    # WireGuard loopback
    if LOOPBACK_HELPER_IS_AVAILABLE and not IsValidResource(LOOPBACK_HELPER_PATH):
        print(f"Downloading the WireGuard loopback {Latest_Loopback_Version}")
        DebugPrint(Loopback_Helper_URL)
        DownloadResource(Loopback_Helper_URL, LOOPBACK_HELPER_PATH)
        current_version_json["Loopback"] = Latest_Loopback_Version

    # Write updated json data into version.json
    with open(VERSION_JSON_PATH, "w") as outfile:
        json.dump(current_version_json, outfile)

    if not os.access(ALTSERVER_PATH, os.X_OK):
        print("Setting AltServer exec permission")
        os.chmod(ALTSERVER_PATH, 0o755)
    if os.path.exists(NETMUXD_PATH) and not os.access(NETMUXD_PATH, os.X_OK):
        print("Setting netmuxd exec permission")
        os.chmod(NETMUXD_PATH, 0o755)
    for helper in (PAIRING_HELPER_PATH, LOOPBACK_HELPER_PATH):
        if os.path.exists(helper) and not os.access(helper, os.X_OK):
            os.chmod(helper, 0o755)

    DebugPrint(subprocess.run(["ls", "-al", RESOURCE_DIRECTORY], capture_output=True, text=True).stdout)


def CheckNetworkConnection() -> bool:
    try:
        requests.head("https://github.com", timeout=10)
        return True
    except requests.RequestException:
        return False


def CheckUpdate() -> bool:
    if not Version_Fetched:
        FetchVersion()
    with open(VERSION_JSON_PATH, 'r') as openfile:
        json_data = json.load(openfile)

    def outdated(key, latest):
        current = json_data.get(key, "")
        if latest and latest != current:
            print(f"{key} is updatable , current ver : {current} , latest ver : {latest}")
            return True
        return False

    global AltServer_Is_Updatable, AltStore_Is_Updatable, Nermuxd_Is_Updatable, Pairing_Is_Updatable
    global Loopback_Is_Updatable
    # Recomputed on every check, so a finished update is not reported again
    AltServer_Is_Updatable = outdated("AltServer", Latest_AltServer_Version)
    AltStore_Is_Updatable = outdated("AltStore", Latest_AltStore_Version)
    Nermuxd_Is_Updatable = NETMUXD_IS_AVAILABLE and outdated("Netmuxd", Latest_Netmuxd_Version)
    Pairing_Is_Updatable = PAIRING_HELPER_IS_AVAILABLE and outdated("Pairing", Latest_Pairing_Version)
    Loopback_Is_Updatable = LOOPBACK_HELPER_IS_AVAILABLE and outdated("Loopback", Latest_Loopback_Version)

    return (AltServer_Is_Updatable or AltStore_Is_Updatable or Nermuxd_Is_Updatable or Pairing_Is_Updatable
            or Loopback_Is_Updatable)


def DownloadUpdates() -> bool:
    """Downloads every outdated resource now and records it in version.json.

    Returns True when a program that is already running was replaced, which takes effect after a restart.
    """
    restart_needed = False
    for updatable, key, url, path, version in [
        (AltServer_Is_Updatable, "AltServer", Altserver_URL, ALTSERVER_PATH, Latest_AltServer_Version),
        (AltStore_Is_Updatable, "AltStore", AltStore_URL, ALTSTORE_PATH, Latest_AltStore_Version),
        (Nermuxd_Is_Updatable, "Netmuxd", Netmuxd_URL, NETMUXD_PATH, Latest_Netmuxd_Version),
        (Pairing_Is_Updatable, "Pairing", Pairing_Helper_URL, PAIRING_HELPER_PATH, Latest_Pairing_Version),
        (Loopback_Is_Updatable, "Loopback", Loopback_Helper_URL, LOOPBACK_HELPER_PATH, Latest_Loopback_Version),
    ]:
        if not updatable:
            continue
        print(f"Downloading {key} {version} ...")
        try:
            # Replaces the file in one step, so a running program keeps working until it is restarted
            DownloadResource(url, path)
        except (requests.RequestException, ValueError) as error:
            print(f"{key} update failed, keeping the current one : {error}")
            continue
        if path != ALTSTORE_PATH:
            os.chmod(path, 0o755)
        # The pairing helper runs only when AltStore asks for a pairing file, so it needs no restart. The WireGuard
        # loopback runs in the background once it is set up
        if path in (ALTSERVER_PATH, NETMUXD_PATH) or (path == LOOPBACK_HELPER_PATH and os.path.isfile(LOOPBACK_STATE_PATH)):
            restart_needed = True
        current_version_json[key] = version
        with open(VERSION_JSON_PATH, "w") as outfile:
            json.dump(current_version_json, outfile)
    return restart_needed


SCRIPT_UPDATE_ERRORS = (requests.RequestException, UnicodeDecodeError, SyntaxError, ValueError)


def ScriptURL() -> str:
    """The URL of main.py at the newest commit of SCRIPT_BRANCH.

    raw.githubusercontent.com caches a branch's files for up to 5 minutes, so right after a push the branch URL can
    still return the previous main.py. A commit's URL never changes, so the GitHub API is asked for the commit first.
    """
    api_headers = {"Accept": "application/vnd.github.sha"}
    if CUSTOM_HEADERS_ENABLED:
        api_headers.update(headers)
    try:
        response = requests.get(f"https://api.github.com/repos/{SCRIPT_REPO}/commits/{SCRIPT_BRANCH}",
                                headers=api_headers, timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        commit = response.text.strip()
        if re.fullmatch(r"[0-9a-f]{40}", commit):
            return f"https://raw.githubusercontent.com/{SCRIPT_REPO}/{commit}/main.py"
        DebugPrint(f"Unexpected commit lookup answer : {commit[:80]}")
    except requests.RequestException as error:
        DebugPrint(f"Could not look up the newest commit, using the branch : {error}")
    return SCRIPT_URL


def FetchScript() -> bytes:
    """Downloads the newest main.py from SCRIPT_REPO and checks that it is a complete script."""
    response = requests.get(ScriptURL(), timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    source = response.content
    # Never replace main.py with an error page or a truncated download
    compile(source.decode("utf-8"), SCRIPT_PATH, "exec")
    if b"def main(" not in source:
        raise ValueError("downloaded file does not look like main.py")
    return source


def ScriptIsCurrent(source: bytes) -> bool:
    with open(SCRIPT_PATH, "rb") as current:
        return current.read() == source


def InstallScript(source: bytes):
    temporary = SCRIPT_PATH + ".part"
    try:
        with open(temporary, "wb") as output:
            output.write(source)
        shutil.copymode(SCRIPT_PATH, temporary)
        os.replace(temporary, SCRIPT_PATH)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def DownloadScript():
    InstallScript(FetchScript())


def BackUpScript():
    shutil.copy2(SCRIPT_PATH, SCRIPT_PATH + ".old")


def SelfUpdate():
    """Runs at start: replaces this file with the newest main.py from SCRIPT_REPO and restarts with it.

    Skipped in a git checkout (use git pull there) and when ALTSERVER_SCRIPT_NO_UPDATE is set.
    """
    # Set just before restarting, so a new version is checked once and never in a loop
    if os.environ.pop("ALTSERVER_SCRIPT_UPDATED", None) or os.environ.get("ALTSERVER_SCRIPT_NO_UPDATE"):
        return
    if os.path.exists(os.path.join(CURRENT_DIRECTORY, ".git")):
        DebugPrint("Running from a git checkout, update it with git pull")
        return
    try:
        source = FetchScript()
    except SCRIPT_UPDATE_ERRORS as error:
        print(f"Could not check for script updates : {error}")
        return
    if ScriptIsCurrent(source):
        return
    print(f"Updating {os.path.basename(SCRIPT_PATH)} from {SCRIPT_REPO} ...")
    BackUpScript()
    InstallScript(source)
    print(f"Updated, restarting with the new version (the previous one is saved as {os.path.basename(SCRIPT_PATH)}.old)\n")
    RestartScript()


def RestartScript():
    """Starts this script again in place of the running one. Stop the background programs first."""
    sys.stdout.flush()
    # Set just before restarting, so the new version doesn't look for an update again right away
    os.environ["ALTSERVER_SCRIPT_UPDATED"] = "1"
    os.execv(sys.executable, [sys.executable, SCRIPT_PATH] + sys.argv[1:])


def Update() -> bool:
    """The `u` option: installs every update without asking. Returns True when the script must restart to use them."""
    resources_outdated = CheckUpdate()
    script_source = None
    try:
        source = FetchScript()
        if not ScriptIsCurrent(source):
            script_source = source
            print(f"{os.path.basename(SCRIPT_PATH)} is updatable")
    except SCRIPT_UPDATE_ERRORS as error:
        print(f"Could not check for script updates : {error}")
    if not resources_outdated and script_source is None:
        print("All resources and script are up to date :)")
        return False
    restart_needed = DownloadUpdates()
    if script_source is not None:
        print(f"Updating {os.path.basename(SCRIPT_PATH)} from {SCRIPT_REPO} ...")
        BackUpScript()
        InstallScript(script_source)
        restart_needed = True

    if restart_needed:
        print("\nUpdate done, restarting to use the new version ...\n")
    else:
        print("\nUpdate done\n")
    return restart_needed


def LogPath(name):
    return os.path.join(LOG_DIRECTORY, name)


def StartLogged(args, log_name, **kwargs):
    """Start a background process with its output in logs/<log_name> and no access to the terminal's input."""
    os.makedirs(LOG_DIRECTORY, exist_ok=True)
    with open(LogPath(log_name), "ab") as log:
        log.write(f"\n=== {datetime.datetime.now().strftime(TIME_FORMAT)} : {' '.join(args)} ===\n".encode())
        log.flush()
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **kwargs)


def StopProcess(process):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def PortIsOpen(host, port) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


class AnisetteError(Exception):
    pass


class AnisetteNotProvisioned(AnisetteError):
    pass


class WebSocket:
    """The small part of RFC 6455 an anisette v3 provisioning session needs: text messages over ws:// or wss://."""

    GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, url, timeout=ANISETTE_TIMEOUT[1]):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("ws", "wss") or not parts.hostname:
            raise AnisetteError(f"not a websocket URL : {url}")
        secure = parts.scheme == "wss"
        self.buffer = b""
        self.sock = socket.create_connection((parts.hostname, parts.port or (443 if secure else 80)), timeout=timeout)
        try:
            if secure:
                context = ssl.create_default_context(cafile=requests.certs.where())
                self.sock = context.wrap_socket(self.sock, server_hostname=parts.hostname)
            key = base64.b64encode(os.urandom(16)).decode()
            host = parts.hostname if parts.port is None else f"{parts.hostname}:{parts.port}"
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            status, *header_lines = self.readUntil(b"\r\n\r\n").decode("latin-1").split("\r\n")
            if status.split(" ")[1:2] != ["101"]:
                raise AnisetteError(f"websocket handshake failed : {status}")
            response_headers = {name.strip().lower(): value.strip()
                                for name, _, value in (line.partition(":") for line in header_lines)}
            accept = base64.b64encode(hashlib.sha1((key + self.GUID).encode()).digest()).decode()
            if response_headers.get("sec-websocket-accept") != accept:
                raise AnisetteError("websocket handshake failed : wrong Sec-WebSocket-Accept")
        except BaseException:
            self.sock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def receive(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise AnisetteError("the connection was closed")
        self.buffer += chunk

    def readUntil(self, marker) -> bytes:
        while marker not in self.buffer:
            self.receive()
        data, _, self.buffer = self.buffer.partition(marker)
        return data

    def readExactly(self, size) -> bytes:
        while len(self.buffer) < size:
            self.receive()
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def sendFrame(self, opcode, payload: bytes):
        # Frames from a client are always masked
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            header = struct.pack("!BB", 0x80 | opcode, 0x80 | length)
        elif length < 1 << 16:
            header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, length)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, length)
        masked = (int.from_bytes(payload, "big") ^ int.from_bytes((mask * (length // 4 + 1))[:length], "big")
                  ).to_bytes(length, "big") if length else b""
        self.sock.sendall(header + mask + masked)

    def sendText(self, text):
        self.sendFrame(0x1, text.encode())

    def receiveText(self):
        """Returns the next text message, or None when the server closes the connection."""
        message, kind = b"", None
        while True:
            first, second = self.readExactly(2)
            opcode, length = first & 0x0F, second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self.readExactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self.readExactly(8))[0]
            mask = self.readExactly(4) if second & 0x80 else None
            payload = self.readExactly(length)
            if mask:
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
            if opcode == 0x8:
                try:
                    self.sendFrame(0x8, payload[:2])
                except OSError:
                    pass
                return None
            if opcode == 0x9:
                self.sendFrame(0xA, payload)
                continue
            if opcode in (0x1, 0x2):
                message, kind = payload, opcode
            elif opcode == 0x0 and kind is not None:
                message += payload
            else:
                continue
            if first & 0x80:
                return message.decode("utf-8")

    def close(self):
        try:
            self.sendFrame(0x8, struct.pack("!H", 1000))
        except OSError:
            pass
        self.sock.close()


def AnisetteV3Servers():
    custom = os.environ.get("ALTSERVER_ANISETTE_V3_SERVER", "").strip().rstrip("/")
    return (custom,) if custom else ANISETTE_V3_SERVERS


def AppleCABundle() -> str:
    """The usual CA bundle plus Apple Root CA, for requests to Apple's provisioning service."""
    with open(requests.certs.where()) as bundle:
        content = bundle.read().rstrip("\n") + "\n" + APPLE_ROOT_CA_PEM
    try:
        with open(APPLE_CA_BUNDLE_PATH) as existing:
            current = existing.read()
    except OSError:
        current = None
    if current != content:
        os.makedirs(os.path.dirname(APPLE_CA_BUNDLE_PATH), exist_ok=True)
        with open(APPLE_CA_BUNDLE_PATH, "w") as output:
            output.write(content)
    return APPLE_CA_BUNDLE_PATH


class AnisetteV3:
    """Gets anisette data made on a Mac from anisette v3 servers, the way SideStore's and PlumeImpactor's clients do.

    The first time it uses a server, it provisions an identity of its own (16 random bytes): the server relays Apple's
    provisioning steps over a websocket and returns the identity's provisioning data (adi_pb), kept in
    ANISETTE_STATE_PATH. After that, each /v3/get_headers call returns a fresh one-time password for the identity.
    """

    def __init__(self, servers, state_path):
        self.servers = list(servers)
        self.state_path = state_path
        self.lock = threading.RLock()
        self.client_info = {}
        self.server = None
        # Identities Apple refused since the script started (see reset)
        self.refused = 0

    def loadState(self) -> dict:
        try:
            with open(self.state_path) as state_file:
                state = json.load(state_file)
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def saveIdentity(self, server, identity):
        state = self.loadState()
        state[server] = identity
        self.saveState(state)

    def saveState(self, state):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        temporary = self.state_path + ".part"
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
            json.dump(state, output, indent=2)
        os.replace(temporary, self.state_path)

    def identity(self, server, client_info) -> dict:
        """The identity provisioned with server for client_info, or a new one to provision.

        Apple rejects sign-ins whose client info differs from the one the identity was provisioned with, so an
        identity is only reused for the client info it was provisioned for (like AltServer's anisette v3 client).
        """
        identity = self.loadState().get(server)
        try:
            if isinstance(identity, dict) and len(base64.b64decode(identity["identifier"])) == 16:
                if identity.get("client_info") == client_info:
                    return identity
                if identity.get("adi_pb"):
                    print(f"The anisette identity for {server} was set up for different client info, setting up a new one")
        except (KeyError, TypeError, ValueError):
            pass
        return self.newIdentity(client_info)

    @staticmethod
    def newIdentity(client_info) -> dict:
        return {"identifier": base64.b64encode(os.urandom(16)).decode(), "client_info": client_info}

    def clientInfo(self, server) -> dict:
        if server not in self.client_info:
            response = requests.get(f"{server}/v3/client_info", timeout=ANISETTE_TIMEOUT)
            response.raise_for_status()
            info = response.json()
            if not isinstance(info.get("client_info"), str) or not isinstance(info.get("user_agent"), str):
                raise AnisetteError(f"unexpected client_info : {info}")
            info = self.authenticationInfo(info)
            self.client_info[server] = info
        return self.client_info[server]

    # The system in X-MMe-Client-Info, e.g. "<Mac OS X;27.3;26C5035r>" or "<macOS;27.0;26A5378j>"
    CLIENT_SYSTEM = re.compile(r"<(Mac OS X|macOS);(\d+)[^;>]*;[^>]*>")

    @staticmethod
    def isRefusedMac(client_info) -> bool:
        """Whether Apple refuses sign-ins from the Mac a server reports, as measured in December 2026
        (second-light/Sidelight, docs/sign-in.md):
        - the system written "macOS", of any version: HTTP 503 at the first password step (since 20 November 2026).
          mac-ani.jkcoxson.com has reported "<Mac15,7> <macOS;27.0;26A5378j>" since about 18 December;
        - Mac OS X older than 11, like the 10.12.6 most public servers report: HTTP 403 at the two-factor code steps."""
        match = AnisetteV3.CLIENT_SYSTEM.search(client_info)
        return bool(match) and (match.group(1) == "macOS" or int(match.group(2)) < 11)

    @staticmethod
    def authenticationInfo(info: dict) -> dict:
        """The server's client info and User-Agent, or ANISETTE_MODERN's pair in place of a Mac Apple refuses. The
        two are always replaced together, so they match."""
        client_override = os.environ.get("ALTSERVER_ANISETTE_CLIENT_INFO", "").strip()
        user_agent_override = os.environ.get("ALTSERVER_ANISETTE_USER_AGENT", "").strip()
        if bool(client_override) != bool(user_agent_override):
            raise AnisetteError(
                "set ALTSERVER_ANISETTE_CLIENT_INFO and ALTSERVER_ANISETTE_USER_AGENT together "
                "so Apple's client identity and User-Agent remain matched"
            )

        result = dict(info)
        if client_override:
            result["client_info"] = client_override
            result["user_agent"] = user_agent_override
            return result

        if AnisetteV3.isRefusedMac(result["client_info"]):
            result["client_info"] = ANISETTE_MODERN_CLIENT_INFO
            result["user_agent"] = ANISETTE_MODERN_USER_AGENT
        return result

    @staticmethod
    def appleHeaders(info, identifier: bytes, serial=None) -> dict:
        headers = {
            "X-Mme-Client-Info": info["client_info"],
            "User-Agent": info["user_agent"],
            "Content-Type": "text/x-xml-plist",
            "X-Apple-I-MD-LU": hashlib.sha256(identifier).hexdigest(),
            "X-Mme-Device-Id": str(uuid.UUID(bytes=identifier)),
            "X-Apple-I-Client-Time": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
            "X-Apple-I-TimeZone": "UTC",
            "X-Apple-Locale": "en_US",
        }
        if serial is not None:
            headers["X-Apple-I-SRL-NO"] = serial
        return headers

    @staticmethod
    def applePlist(method, url, headers, body=None) -> dict:
        response = requests.request(method, url, headers=headers, data=body, timeout=ANISETTE_TIMEOUT,
                                    verify=AppleCABundle())
        if not response.ok:
            raise AnisetteError(f"Apple's provisioning service answered HTTP {response.status_code} ({url})")
        try:
            return plistlib.loads(response.content)
        except plistlib.InvalidFileException as error:
            raise AnisetteError(f"unexpected answer from Apple's provisioning service ({url})") from error

    @staticmethod
    def appleResponse(answer, *keys):
        response = answer.get("Response", {}) if isinstance(answer, dict) else {}
        if not all(isinstance(response.get(key), str) for key in keys):
            status = response.get("Status", {}) if isinstance(response, dict) else {}
            raise AnisetteError(f"Apple's provisioning service refused : {status.get('em', '')} ({status.get('ec', answer)})")
        return [response[key] for key in keys]

    def provision(self, server, info, identity, serial=ANISETTE_SET_UP_SERIAL):
        """Sets up identity with server: Apple's machine provisioning, relayed by the server. serial (None for none)
        is the serial number sent to Apple in each step, see ANISETTE_SET_UP_SERIAL."""
        identifier = base64.b64decode(identity["identifier"])
        bag = self.applePlist("GET", "https://gsa.apple.com/grandslam/GsService2/lookup",
                              self.appleHeaders(info, identifier, serial))
        try:
            start_url, finish_url = bag["urls"]["midStartProvisioning"], bag["urls"]["midFinishProvisioning"]
        except (KeyError, TypeError) as error:
            raise AnisetteError("Apple's lookup answer has no provisioning URLs") from error
        for url in (start_url, finish_url):
            parts = urllib.parse.urlsplit(url) if isinstance(url, str) else None
            if not parts or parts.scheme != "https" or parts.hostname != "gsa.apple.com" or parts.username:
                raise AnisetteError(f"unexpected provisioning URL from Apple's lookup : {url}")
        websocket_url = "ws" + server[len("http"):] + "/v3/provisioning_session"
        with WebSocket(websocket_url) as websocket:
            while True:
                text = websocket.receiveText()
                if text is None:
                    raise AnisetteError("the anisette server closed the provisioning session")
                message = json.loads(text)
                result = message.get("result")
                if result == "GiveIdentifier":
                    websocket.sendText(json.dumps({"identifier": identity["identifier"]}))
                elif result == "GiveStartProvisioningData":
                    answer = self.applePlist("POST", start_url, self.appleHeaders(info, identifier, serial),
                                             plistlib.dumps({"Header": {}, "Request": {}}))
                    spim, = self.appleResponse(answer, "spim")
                    websocket.sendText(json.dumps({"spim": spim}))
                elif result == "GiveEndProvisioningData":
                    answer = self.applePlist("POST", finish_url, self.appleHeaders(info, identifier, serial),
                                             plistlib.dumps({"Header": {}, "Request": {"cpim": message["cpim"]}}))
                    ptm, tk = self.appleResponse(answer, "ptm", "tk")
                    websocket.sendText(json.dumps({"ptm": ptm, "tk": tk}))
                elif result == "ProvisioningSuccess":
                    identity["adi_pb"] = message["adi_pb"]
                    identity["serial"] = serial or ""
                    return
                else:
                    raise AnisetteError(f"provisioning failed : {message.get('message') or result}")

    def oneTimePassword(self, server, identity, sim=None) -> dict:
        body = {"identifier": identity["identifier"], "adi_pb": identity["adi_pb"]}
        if sim:
            # Resynchronize first with the X-Apple-I-MD-DATA value from GrandSlam's hsc 434 answer
            identifier = base64.b64decode(identity["identifier"])
            body.update(sim=sim, device_id=str(uuid.UUID(bytes=identifier)), md_lu=hashlib.sha256(identifier).hexdigest())
        response = requests.post(f"{server}/v3/get_headers", timeout=ANISETTE_TIMEOUT, json=body)
        response.raise_for_status()
        answer = response.json()
        if answer.get("result") == "Headers":
            return answer
        message = str(answer.get("message", answer))
        # -45061: the server doesn't know this identity (anymore), so provision it again
        if "-45061" in message:
            raise AnisetteNotProvisioned(message)
        raise AnisetteError(f"get_headers failed : {message}")

    def anisetteFrom(self, server, sim=None) -> dict:
        info = self.clientInfo(server)
        identity = self.identity(server, info["client_info"])
        headers = None
        if identity.get("adi_pb"):
            try:
                headers = self.oneTimePassword(server, identity, sim)
            except AnisetteNotProvisioned:
                # The server doesn't know this identity anymore: set up a new one, like AltServer does
                identity = self.newIdentity(info["client_info"])
        if headers is None:
            print(f"Setting up anisette data with {server} as {info['client_info']} (only needed once) ...")
            serial = ANISETTE_SET_UP_SERIAL if self.refused < ANISETTE_REFUSED_WITH_SERIAL else None
            self.provision(server, info, identity, serial)
            self.saveIdentity(server, identity)
            headers = self.oneTimePassword(server, identity)
        identifier = base64.b64decode(identity["identifier"])
        return {
            # AltServer-Linux reads this with strptime and mktime, that is as local time, so it gets local time like
            # Provision's and Dadoum's anisette servers send
            "X-Apple-I-Client-Time": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "X-Apple-I-MD": headers["X-Apple-I-MD"],
            "X-Apple-I-MD-M": headers["X-Apple-I-MD-M"],
            "X-Apple-I-MD-RINFO": str(headers.get("X-Apple-I-MD-RINFO", "17106176")),
            "X-Apple-I-MD-LU": hashlib.sha256(identifier).hexdigest(),
            "X-Apple-I-SRL-NO": "0",
            "X-MMe-Client-Info": info["client_info"],
            "X-Apple-I-TimeZone": time.strftime("%Z") or "UTC",
            "X-Apple-Locale": "en_US",
            "X-Mme-Device-Id": str(uuid.UUID(bytes=identifier)),
            # Not part of a v1 answer: AltServer sends this User-Agent to Apple, which must match the client above
            "User-Agent": info["user_agent"],
        }

    def anisette(self, sim=None) -> dict:
        """Fresh anisette data. With sim (GrandSlam's hsc 434 answer), resynchronized by the server that made it."""
        with self.lock:
            if sim and self.server:
                servers = [self.server]
            else:
                servers = ([self.server] if self.server else []) + [server for server in self.servers if server != self.server]
            errors = []
            for server in servers:
                try:
                    data = self.anisetteFrom(server, sim)
                except (AnisetteError, requests.RequestException, OSError, ValueError, KeyError) as error:
                    errors.append(f"{server} : {error}")
                    continue
                if server != self.server:
                    print(f"Anisette data from {server} as {data['X-MMe-Client-Info']}")
                    self.server = server
                return data
            raise AnisetteError("no anisette server worked (" + " ; ".join(errors) + ")")

    def reset(self) -> dict:
        """Apple refused the machine identity of the anisette data in use, e.g. with GrandSlam's -29004 ("possible
        environment mismatch"): drop it, set up a new one with the same server and return anisette data from it.
        AltServer asks for this (GET /?reset=1) before signing in again; the a option does it by hand."""
        with self.lock:
            self.refused += 1
            server = self.server
            if server is not None:
                state = self.loadState()
                if state.pop(server, None) is not None:
                    self.saveState(state)
                print(f"\nApple refused this computer's anisette identity from {server}, setting up a new one ...")
            data = self.anisette()
            print(f"New anisette identity ready, from {self.server}")
            return data


class AnisetteBridge:
    """Serves AnisetteV3's anisette data to AltServer-Linux on 127.0.0.1, in the JSON format of a v1 anisette server."""

    def __init__(self, provider, host=ANISETTE_HOST):
        self.provider = provider
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                sim = query.get("sim", [None])[0]
                try:
                    if query.get("reset") == ["1"]:
                        # AltServer: Apple refused the anisette data's identity (AnisetteDataManager::ResetProvisioning)
                        status, answer = 200, bridge.provider.reset()
                    else:
                        status, answer = 200, bridge.provider.anisette(sim=sim)
                except AnisetteError as error:
                    print(f"\nCould not get anisette data, so Apple sign-in will fail : {error}")
                    status, answer = 502, {"error": str(error)}
                body = json.dumps(answer).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    # AltServer stopped waiting (it waits 30 seconds); a new identity is still kept for its next try
                    pass

            def log_message(self, format, *args):
                pass

        # A free port, so an anisette-server that is still running from an older version of this script is no problem
        self.httpd = http.server.ThreadingHTTPServer((host, 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://{host}:{self.httpd.server_address[1]}"
        os.environ["ALTSERVER_ANISETTE_SERVER"] = self.url
        DebugPrint(self.url)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def prepare(self):
        """Sets up the anisette identity in the background, so the first sign-in doesn't wait for it."""
        def run():
            try:
                self.provider.anisette()
            except AnisetteError as error:
                print(f"\nCould not get anisette data yet, Apple sign-in will fail until it works : {error}")
        threading.Thread(target=run, daemon=True).start()

    def reset(self):
        """The a option: a new anisette identity, for when Apple refused this one on the phone."""
        try:
            self.provider.reset()
        except AnisetteError as error:
            print(f"Could not set up a new anisette identity : {error}")

    def kill(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class AltServerDaemon:
    def __init__(self):
        self.altserver = None
        self.start()

    def start(self):
        # AltServer-Linux keeps its signing certificate in ./AltServerData, relative to its working directory.
        # Started from another folder it finds no cached certificate, revokes the existing one and makes a new one,
        # which stops every app signed with the old certificate from launching. Always run it from the script folder.
        # In Wi-Fi mode it reaches phones through netmuxd
        self.altserver = StartLogged([ALTSERVER_PATH], "altserver-daemon.log", cwd=CURRENT_DIRECTORY,
                                     env=AltServerEnvironment(Netmuxd_is_on))
        print(f"AltServer daemon started, log : {LogPath('altserver-daemon.log')}")

    def kill(self):
        StopProcess(self.altserver)

    def restart(self):
        self.kill()
        self.start()


def LanAddress() -> str:
    """This computer's IPv4 address on the network its default route goes through: the one a phone on the same
    Wi-Fi reaches it at. Nothing is sent, connecting a UDP socket only picks the route."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return ""


def EndpointHost(endpoint) -> str:
    """The host of host:port or [IPv6]:port"""
    host = endpoint.rsplit(":", 1)[0] if endpoint.count(":") == 1 or endpoint.startswith("[") else endpoint
    return host.strip("[]")


LOOPBACK_STEPS = """
On the iPhone, in the WireGuard app (free on the App Store) :
  1. Tap + (or Add a tunnel), then Create from QR code, and scan the code above
  2. Name the tunnel, e.g. AltStore, and allow adding the VPN configuration
  3. Turn LocalDevVPN off (only one VPN can be on at a time) and turn the WireGuard tunnel on
AltStore's Remote AltServer status (Settings > Remote AltServer) should then say Connected.

Only traffic for 10.7.0.1 goes through the tunnel, so the rest of the phone's traffic is unchanged.
The phone has to be on Wi-Fi and reach this computer, and this script has to be running.
What happens is logged in {log}
"""


class Loopback:
    """The WireGuard tunnel that stands in for LocalDevVPN: altserver-loopback answers it on this computer and sends
    everything the phone addresses to 10.7.0.1 back to the phone, so AltStore's Remote AltServer reaches the phone's
    own pairing service."""

    LOG = "loopback.log"

    def __init__(self):
        self.process = None

    @staticmethod
    def isAvailable() -> bool:
        return LOOPBACK_HELPER_IS_AVAILABLE and IsValidResource(LOOPBACK_HELPER_PATH)

    @staticmethod
    def isSetUp() -> bool:
        return os.path.isfile(LOOPBACK_STATE_PATH)

    def isRunning(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self) -> bool:
        if self.isRunning():
            return True
        if not (self.isAvailable() and self.isSetUp()):
            return False
        self.process = StartLogged([LOOPBACK_HELPER_PATH, "serve", LOOPBACK_STATE_PATH], self.LOG)
        try:
            # It stops right away when it can't use its port or keys
            self.process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            print(f"WireGuard loopback started, log : {LogPath(self.LOG)}")
            return True
        print(f"The WireGuard loopback stopped right away, see {LogPath(self.LOG)}")
        self.process = None
        return False

    def kill(self):
        StopProcess(self.process)
        self.process = None

    @staticmethod
    def savedEndpoint() -> str:
        if not (Loopback.isAvailable() and Loopback.isSetUp()):
            return ""
        result = subprocess.run([LOOPBACK_HELPER_PATH, "endpoint", LOOPBACK_STATE_PATH], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else ""

    def checkAddress(self):
        """At start: warns when the phone's tunnel points at a local address this computer no longer has."""
        saved = EndpointHost(self.savedEndpoint())
        current = LanAddress()
        try:
            local = ipaddress.ip_address(saved).is_private
        except ValueError:
            # A name, e.g. for use away from home, which keeps working when the address changes
            return
        if local and current and saved != current:
            print(f"\nThis computer's address changed from {saved} to {current} since the phone's WireGuard tunnel was "
                  "set up, so the phone can't reach it. Press v and scan the new QR code.\n")

    def setUp(self):
        """The v option: shows the phone's tunnel as a QR code and starts answering it."""
        if not LOOPBACK_HELPER_IS_AVAILABLE:
            print(f"The WireGuard loopback isn't built for {ARCH}")
            return
        if not IsValidResource(LOOPBACK_HELPER_PATH):
            print("The WireGuard loopback hasn't been downloaded yet, press u to download it")
            return
        lan = LanAddress()
        suggestion = self.savedEndpoint() or (f"{lan}:{LOOPBACK_PORT}" if lan else "")
        print("\nThe WireGuard app on the iPhone connects to this computer, which sends AltStore's traffic for the "
              "phone back to it.\nAway from home, that needs your router to forward UDP port "
              f"{LOOPBACK_PORT} to this computer, and your public address or DNS name here instead.")
        prompt = f"Address the phone reaches this computer at [{suggestion}] : " if suggestion else \
            "Address the phone reaches this computer at (IP address or name) : "
        endpoint = getAnswer(prompt).strip() or suggestion
        if not endpoint:
            print("No address entered")
            return
        print("\nMake the terminal window tall enough for the whole code:\n")
        if subprocess.run([LOOPBACK_HELPER_PATH, "show", LOOPBACK_STATE_PATH, endpoint]).returncode != 0:
            return
        print(LOOPBACK_STEPS.format(log=LogPath(self.LOG)))
        FirewallHint(LOOPBACK_PORT)
        self.start()


def FirewallHint(port):
    """ufw drops the phone's packets when it is on and the port isn't allowed (it's off by default on Linux Mint)"""
    if not shutil.which("ufw"):
        return
    result = subprocess.run(["sudo", "-n", "ufw", "status"], capture_output=True, text=True)
    if result.returncode != 0 or "Status: active" not in result.stdout:
        return
    if not re.search(rf"^{port}(/udp)?\s.*ALLOW", result.stdout, re.MULTILINE):
        print(f"The firewall (ufw) is on and may block the phone. Allow it with : sudo ufw allow {port}/udp\n")


def PIDsOf(name) -> list:
    try:
        return subprocess.run(["pidof", name], capture_output=True, text=True).stdout.split()
    except FileNotFoundError:
        return []


# Run as root to start netmuxd: in a session of its own, without a terminal, with its output going straight to
# its log, and prints its process ID. Started with `sudo -b` instead, it would stay attached to the terminal sudo
# opens for it, and what happens to such a background command differs between sudo versions.
NETMUXD_LAUNCHER = """
import subprocess, sys
log_path, log_filter, *command = sys.argv[1:]
with open(log_path, "ab") as log:
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd="/",
                               start_new_session=True,
                               env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "RUST_LOG": log_filter})
print(process.pid)
"""


class Netmuxd:
    def __init__(self):
        self.log_offset = 0
        if Netmuxd_is_on:
            # Also stops a netmuxd left over from an earlier run
            self.kill()
            self.start()

    def start(self) -> bool:
        os.makedirs(LOG_DIRECTORY, exist_ok=True)
        log_path = LogPath("netmuxd.log")
        # Created here so the log belongs to you; netmuxd (as root) only appends to it
        with open(log_path, "ab") as log:
            log.write(f"\n=== {datetime.datetime.now().strftime(TIME_FORMAT)} : {NETMUXD_PATH} "
                      f"{' '.join(NETMUXD_ARGS)} ===\n".encode())
            self.log_offset = log.tell()
        result = subprocess.run(["sudo", sys.executable, "-c", NETMUXD_LAUNCHER, log_path, NETMUXD_LOG_FILTER,
                                 NETMUXD_PATH, *NETMUXD_ARGS],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if result.returncode != 0 or not result.stdout.strip().isdigit():
            message = (result.stderr or result.stdout).strip() or f"exit code {result.returncode}"
            print(f"Could not start netmuxd : {message}")
            return False
        DebugPrint(f"netmuxd PID {result.stdout.strip()}")
        return True

    def kill(self):
        if not PIDsOf("netmuxd"):
            return
        subprocess.run(["sudo", "killall", "netmuxd"])
        if not WaitForProcessToExit("netmuxd", timeout=3):
            # A stopped netmuxd (state T) doesn't act on SIGTERM until it is continued
            subprocess.run(["sudo", "killall", "-9", "netmuxd"])
            WaitForProcessToExit("netmuxd")

    def newLog(self) -> str:
        """What netmuxd wrote to its log since it was last started."""
        try:
            with open(LogPath("netmuxd.log"), "rb") as log:
                log.seek(self.log_offset)
                return log.read().decode(errors="replace")
        except OSError:
            return ""

    def switchWiFi(self):
        global Netmuxd_is_on
        Netmuxd_is_on = True
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        self.kill()
        self.start()

    def switchTether(self):
        global Netmuxd_is_on
        Netmuxd_is_on = False
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        self.kill()
        StartUsbmuxd()


def StartUsbmuxd():
    """Starts usbmuxd unless it is running. The system starts it when a phone is plugged in, but not always."""
    if PIDsOf("usbmuxd"):
        if MuxerAnswers(USBMUXD_SOCKET_PATH):
            return
        # Running without its socket: earlier versions of this script ran netmuxd on /var/run/usbmuxd, and
        # netmuxd deletes that file when it stops, even after usbmuxd has taken it over
        subprocess.run(["sudo", "killall", "usbmuxd"])
        WaitForProcessToExit("usbmuxd")
    os.makedirs(LOG_DIRECTORY, exist_ok=True)
    # Created here so the log belongs to you; usbmuxd (as root) only appends to it
    open(LogPath("usbmuxd.log"), "ab").close()
    subprocess.run(["sudo", "usbmuxd", "--verbose", f"--logfile={LogPath('usbmuxd.log')}"])


def USBPhonePresent(root="/sys/bus/usb/devices") -> bool:
    """Whether an iPhone, iPad or iPod touch is plugged in, from the kernel's list of USB devices."""
    try:
        entries = os.listdir(root)
    except OSError:
        return False
    for entry in entries:
        try:
            with open(os.path.join(root, entry, "idVendor")) as vendor:
                if vendor.read().strip() != "05ac":
                    continue
            with open(os.path.join(root, entry, "idProduct")) as product:
                # The product IDs usbmuxd's udev rule handles
                if 0x1290 <= int(product.read().strip(), 16) <= 0x12AF:
                    return True
        except (OSError, ValueError):
            continue
    return False


def WaitForProcessToExit(name, timeout=5) -> bool:
    deadline = time.monotonic() + timeout
    while PIDsOf(name):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def WaitForProcess(name, timeout=5) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if PIDsOf(name):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def SwitchToWiFi(netmuxd, altserverdaemon):
    if not NETMUXD_IS_AVAILABLE:
        print(f"Wi-Fi mode needs netmuxd, which is not available for {ARCH}. Staying in USB tethered mode")
        return
    results = {}
    plugged_in = USBPhonePresent()
    if plugged_in:
        # Phones plugged in now get Wi-Fi sync turned on, which they need to be found over Wi-Fi. Earlier versions
        # of this script stopped usbmuxd in Wi-Fi mode, so it may need starting.
        StartUsbmuxd()
        results = EnableWifiSync(wait=DEVICE_WAIT)
    names = {udid: DeviceValue(udid, False, "DeviceName") or udid for udid in results}
    ReportWifiSync(results, names)
    if Netmuxd_is_on and MuxerAnswers(NETMUXD_SOCKET_PATH):
        print("Already in Wi-Fi mode")
    else:
        print("netmuxd isn't answering, restarting it ..." if Netmuxd_is_on
              else "Switching from USB tethered mode to Wi-Fi mode ...")
        netmuxd.switchWiFi()
        altserverdaemon.restart()
        if not WaitForMuxer(NETMUXD_SOCKET_PATH):
            print("Switched to Wi-Fi mode, but netmuxd isn't answering")
            DiagnoseNetmuxd(netmuxd)
            return
        print("Now in Wi-Fi mode")
    if not results:
        if plugged_in:
            print("A phone is plugged in, but usbmuxd doesn't list it. Unlock it, tap Trust if it asks, and press w again")
        else:
            print("No phone is plugged in. To set up a phone for Wi-Fi mode, plug it in once and press w again")
        return
    ready = [udid for udid, result in results.items() if result in ("on", "turned on")]
    if not ready:
        return
    print(f"Looking for {', '.join(names[udid] for udid in ready)} over Wi-Fi ...")
    found = WaitForWifiDevices(ready)
    for udid in ready:
        if udid in found:
            problem = CheckWifiConnection(udid)
            if problem:
                print(f"Found {names[udid]} over Wi-Fi, but couldn't connect to it there : {problem}\n"
                      "AltStore can't refresh it over Wi-Fi until this works (it fails with AltServer.ServerError "
                      f"2001). Details are in {LogPath('netmuxd.log')}")
            else:
                print(f"Found {names[udid]} over Wi-Fi and connected to it. You can unplug it: AltStore can refresh "
                      "it over Wi-Fi while this script runs")
        else:
            print(f"{names[udid]} has not shown up over Wi-Fi yet.")
            log_text = netmuxd.newLog()
            DescribeWifiDiscovery(log_text)
            for line in NetmuxdMessages(log_text, only_discovery=True)[-8:]:
                print(f"    {line}")
            print("Keep it unlocked and on the same Wi-Fi network, unplug it and press p in a minute to check.\n"
                  "If it never shows up, the network may keep devices from seeing each other (guest networks and\n"
                  f"some mesh routers do), or a firewall may block mDNS (UDP port 5353). Details are in "
                  f"{LogPath('netmuxd.log')}")


def SwitchToTether(netmuxd, altserverdaemon):
    if not Netmuxd_is_on:
        print("Already in USB tethered mode")
        return
    print("Switching from Wi-Fi mode to USB tethered mode ...")
    netmuxd.switchTether()
    altserverdaemon.restart()
    if WaitForMuxer(USBMUXD_SOCKET_PATH):
        print("Now in USB tethered mode")
    else:
        print(f"Switched to USB tethered mode, but usbmuxd isn't answering. See {LogPath('usbmuxd.log')}")


def getSUDO():
    if os.geteuid() == 0:
        return
    # Credentials may still be cached from an earlier sudo
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
        return
    for _ in range(3):
        password = getSecret("Enter sudo password : ")
        result = subprocess.run(["sudo", "-S", "-p", "", "true"], input=password + "\n",
                                capture_output=True, text=True)
        if result.returncode == 0:
            return
        print(f"sudo failed : {result.stderr.strip() or 'wrong password?'}")
    print("Could not get sudo, which Wi-Fi mode needs to run netmuxd")
    sys.exit(-1)


def ParseVersion(text) -> tuple:
    parts = []
    for piece in text.strip().split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts)


Ideviceinfo_missing_reported = False


def AltServerEnvironment(network):
    """The AltServer daemon's environment: netmuxd for phones on the network in Wi-Fi mode, and the pairing helper
    it runs when AltStore's Remote AltServer setup asks for a pairing file."""
    env = MuxerEnvironment(network) or dict(os.environ)
    if IsValidResource(PAIRING_HELPER_PATH):
        env["ALTSERVER_PAIRING_HELPER"] = PAIRING_HELPER_PATH
    return env


def MuxerEnvironment(network):
    """The environment for libimobiledevice programs that talk to a phone over the network (netmuxd) or USB."""
    return dict(os.environ, **NETMUXD_ENVIRONMENT) if network else None


def DeviceValue(udid, network, key) -> str:
    if network:
        # The way AltServer connects, so this works whichever libimobiledevice the system has
        return WifiDeviceValue(udid, key)
    try:
        result = subprocess.run(["ideviceinfo", "-u", udid, "-k", key], capture_output=True, text=True)
    except FileNotFoundError:
        global Ideviceinfo_missing_reported
        if not Ideviceinfo_missing_reported:
            Ideviceinfo_missing_reported = True
            print("ideviceinfo not found, so phones show up without their names. Install libimobiledevice-utils "
                  "(see README)")
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


class MuxError(Exception):
    pass


class LockdownError(Exception):
    pass


def ReadExactly(sock, size) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise MuxError("the connection was closed")
        data += chunk
    return data


class Muxer:
    """A client for the usbmuxd protocol (plist messages), which usbmuxd and netmuxd both serve on one socket."""

    def __init__(self, path=None, timeout=10):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(timeout)
        try:
            self.sock.connect(path or USBMUXD_SOCKET_PATH)
        except OSError:
            self.sock.close()
            raise
        self.tag = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.sock.close()

    def request(self, message_type, **fields) -> dict:
        self.tag += 1
        payload = plistlib.dumps({"MessageType": message_type, "ProgName": "AltServer-Linux-PyScript",
                                  "ClientVersionString": "AltServer-Linux-PyScript", "kLibUSBMuxVersion": 3, **fields})
        # Header: length, version 1 (plist), message 8 (plist), tag
        self.sock.sendall(struct.pack("<IIII", 16 + len(payload), 1, 8, self.tag) + payload)
        length = struct.unpack("<IIII", ReadExactly(self.sock, 16))[0]
        return plistlib.loads(ReadExactly(self.sock, length - 16))

    def usbDevices(self) -> list:
        """(DeviceID, UDID) of every phone connected over USB."""
        devices = []
        for device in self.request("ListDevices").get("DeviceList", []):
            properties = device.get("Properties", {})
            if properties.get("ConnectionType") == "USB" and properties.get("SerialNumber"):
                devices.append((device.get("DeviceID", properties.get("DeviceID")), properties["SerialNumber"]))
        return devices

    def pairRecord(self, udid) -> dict:
        answer = self.request("ReadPairRecord", PairRecordID=udid)
        if "PairRecordData" not in answer:
            raise MuxError("this computer has no pairing record for the phone (trust the computer on the phone first)")
        return plistlib.loads(answer["PairRecordData"])

    def connect(self, device_id, port):
        """Connects to a port on the phone. Afterwards this socket is a stream to that port."""
        answer = self.request("Connect", DeviceID=device_id, PortNumber=socket.htons(port))
        if answer.get("Number") != 0:
            raise MuxError(f"could not connect to the phone (usbmuxd result {answer.get('Number')})")
        return self.sock


class Lockdown:
    """Just enough of lockdownd's protocol to read and set values, with this computer's pairing record."""

    LABEL = "AltServer-Linux-PyScript"

    def __init__(self, sock, pair_record):
        self.sock = sock
        if self.request("QueryType").get("Type") != "com.apple.mobile.lockdown":
            raise LockdownError("the phone did not answer like lockdownd")
        session = {"HostID": pair_record["HostID"]}
        if pair_record.get("SystemBUID"):
            session["SystemBUID"] = pair_record["SystemBUID"]
        answer = self.request("StartSession", **session)
        if "Error" in answer:
            # InvalidHostID: the phone no longer trusts this computer's pairing record
            raise LockdownError(answer["Error"])
        self.session_id = answer.get("SessionID")
        if answer.get("EnableSessionSSL"):
            self.startTLS(pair_record)

    def request(self, name, **fields) -> dict:
        message = plistlib.dumps({"Label": self.LABEL, "Request": name, **fields})
        self.sock.sendall(struct.pack(">I", len(message)) + message)
        length = struct.unpack(">I", ReadExactly(self.sock, 4))[0]
        return plistlib.loads(ReadExactly(self.sock, length))

    def startTLS(self, pair_record):
        # lockdownd authenticates this computer by the client certificate from the pairing record, and presents a
        # certificate of its own that no CA signed
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        try:
            context.set_ciphers("ALL:!aNULL:!eNULL:@SECLEVEL=0")
        except ssl.SSLError:
            pass
        context.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "host.pem")
            with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as output:
                output.write(pair_record["HostCertificate"].rstrip(b"\n") + b"\n" + pair_record["HostPrivateKey"])
            context.load_cert_chain(path)
        self.sock = context.wrap_socket(self.sock)

    def getValue(self, domain, key):
        fields = {"Key": key} if domain is None else {"Domain": domain, "Key": key}
        return self.request("GetValue", **fields).get("Value")

    def setValue(self, domain, key, value):
        answer = self.request("SetValue", Domain=domain, Key=key, Value=value)
        if "Error" in answer:
            raise LockdownError(answer["Error"])

    def close(self):
        try:
            if self.session_id:
                self.request("StopSession", SessionID=self.session_id)
        except (OSError, MuxError, ValueError):
            pass
        self.sock.close()


def NetworkAddress(data):
    """The IP address in the NetworkAddress a muxer lists for a phone on the network, read the way AltServer's copy
    of libimobiledevice reads it: as a BSD sockaddr, with the length in byte 0 and the address family in byte 1.
    None when it isn't in that layout, which AltServer can't connect with."""
    data = bytes(data or b"")
    if len(data) >= 8 and data[1] == 0x02:  # AF_INET
        return socket.inet_ntop(socket.AF_INET, data[4:8])
    if len(data) >= 24 and data[1] == 0x1E:  # AF_INET6 (BSD)
        return socket.inet_ntop(socket.AF_INET6, data[8:24])
    return None


def WifiLockdown(udid, port=LOCKDOWN_PORT, timeout=10) -> "Lockdown":
    """A lockdown session with a phone over Wi-Fi, opened the way AltServer opens it: the address and pairing record
    from netmuxd, then straight to the phone. Raises OSError, MuxError, LockdownError or ValueError."""
    with Muxer(NETMUXD_SOCKET_PATH, timeout) as mux:
        devices = mux.request("ListDevices").get("DeviceList", [])
    properties = next((device.get("Properties", {}) for device in devices
                       if device.get("Properties", {}).get("SerialNumber") == udid
                       and device.get("Properties", {}).get("ConnectionType") == "Network"), None)
    if properties is None:
        raise MuxError("netmuxd doesn't list it over Wi-Fi")
    address = NetworkAddress(properties.get("NetworkAddress"))
    if address is None:
        raise MuxError("netmuxd lists its address in a layout AltServer can't read. Press u to get the netmuxd "
                       "build that fixes this")
    with Muxer(NETMUXD_SOCKET_PATH, timeout) as mux:
        pair_record = mux.pairRecord(udid)
    sock = socket.create_connection((address, port), timeout=timeout)
    try:
        return Lockdown(sock, pair_record)
    except BaseException:
        sock.close()
        raise


def CheckWifiConnection(udid, port=LOCKDOWN_PORT) -> str:
    """Empty when AltServer can connect to the phone over Wi-Fi, otherwise why not."""
    try:
        lockdown = WifiLockdown(udid, port)
    except (OSError, MuxError, LockdownError, ValueError) as error:
        return str(error) or type(error).__name__
    lockdown.close()
    return ""


def WifiDeviceValue(udid, key, port=LOCKDOWN_PORT) -> str:
    """A lockdown value of a phone on the network, such as DeviceName, or empty when it can't be read."""
    try:
        lockdown = WifiLockdown(udid, port)
    except (OSError, MuxError, LockdownError, ValueError):
        return ""
    try:
        value = lockdown.getValue(None, key)
    except (OSError, ValueError):
        value = None
    finally:
        lockdown.close()
    return value if isinstance(value, str) else ""


def EnableWifiSync(udids=None, wait=0) -> dict:
    """Turns on Wi-Fi sync on the phones connected over USB (all of them, or those in udids).

    A phone only announces itself on the network, which Wi-Fi mode needs, once Wi-Fi sync is on. Finder and iTunes
    turn it on with "Show this iPhone when on Wi-Fi"; Linux has nothing that does, so this sets the same lockdown value
    with this computer's pairing record. Returns {UDID: "on", "turned on" or an error message}.
    """
    results = {}
    deadline = time.monotonic() + wait
    while True:
        try:
            with Muxer() as mux:
                devices = mux.usbDevices()
        except (OSError, MuxError, ValueError) as error:
            DebugPrint(f"Could not list devices for Wi-Fi sync : {error}")
            devices = []
        # A phone shows up a moment after usbmuxd starts
        if devices or time.monotonic() >= deadline:
            break
        time.sleep(1)
    for device_id, udid in devices:
        if udids is not None and udid not in udids:
            continue
        try:
            with Muxer() as mux:
                pair_record = mux.pairRecord(udid)
            with Muxer() as mux:
                lockdown = Lockdown(mux.connect(device_id, LOCKDOWN_PORT), pair_record)
                try:
                    if lockdown.getValue(WIRELESS_LOCKDOWN_DOMAIN, "EnableWifiConnections") is True:
                        results[udid] = "on"
                    else:
                        lockdown.setValue(WIRELESS_LOCKDOWN_DOMAIN, "EnableWifiConnections", True)
                        results[udid] = "turned on"
                finally:
                    lockdown.close()
        except LockdownError as error:
            if str(error) == "InvalidHostID":
                results[udid] = ("the phone no longer trusts this computer: unplug it, plug it back in, tap Trust "
                                 "and try again")
            else:
                results[udid] = f"could not turn on Wi-Fi sync ({error})"
        except (OSError, MuxError, ValueError, KeyError, ssl.SSLError) as error:
            results[udid] = f"could not turn on Wi-Fi sync ({error or type(error).__name__})"
    return results


def MuxerDevices(path) -> list:
    """(UDID, connection type) of each device the muxer on path lists. Raises OSError or MuxError without one."""
    with Muxer(path) as mux:
        answer = mux.request("ListDevices")
    if not isinstance(answer.get("DeviceList"), list):
        raise MuxError(f"unexpected answer to ListDevices : {answer}")
    devices = []
    for device in answer["DeviceList"]:
        properties = device.get("Properties", {})
        if properties.get("SerialNumber"):
            devices.append((properties["SerialNumber"], properties.get("ConnectionType", "")))
    return devices


def MuxerAnswers(path) -> bool:
    try:
        MuxerDevices(path)
        return True
    except (OSError, MuxError, ValueError):
        return False


def WaitForMuxer(path, timeout=MUXER_WAIT) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if MuxerAnswers(path):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def NetmuxdProcesses() -> list:
    """(PID, state, command line) of each running netmuxd."""
    try:
        result = subprocess.run(["ps", "-o", "pid=,stat=,args=", "-C", "netmuxd"], capture_output=True, text=True)
    except FileNotFoundError:
        return [(pid, "?", "netmuxd") for pid in PIDsOf("netmuxd")]
    processes = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2:
            processes.append((parts[0], parts[1], parts[2] if len(parts) > 2 else ""))
    return processes


def RequiredGlibc(path):
    """The newest glibc version the program at path needs, as a tuple, or None."""
    try:
        with open(path, "rb") as program:
            versions = re.findall(rb"GLIBC_(\d+)\.(\d+)", program.read())
    except OSError:
        return None
    return max(((int(major), int(minor)) for major, minor in versions), default=None)


def SystemGlibc():
    """This system's glibc version as a tuple, or None (for example with musl)."""
    try:
        name, version = os.confstr("CS_GNU_LIBC_VERSION").split()
        major, minor = version.split(".")[:2]
        return (int(major), int(minor))
    except (AttributeError, ValueError, OSError):
        return None


def NetmuxdMessages(log_text, only_discovery=False) -> list:
    """netmuxd's log lines without the device lists it prints for every ListDevices request."""
    lines = []
    for line in log_text.splitlines():
        if not line.strip() or line[0].isspace() or line.strip() in ("{", "}") or line.startswith("DeviceList"):
            continue
        if only_discovery and not any(word in line for word in ("netmuxd::mdns", "netmuxd::pairing_file",
                                                                 "ERROR", "WARN")):
            continue
        lines.append(line)
    return lines


def SignalDescription(number) -> str:
    """For example "was killed by SIGILL (Illegal instruction)"."""
    try:
        return f"was killed by {signal.Signals(number).name} ({signal.strsignal(number)})"
    except ValueError:
        return f"was killed by signal {number}"


def DiagnoseNetmuxd(netmuxd):
    """Prints why netmuxd isn't answering: whether it runs, in which state, and what it wrote to its log."""
    processes = NetmuxdProcesses()
    output = netmuxd.newLog()
    if not processes:
        print("netmuxd is not running.")
        if not output.strip():
            # Nothing in the log, so see whether it can run on this system at all
            try:
                result = subprocess.run([NETMUXD_PATH, "--help"], capture_output=True, text=True, timeout=10)
                if result.returncode < 0:
                    output = (result.stderr + result.stdout).strip() or f"netmuxd --help {SignalDescription(-result.returncode)}"
                elif result.returncode != 0:
                    output = (result.stderr + result.stdout).strip() or f"exit code {result.returncode}"
                if result.returncode == -signal.SIGILL:
                    print("netmuxd crashes with an illegal instruction: this netmuxd build uses processor instructions "
                          "this computer's processor doesn't have.")
            except (OSError, subprocess.TimeoutExpired) as error:
                output = str(error)
    for pid, state, args in processes:
        stopped = ", stopped" if state.startswith("T") else ""
        print(f"netmuxd is running : PID {pid}, state {state}{stopped} : {args}")
    needed, system = RequiredGlibc(NETMUXD_PATH), SystemGlibc()
    if needed and system and needed > system:
        print(f"This netmuxd build needs glibc {needed[0]}.{needed[1]} or newer, and this system has "
              f"{system[0]}.{system[1]}, so it can't run here.")
    lines = NetmuxdMessages(output)[-10:]
    if lines:
        print(f"Last lines from netmuxd ({LogPath('netmuxd.log')}) :")
        for line in lines:
            print(f"    {line}")
    else:
        print(f"netmuxd wrote nothing to {LogPath('netmuxd.log')}")


def DescribeWifiDiscovery(log_text):
    """Says what netmuxd saw of phones announcing themselves on the network, from its log."""
    resolved = log_text.count("Resolved service")
    unmatched = log_text.count("No paired device matched")
    if resolved == 0:
        print("netmuxd hasn't seen any iPhone or iPad announce itself on this network (Bonjour service\n"
              "_apple-mobdev2._tcp).")
    elif unmatched and "matched UDID" not in log_text and "Found UDID" not in log_text:
        print(f"netmuxd sees {resolved} announcement(s) on the network, but none matches a phone paired with this\n"
              "computer (pairing records are in /var/lib/lockdown).")


def WaitForWifiDevices(udids, timeout=WIFI_DISCOVERY_WAIT) -> set:
    """The UDIDs among udids that the muxer lists as connected over the network, waiting up to timeout seconds."""
    def key(udid):
        return str(udid).replace("-", "").upper()
    wanted = {key(udid): udid for udid in udids}
    found = set()
    deadline = time.monotonic() + timeout
    while True:
        try:
            for serial, connection in MuxerDevices(NETMUXD_SOCKET_PATH):
                udid = wanted.get(key(serial))
                if udid and connection == "Network":
                    found.add(udid)
        except (OSError, MuxError, ValueError) as error:
            DebugPrint(f"Could not list devices : {error}")
        if len(found) == len(wanted) or time.monotonic() >= deadline:
            return found
        time.sleep(1)


def ReportWifiSync(results, names=None, quiet_when_on=False):
    names = names or {}
    for udid, result in results.items():
        name = names.get(udid) or DeviceValue(udid, False, "DeviceName") or udid
        if result == "turned on":
            print(f"Turned on Wi-Fi sync on {name}, so Wi-Fi mode can find it when it is on the same network")
        elif result == "on":
            if not quiet_when_on:
                print(f"Wi-Fi sync is on for {name}")
        else:
            print(f"{name} : {result}. Wi-Fi mode may not find it")


class iDevice:
    def __init__(self, name, UDID, network=False):
        self.name = name
        self.UDID = UDID
        self.network = network


class DeviceManager:
    def __init__(self):
        self.devices = []

    @staticmethod
    def findUDIDs(problems=None) -> list:
        """(UDID, over network) of each phone found. Muxers that don't answer are noted in problems."""
        problems = {} if problems is None else problems
        found = []
        try:
            found = [(udid, False) for udid, connection in MuxerDevices(USBMUXD_SOCKET_PATH) if connection == "USB"]
        except (OSError, MuxError, ValueError) as error:
            # In Wi-Fi mode usbmuxd only needs to run while a phone is plugged in
            if not Netmuxd_is_on:
                problems["usbmuxd"] = error
        if Netmuxd_is_on:
            usb = {udid for udid, _ in found}
            try:
                found += [(udid, True) for udid, connection in MuxerDevices(NETMUXD_SOCKET_PATH)
                          if connection == "Network" and udid not in usb]
            except (OSError, MuxError, ValueError) as error:
                problems["netmuxd"] = error
        return found

    def getDevices(self) -> list[iDevice]:
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        self.devices = []
        problems = {}
        found = self.findUDIDs(problems)
        # A phone shows up a moment after it is plugged in or after switching modes
        deadline = time.monotonic() + DEVICE_WAIT
        while not found and time.monotonic() < deadline:
            time.sleep(1)
            problems = {}
            found = self.findUDIDs(problems)
        DebugPrint(found)
        for muxer, error in problems.items():
            socket_path = NETMUXD_SOCKET_PATH if muxer == "netmuxd" else USBMUXD_SOCKET_PATH
            fix = "press w to restart it" if muxer == "netmuxd" else "press t to start it"
            print(f"{muxer} isn't answering on {socket_path} ({error}): {fix}. Details are in {LogPath(muxer + '.log')}")
        if not found:
            mode = "Wi-Fi" if Netmuxd_is_on else "USB tethered"
            print(f"No devices found ({mode} mode)")
            if Netmuxd_is_on:
                print("Over Wi-Fi the phone has to be unlocked, on the same network as this computer and have Wi-Fi\n"
                      "sync turned on: plug it in once and press w, and the script turns Wi-Fi sync on. Plugged in,\n"
                      "check that it shows up in `lsusb`.")
            else:
                print("Unlock the phone and check that it shows up in `lsusb`. If you just switched modes, unplug it and\n"
                      "plug it back in.")
            print(f"Details are in {LogPath(('netmuxd' if Netmuxd_is_on else 'usbmuxd') + '.log')}")
        for udid, network in found:
            name = DeviceValue(udid, network, "DeviceName") or "Unknown device"
            self.devices.append(iDevice(name=name, UDID=udid, network=network))
        return self.devices


class InstallationManager:
    def __init__(self):
        self.selectedDevice = None
        self.account = ""
        self.password = ""
        self.filePath = None

    def selectDevice(self, devices: list[iDevice]):
        if len(devices) == 1:
            self.selectedDevice = devices[0]
            connection = " over Wi-Fi" if devices[0].network else ""
            print(f"Installing to {devices[0].name} ({devices[0].UDID}){connection}")
            return
        for i in range(len(devices)):
            connection = " (Wi-Fi)" if devices[i].network else ""
            print(f"[{i}] : {devices[i].name} , {devices[i].UDID}{connection}")
        answer = getAnswer("Enter the index of the device for installation : ").strip()
        if answer.isdigit() and int(answer) < len(devices):
            self.selectedDevice = devices[int(answer)]
        else:
            print("Invalid index")
            self.selectedDevice = None

    def getAccount(self):
        ac = getAnswer("Enter your Apple ID : ").strip()
        self.account = ac

    def getPassword(self):
        pd = getSecret("Enter password of the Apple ID : ")
        self.password = pd

    def selectFile(self):
        """For the f option: asks for the .ipa file to install."""
        # Terminals add quotes when a file is dragged in, and ~ is not expanded without a shell
        filePath = os.path.expanduser(getAnswer("Enter the path of the .ipa file : ").strip().strip("'\""))
        if filePath == "":
            self.filePath = None
            print("No file path entered")
        elif not os.path.isfile(filePath):
            self.filePath = None
            print(f"File not found : {filePath}")
        else:
            self.filePath = os.path.abspath(filePath)

    def confirmCompatibility(self) -> bool:
        device = self.selectedDevice
        version_text = DeviceValue(device.UDID, device.network, "ProductVersion")
        version = ParseVersion(version_text)
        if not version:
            print("Could not read the device's iOS version, skipping compatibility checks")
            return True
        print(f"{device.name} is running iOS {version_text}")
        if self.filePath in (ALTSTORE_PATH, PATCHED_ALTSTORE_PATH) and Latest_AltStore_MinOS and version < ParseVersion(Latest_AltStore_MinOS):
            print(f"AltStore {Latest_AltStore_Version} requires iOS {Latest_AltStore_MinOS} or later")
            return getAnswer("Install anyway ? (y/n) : ").lower() == 'y'
        if UsesPatchedAltServer():
            # The patched build carries the iOS 18 and iOS 26.4 fixes
            return True
        if version >= IOS_SIGNATURE_REJECTED:
            print(f"\nWARNING : there is no patched AltServer build for {ARCH}, so this uses AltServer-Linux v0.0.5,\n"
                  "which signs apps with the ldid from AltServer 1.5 (2022). iOS 26.4 and later reject those\n"
                  "signatures, so AltStore and other apps installed this way crash on launch.\n")
            return getAnswer("Install anyway ? (y/n) : ").lower() == 'y'
        if version >= IOS_PROFILE_REMOVAL_BREAKS:
            print("Note : with a free Apple ID, AltServer-Linux v0.0.5 removes other free provisioning profiles\n"
                  "while installing; on iOS 18+ that can leave your other sideloaded apps unverified.")
        return True

    def run(self):
        # Pass an argument list, not a shell string, so passwords with quotes and paths with spaces arrive intact.
        # AltServer-Linux only takes the password as an argument, so it is still visible in `ps` while it runs.
        subprocess.run([ALTSERVER_PATH, "-u", self.selectedDevice.UDID, "-a", self.account,
                        "-p", self.password, self.filePath], cwd=CURRENT_DIRECTORY,
                       env=MuxerEnvironment(self.selectedDevice.network))

    def getInfo(self) -> list:
        return [self.selectedDevice.name, self.account, "<hidden>", self.filePath]


def main():
    if CheckNetworkConnection() == False:
        print("Please connect to network and re-run the script")
        input("Press enter to exit : ")
        exit(-1)
    # Before anything starts in the background, so a restart with the new version leaves nothing behind
    SelfUpdate()
    CheckResource()
    try:
        # Nothing runs in the background yet, so updates are used right away without a restart
        if CheckUpdate():
            DownloadUpdates()
    except (requests.RequestException, RuntimeError, KeyError, ValueError) as error:
        print(f"Skipping update check : {error}")
    if NETMUXD_IS_AVAILABLE:
        getSUDO()
    anisette = AnisetteBridge(AnisetteV3(AnisetteV3Servers(), ANISETTE_STATE_PATH))
    anisette.prepare()
    netmuxd = Netmuxd()
    altserverdaemon = AltServerDaemon()
    # Once it's set up (the v option), the phone's WireGuard tunnel is answered whenever the script runs
    loopback = Loopback()
    if loopback.isSetUp():
        loopback.checkAddress()
        loopback.start()
    if Netmuxd_is_on and not WaitForMuxer(NETMUXD_SOCKET_PATH):
        print("Wi-Fi mode : netmuxd isn't answering")
        DiagnoseNetmuxd(netmuxd)

    stopped = False

    def stopAll():
        nonlocal stopped
        if stopped:
            return
        stopped = True
        altserverdaemon.kill()
        loopback.kill()
        anisette.kill()
        if Netmuxd_is_on:
            netmuxd.kill()

    # Also stop the background processes on Ctrl+C or when the terminal is closed
    atexit.register(stopAll)
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, lambda number, frame: sys.exit(128 + number))

    device_manager = DeviceManager()
    installaion_manager = InstallationManager()
    print(HELP_MSG)
    while True:
        option = getAnswer("Enter OPTION to continue : ").lower()

        if option in ('i', 'f'):
            if option == 'f':
                installaion_manager.selectFile()
                if installaion_manager.filePath == None:
                    continue
            else:
                try:
                    installaion_manager.filePath = DownloadPatchedAltStore()
                except (requests.RequestException, RuntimeError, ValueError, KeyError) as error:
                    print(f"Could not download the latest patched AltStore: {error}")
                    continue
            devices = device_manager.getDevices()
            if len(devices) == 0:
                continue
            installaion_manager.selectDevice(devices=devices)
            if installaion_manager.selectedDevice == None:
                continue
            if not installaion_manager.selectedDevice.network:
                # So the phone can be refreshed over Wi-Fi later
                ReportWifiSync(EnableWifiSync([installaion_manager.selectedDevice.UDID]),
                               {installaion_manager.selectedDevice.UDID: installaion_manager.selectedDevice.name},
                               quiet_when_on=True)
            installaion_manager.getAccount()
            installaion_manager.getPassword()
            if not installaion_manager.confirmCompatibility():
                continue
            DebugPrint(installaion_manager.getInfo())
            installaion_manager.run()

        elif option == 'w':
            SwitchToWiFi(netmuxd, altserverdaemon)

        elif option == 't':
            SwitchToTether(netmuxd, altserverdaemon)

        elif option == 'v':
            loopback.setUp()

        elif option == 'a':
            anisette.reset()

        elif option == 'e':
            stopAll()
            break

        elif option == 'h':
            print(HELP_MSG)

        elif option == 'p':
            devices = device_manager.getDevices()
            for d in devices:
                print(f"{d.name} , {d.UDID} , {'Wi-Fi' if d.network else 'USB'}")

        elif option == 'u':
            if Update():
                stopAll()
                RestartScript()

        else:
            print("Invalid option")


HELP_MSG = """
#####################################
#  Welcome to the AltServer script  #
#####################################

ScriptUsage: [OPTION]

OPTIONS
    i, --Install AltStore
        Install AltStore to your device
    f, --Install an ipa file
        Install an ipa file of your choice to your device
    w, --Switch to wifi daemon mode (Default using it after launch)
        Switch and restart to wifi daemon mode to refresh apps or AltStore. A phone that is plugged in gets
        Wi-Fi sync turned on, which it needs to be found over Wi-Fi
    t, --Switch to usb tethered daemon mode
        Switch and restart to usb tethered daemon mode to refresh apps or AltStore
    v, --Set up the WireGuard loopback
        Use the WireGuard app instead of LocalDevVPN for AltStore's Remote AltServer : shows the tunnel as a
        QR code to scan in WireGuard, and answers it on this computer whenever the script runs
    a, --Set up new anisette data
        When Apple refuses this computer's anisette data (error -29004, "possible environment mismatch"), drop
        it and set up a new identity. Installing from here does this by itself; use it after the error on the phone
    e, --Exit
        Exit script
    h, --Help
        Show this message
    p, --Pair
        Show paired devices
    u, --Update
        Update AltServer, AltStore, netmuxd, the helpers and this script, and restart it

Logs of the background processes are in the logs folder next to main.py

For more information:
https://github.com/powenn/AltServer-Linux-PyScript

"""

if __name__ == '__main__':
    DebugPrint("Script Start")
    DebugPrint(
        f"RUNNING AT {CURRENT_DIRECTORY} , RESOURCE_DIR : {RESOURCE_DIRECTORY}")
    DebugPrint(f"ARCH : {ARCH} , NETMUXD_AVAILABLE : {NETMUXD_IS_AVAILABLE}")
    main()
