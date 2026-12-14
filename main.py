import os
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

# AltServer
# NyaMisty's AltServer-Linux v0.0.5 is built on AltServer-Windows 1.5.0 (2022): apps it signs crash on launch on
# iOS 26.4 and later, and Apple's sign-in servers answer its requests with HTTP 503. This repository builds
# AltServer-Linux with the ldid from AltServer-Windows 1.7.4, the iOS 18 provisioning profile fix and AltSign's current
# sign-in requests (see the altserver folder) and publishes it as a release. Keep ALTSERVER_RELEASE equal to
# RELEASE_TAG in altserver/versions.env. Architectures without a patched build still get v0.0.5.
ALTSERVER_REPO = "IStoleThis/Testing"
ALTSERVER_RELEASE = "altserver-ldid-1.7.4-r3"
PATCHED_ALTSERVER_ARCHS = ("x86_64", "aarch64")

# ANISETTE-SERVER
ANISETTE_HOST = "127.0.0.1"
ANISETTE_PORT = 6969
# The first start of anisette-server downloads Apple's libraries, which can take a while
ANISETTE_STARTUP_TIMEOUT = 120

# AltStore
ALTSTORE_BUNDLE_ID = "com.rileytestut.AltStore"

# iOS versions with known problems in AltServer-Linux v0.0.5 (not in the patched build)
# - iOS 18: removing free provisioning profiles during install leaves apps unverified (fixed upstream in AltServer 1.7.2)
# - iOS 26.4: signatures from the bundled ldid are rejected, apps crash on launch (fixed upstream in AltServer 1.7.4)
IOS_PROFILE_REMOVAL_BREAKS = (18, 0)
IOS_SIGNATURE_REJECTED = (26, 4)

# How long to keep looking when no device is found
DEVICE_WAIT = 3

# ARCH
ARCH = platform.machine()
if ARCH == "armv7l":
    ARCH = "armv7"
NETMUXD_AVAILABLE_ARCHS = ("x86_64", "aarch64", "armv7")
NETMUXD_IS_AVAILABLE = ARCH in NETMUXD_AVAILABLE_ARCHS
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
Latest_Anisette_Server_Version = ""

# PATH AND URL
"""
URL value default is "" , value will be update with FetchVersion()
"""
VERSION_JSON_PATH = os.path.join(CURRENT_DIRECTORY, "version.json")

ALTSERVER_PATH = os.path.join(RESOURCE_DIRECTORY, "AltServer")
Altserver_URL = ""

ALTSTORE_PATH = os.path.join(RESOURCE_DIRECTORY, "AltStore.ipa")
AltStore_URL = ""

NETMUXD_PATH = os.path.join(RESOURCE_DIRECTORY, "netmuxd")
Netmuxd_URL = ""

ANISETTE_SERVER_PATH = os.path.join(RESOURCE_DIRECTORY, "anisette-server")
Anisette_Server_URL = ""

SCRIPT_PATH = os.path.realpath(__file__)
SCRIPT_URL = f"https://raw.githubusercontent.com/{SCRIPT_REPO}/{SCRIPT_BRANCH}/main.py"

# UPDATABLE BOOLS
"""
Default is false , value will be update with CheckUpdate()
"""
AltServer_Is_Updatable = False
AltStore_Is_Updatable = False
Nermuxd_Is_Updatable = False
Anisette_Server_Is_Updatable = False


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

    global Latest_AltServer_Version, Latest_AltStore_Version, Latest_AltStore_MinOS, Latest_Anisette_Server_Version, Latest_Netmuxd_Version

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
    Netmuxd_Release = GitHubLatestRelease("jkcoxson/netmuxd")
    Latest_Netmuxd_Version = Netmuxd_Release["tag_name"]
    Latest_Anisette_Server_Version = GitHubLatestRelease("Dadoum/Provision")["tag_name"]

    global Altserver_URL, AltStore_URL, Netmuxd_URL, Anisette_Server_URL, Version_Fetched

    if UsesPatchedAltServer():
        Altserver_URL = f"https://github.com/{ALTSERVER_REPO}/releases/download/{ALTSERVER_RELEASE}/AltServer-{ARCH}"
    else:
        Altserver_URL = f"https://github.com/NyaMisty/AltServer-Linux/releases/download/{Latest_AltServer_Version}/AltServer-{ARCH}"
    global NETMUXD_IS_AVAILABLE, Netmuxd_is_on
    asset_names = (f"netmuxd-{ARCH}-unknown-linux-gnu.tar.gz", f"{ARCH}-linux-netmuxd")
    asset = next((asset for asset in Netmuxd_Release["assets"]
                  if asset["name"] in asset_names), None)
    Netmuxd_URL = asset["browser_download_url"] if asset else ""
    if NETMUXD_IS_AVAILABLE and asset is None:
        print(f"No netmuxd release asset for {ARCH}; using USB tethered mode")
        NETMUXD_IS_AVAILABLE = False
        Netmuxd_is_on = False
    Anisette_Server_URL = f"https://github.com/Dadoum/Provision/releases/download/{Latest_Anisette_Server_Version}/anisette-server-{ARCH}"
    AltStore_URL = AltStore_Response["downloadURL"]

    Version_Fetched = True

    print("Done")
    json_data = {"AltServer": Latest_AltServer_Version, "AltStore": Latest_AltStore_Version, "Netmuxd": Latest_Netmuxd_Version,
                 "Anisette-Server": Latest_Anisette_Server_Version}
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
    if path == NETMUXD_PATH and url.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = [member for member in archive.getmembers()
                       if member.isfile() and os.path.basename(member.name) == "netmuxd"]
            if len(members) != 1:
                raise ValueError("Expected one netmuxd executable in the release archive")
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


def CheckResource():
    resources = [ALTSERVER_PATH, ANISETTE_SERVER_PATH, ALTSTORE_PATH]
    if NETMUXD_IS_AVAILABLE:
        resources.append(NETMUXD_PATH)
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
    # Anisette-Server
    if not IsValidResource(ANISETTE_SERVER_PATH):
        print(f"Downloading anisette-server {Latest_Anisette_Server_Version}")
        DebugPrint(Anisette_Server_URL)
        DownloadResource(Anisette_Server_URL, ANISETTE_SERVER_PATH)
        current_version_json["Anisette-Server"] = Latest_Anisette_Server_Version

    # Write updated json data into version.json
    with open(VERSION_JSON_PATH, "w") as outfile:
        json.dump(current_version_json, outfile)

    if not os.access(ALTSERVER_PATH, os.X_OK):
        print("Setting AltServer exec permission")
        os.chmod(ALTSERVER_PATH, 0o755)
    if os.path.exists(NETMUXD_PATH) and not os.access(NETMUXD_PATH, os.X_OK):
        print("Setting netmuxd exec permission")
        os.chmod(NETMUXD_PATH, 0o755)
    if not os.access(ANISETTE_SERVER_PATH, os.X_OK):
        print("Setting anisette-server permission")
        os.chmod(ANISETTE_SERVER_PATH, 0o755)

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

    global AltServer_Is_Updatable, AltStore_Is_Updatable, Nermuxd_Is_Updatable, Anisette_Server_Is_Updatable
    # Recomputed on every check, so a finished update is not reported again
    AltServer_Is_Updatable = outdated("AltServer", Latest_AltServer_Version)
    AltStore_Is_Updatable = outdated("AltStore", Latest_AltStore_Version)
    Nermuxd_Is_Updatable = NETMUXD_IS_AVAILABLE and outdated("Netmuxd", Latest_Netmuxd_Version)
    Anisette_Server_Is_Updatable = outdated("Anisette-Server", Latest_Anisette_Server_Version)

    return AltServer_Is_Updatable or AltStore_Is_Updatable or Nermuxd_Is_Updatable or Anisette_Server_Is_Updatable


def DownloadUpdates() -> bool:
    """Downloads every outdated resource now and records it in version.json.

    Returns True when a program that is already running was replaced, which takes effect after a restart.
    """
    restart_needed = False
    for updatable, key, url, path, version in [
        (AltServer_Is_Updatable, "AltServer", Altserver_URL, ALTSERVER_PATH, Latest_AltServer_Version),
        (AltStore_Is_Updatable, "AltStore", AltStore_URL, ALTSTORE_PATH, Latest_AltStore_Version),
        (Nermuxd_Is_Updatable, "Netmuxd", Netmuxd_URL, NETMUXD_PATH, Latest_Netmuxd_Version),
        (Anisette_Server_Is_Updatable, "Anisette-Server", Anisette_Server_URL, ANISETTE_SERVER_PATH, Latest_Anisette_Server_Version),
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
            restart_needed = True
        current_version_json[key] = version
        with open(VERSION_JSON_PATH, "w") as outfile:
            json.dump(current_version_json, outfile)
    return restart_needed


SCRIPT_UPDATE_ERRORS = (requests.RequestException, UnicodeDecodeError, SyntaxError, ValueError)


def FetchScript() -> bytes:
    """Downloads the newest main.py from SCRIPT_REPO and checks that it is a complete script."""
    response = requests.get(SCRIPT_URL, timeout=HTTP_TIMEOUT)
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
    sys.stdout.flush()
    os.environ["ALTSERVER_SCRIPT_UPDATED"] = "1"
    os.execv(sys.executable, [sys.executable, SCRIPT_PATH] + sys.argv[1:])


def Update():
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
        return
    answer = getAnswer("Update available, Update now ? (y/n) : ").lower()
    if answer != 'y':
        return
    restart_needed = DownloadUpdates()
    if script_source is not None:
        print(f"Updating {os.path.basename(SCRIPT_PATH)} from {SCRIPT_REPO} ...")
        BackUpScript()
        InstallScript(script_source)
        restart_needed = True

    if restart_needed:
        print("\n\nUpdate done\nRestart the script to use the updated programs\nUse `e` option to exit the script\n\n")
    else:
        print("\nUpdate done\n")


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


class AnisetteServer:
    def __init__(self, host=ANISETTE_HOST, port=ANISETTE_PORT):
        self.host = host
        self.port = port
        self.server = None
        os.environ["ALTSERVER_ANISETTE_SERVER"] = f"http://{host}:{port}"
        DebugPrint(os.environ["ALTSERVER_ANISETTE_SERVER"])
        if PortIsOpen(host, port):
            print(f"Something is already listening on {host}:{port}, using it as the anisette server")
            return
        self.server = StartLogged([ANISETTE_SERVER_PATH, "-n", host, "-p", str(port)], "anisette-server.log")
        self.waitUntilReady()

    def waitUntilReady(self):
        print("Starting anisette-server (the first start downloads Apple's libraries) ...")
        deadline = time.monotonic() + ANISETTE_STARTUP_TIMEOUT
        while time.monotonic() < deadline:
            if self.server.poll() is not None:
                print(f"anisette-server exited with code {self.server.returncode}, see {LogPath('anisette-server.log')}")
                return
            if PortIsOpen(self.host, self.port):
                print("anisette-server is ready")
                return
            time.sleep(1)
        print(f"anisette-server is not answering yet, sign-in will fail until it does. See {LogPath('anisette-server.log')}")

    def kill(self):
        StopProcess(self.server)


class AltServerDaemon:
    def __init__(self):
        self.altserver = None
        self.start()

    def start(self):
        # AltServer-Linux keeps its signing certificate in ./AltServerData, relative to its working directory.
        # Started from another folder it finds no cached certificate, revokes the existing one and makes a new one,
        # which stops every app signed with the old certificate from launching. Always run it from the script folder.
        self.altserver = StartLogged([ALTSERVER_PATH], "altserver-daemon.log", cwd=CURRENT_DIRECTORY)
        print(f"AltServer daemon started, log : {LogPath('altserver-daemon.log')}")

    def kill(self):
        StopProcess(self.altserver)

    def restart(self):
        self.kill()
        self.start()


def PIDsOf(name) -> list:
    try:
        return subprocess.run(["pidof", name], capture_output=True, text=True).stdout.split()
    except FileNotFoundError:
        return []


class Netmuxd:
    def __init__(self):
        if Netmuxd_is_on:
            self.stopUsbmuxd()
            self.start()

    @staticmethod
    def stopUsbmuxd():
        pids = PIDsOf("usbmuxd")
        if pids:
            subprocess.run(["sudo", "kill", "-9", *pids])

    def start(self):
        os.makedirs(LOG_DIRECTORY, exist_ok=True)
        with open(LogPath("netmuxd.log"), "ab") as log:
            subprocess.run(["sudo", "-b", NETMUXD_PATH], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)

    def kill(self):
        if PIDsOf("netmuxd"):
            subprocess.run(["sudo", "killall", "netmuxd"])

    def switchWiFi(self):
        global Netmuxd_is_on
        Netmuxd_is_on = True
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        self.stopUsbmuxd()
        self.kill()
        # Only one program can hold the phone's USB connection, so let the old one finish exiting first
        WaitForProcessToExit("usbmuxd")
        WaitForProcessToExit("netmuxd")
        self.start()

    def switchTether(self):
        global Netmuxd_is_on
        Netmuxd_is_on = False
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        # Stop netmuxd before starting usbmuxd: both serve /var/run/usbmuxd, and netmuxd holds the
        # phone's USB connection until it has exited
        self.kill()
        WaitForProcessToExit("netmuxd")
        os.makedirs(LOG_DIRECTORY, exist_ok=True)
        # Created here so the log belongs to you; usbmuxd (as root) only appends to it
        open(LogPath("usbmuxd.log"), "ab").close()
        subprocess.run(["sudo", "usbmuxd", "--verbose", f"--logfile={LogPath('usbmuxd.log')}"])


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
    if Netmuxd_is_on:
        print("Already in Wi-Fi mode")
        return
    print("Switching from USB tethered mode to Wi-Fi mode ...")
    netmuxd.switchWiFi()
    altserverdaemon.restart()
    if WaitForProcess("netmuxd"):
        print("Now in Wi-Fi mode")
    else:
        print(f"Switched to Wi-Fi mode, but netmuxd is not running. See {LogPath('netmuxd.log')}")


def SwitchToTether(netmuxd, altserverdaemon):
    if not Netmuxd_is_on:
        print("Already in USB tethered mode")
        return
    print("Switching from Wi-Fi mode to USB tethered mode ...")
    netmuxd.switchTether()
    altserverdaemon.restart()
    if WaitForProcess("usbmuxd"):
        print("Now in USB tethered mode")
    else:
        print(f"Switched to USB tethered mode, but usbmuxd is not running. See {LogPath('usbmuxd.log')}")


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


def ListUDIDs(network: bool) -> list:
    flag = "-n" if network else "-l"
    result = subprocess.run(["idevice_id", flag], capture_output=True, text=True)
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip() or f"exit code {result.returncode}"
        print(f"idevice_id {flag} failed : {message}")
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def DeviceValue(udid, network, key) -> str:
    args = ["ideviceinfo", "-u", udid, "-k", key]
    if network:
        args.insert(1, "-n")
    try:
        result = subprocess.run(args, capture_output=True, text=True)
    except FileNotFoundError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


class iDevice:
    def __init__(self, name, UDID, network=False):
        self.name = name
        self.UDID = UDID
        self.network = network


class DeviceManager:
    def __init__(self):
        self.devices = []

    @staticmethod
    def findUDIDs() -> list:
        found = [(udid, False) for udid in ListUDIDs(network=False)]
        if Netmuxd_is_on:
            usb = {udid for udid, _ in found}
            found += [(udid, True) for udid in ListUDIDs(network=True) if udid not in usb]
        return found

    def getDevices(self) -> list[iDevice]:
        DebugPrint(f"NETMUXD : {Netmuxd_is_on}")
        self.devices = []
        try:
            found = self.findUDIDs()
            # A phone shows up a moment after it is plugged in or after switching modes
            deadline = time.monotonic() + DEVICE_WAIT
            while not found and time.monotonic() < deadline:
                time.sleep(1)
                found = self.findUDIDs()
        except FileNotFoundError:
            print("idevice_id not found, install libimobiledevice-utils (see README)")
            return self.devices
        DebugPrint(found)
        if not found:
            mode = "Wi-Fi" if Netmuxd_is_on else "USB tethered"
            muxer = "netmuxd" if Netmuxd_is_on else "usbmuxd"
            print(f"No devices found ({mode} mode)\n"
                  "Unlock the phone and check that it shows up in `lsusb`. If you just switched modes, unplug it and\n"
                  f"plug it back in. Details are in {LogPath(muxer + '.log')}")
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
        answer = getAnswer(
            "Do you want to install AltStore ? (y/n) [n for select your own iPA] : ").lower()
        if answer == 'n':
            # Terminals add quotes when a file is dragged in, and ~ is not expanded without a shell
            filePath = os.path.expanduser(getAnswer("Enter the path of the file : ").strip().strip("'\""))
            if filePath == "":
                self.filePath = None
                print("No file path entered")
            elif not os.path.isfile(filePath):
                self.filePath = None
                print(f"File not found : {filePath}")
            else:
                self.filePath = os.path.abspath(filePath)
        else:
            self.filePath = ALTSTORE_PATH

    def confirmCompatibility(self) -> bool:
        device = self.selectedDevice
        version_text = DeviceValue(device.UDID, device.network, "ProductVersion")
        version = ParseVersion(version_text)
        if not version:
            print("Could not read the device's iOS version, skipping compatibility checks")
            return True
        print(f"{device.name} is running iOS {version_text}")
        if self.filePath == ALTSTORE_PATH and Latest_AltStore_MinOS and version < ParseVersion(Latest_AltStore_MinOS):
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
                        "-p", self.password, self.filePath], cwd=CURRENT_DIRECTORY)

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
        CheckUpdate()
    except (requests.RequestException, RuntimeError, KeyError, ValueError) as error:
        print(f"Skipping update check : {error}")
    if NETMUXD_IS_AVAILABLE:
        getSUDO()
    anisetteserver = AnisetteServer()
    netmuxd = Netmuxd()
    altserverdaemon = AltServerDaemon()

    stopped = False

    def stopAll():
        nonlocal stopped
        if stopped:
            return
        stopped = True
        altserverdaemon.kill()
        anisetteserver.kill()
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

        if option == 'i':
            devices = device_manager.getDevices()
            if len(devices) == 0:
                continue
            installaion_manager.selectDevice(devices=devices)
            if installaion_manager.selectedDevice == None:
                continue
            installaion_manager.getAccount()
            installaion_manager.getPassword()
            installaion_manager.selectFile()
            if installaion_manager.filePath == None:
                continue
            if not installaion_manager.confirmCompatibility():
                continue
            DebugPrint(installaion_manager.getInfo())
            installaion_manager.run()

        elif option == 'w':
            SwitchToWiFi(netmuxd, altserverdaemon)

        elif option == 't':
            SwitchToTether(netmuxd, altserverdaemon)

        elif option == 'e':
            stopAll()
            break

        elif option == 'h':
            print(HELP_MSG)

        elif option == 'p':
            devices = device_manager.getDevices()
            for d in devices:
                print(f"{d.name} , {d.UDID}")

        elif option == 'u':
            Update()

        else:
            print("Invalid option")


HELP_MSG = """
#####################################
#  Welcome to the AltServer script  #
#####################################

ScriptUsage: [OPTION]

OPTIONS
    i, --Install AltStore or ipa files
        Install AltStore or ipa files to your device
    w, --Switch to wifi daemon mode (Default using it after launch)
        Switch and restart to wifi daemon mode to refresh apps or AltStore
    t, --Switch to usb tethered daemon mode
        Switch and restart to usb tethered daemon mode to refresh apps or AltStore
    e, --Exit
        Exit script
    h, --Help
        Show this message
    p, --Pair
        Show paired devices
    u, --Update
        Update AltServer, AltStore, netmuxd, anisette-server and this script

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
