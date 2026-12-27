# AltServer-Linux-PyScript

## About the script 

It's a script to make the operation of AltServer-Linux easier so you could sideload with Linux easyily

# Features

- [x] WiFi Refreshing
- [x] WiFi Installation
- [x] Tethered Refreshing
- [x] Tethered Installation
- [x] Remote Refreshing
- [x] Remote Installation
- [x] Install your own iPA file by entering the absolute path
- [x] Script Updating
- [x] Independently Resource Updating

# Getting start

`apt setup dependencies`
```
sudo apt-get install usbmuxd libimobiledevice6 libimobiledevice-utils
```
```
sudo apt-get install wget curl libavahi-compat-libdnssd-dev
```

`Fedora setup dependencies`
```
sudo dnf install python3-requests usbmuxd libimobiledevice-utils avahi-compat-libdns_sd-devel
```

`libimobiledevice-utils` provides `idevice_id`, `ideviceinfo`, and `idevicepair`.
The Avahi development package provides the unversioned `libdns_sd.so` loaded by
AltServer. Connect and unlock your device, accept the Trust prompt, and run
`idevicepair pair` if pairing is needed.

These packages address local dependencies; Apple account authentication has
separate requirements (see Anisette data below).

# Usage

`curl https://raw.githubusercontent.com/IStoleThis/Testing/rewrite/main.py > main.py`

`python3 main.py`

You only need the `curl` command once. Each time it starts, `main.py` checks this repository for a newer version of itself, installs it and restarts (the previous version is kept as `main.py.old`). It skips this when run from a git clone, where `git pull` updates it, or when `ALTSERVER_SCRIPT_NO_UPDATE=1` is set, for example while you edit `main.py`. Newer versions of AltServer, AltStore and netmuxd are also downloaded at start, before anything runs. The `u` option installs every update without asking and restarts the script when it needs to.

`i` downloads the latest successfully published patched AltStore IPA and installs it. With one phone connected it installs to that phone right away; with several it asks which one. `f` asks for the path of an `.ipa` file and installs that instead.

**Remote AltServer (AltStore 2.3)**

AltStore's Remote AltServer setup (in AltStore's settings) installs apps without a computer once it is set up. Its "Pair with AltServer" step needs this computer once, over USB: plug the phone in, unlock it, press `t` for USB tethered mode, then tap "Pair with AltServer" in AltStore and "Trust" on the phone. AltServer makes the pairing file with the pairing helper from `pairing/` (downloaded to `resource/altserver-pairing`); `logs/altserver-daemon.log` shows how it went. Press `w` afterwards to go back to Wi-Fi mode.

To install apps, Remote AltServer needs a VPN on the phone that sends AltStore's connections for `10.7.0.1` back to the phone itself. That was LocalDevVPN, which Apple removed from the App Store in December 2026 (a copy you already have keeps working). Instead, you can use the WireGuard app from the App Store, with this computer answering the tunnel: press `v`, accept the suggested address, scan the QR code in WireGuard (+, Create from QR code), turn LocalDevVPN off and the WireGuard tunnel on. The script then answers the tunnel whenever it runs, with `altserver-loopback` from `loopback/` (see [loopback/README.md](loopback/README.md)); `logs/loopback.log` shows whether the phone connects and whether its pairing service answers AltStore. Only traffic for `10.7.0.1` goes through the tunnel. The phone has to be on Wi-Fi (iOS doesn't answer over cellular data) and reach this computer: away from home, forward UDP port 51820 on your router to this computer and enter your public address or DNS name at `v` instead. The keys are in `wireguard-loopback.conf` next to `main.py`; deleting it makes new ones, and the phone then needs the new QR code. If AltStore can't reach the phone with either VPN, switch off "Prefer Remote AltServer" in AltStore's settings to refresh through this computer in Wi-Fi mode instead.

**Known issues**

- NyaMisty's AltServer-Linux v0.0.5 is built on AltServer-Windows 1.5.0 (2022). On iOS 26.4 and later, apps it signs (including AltStore) crash on launch, and on iOS 18 and later it can leave other sideloaded apps unverified. On x86_64 and aarch64 this fork downloads AltServer-Linux rebuilt with the fixes from AltServer-Windows 1.7.4 instead, and replaces an existing v0.0.5 binary on the next start (see [altserver/README.md](altserver/README.md)). Other architectures still get v0.0.5, and the script warns before installing on iOS 26.4 or later there.
- netmuxd's own x86_64 release (v0.4.4) crashes with "Illegal instruction" on processors without AVX, such as Atom, Celeron and Pentium Silver chips and Core processors older than Haswell, and needs glibc 2.38 or newer. On Linux it also lists phones on the network with an address AltServer can't read, so AltStore fails to refresh over Wi-Fi with "AltServer.ServerError 2001" even though the phone shows up. This fork builds the same version, patched, as static binaries that run on any x86-64 or ARMv8 processor and downloads those instead (see [netmuxd/README.md](netmuxd/README.md)).
- AltServer keeps its signing certificate in `AltServerData` next to `main.py`. Keep that folder: without it AltServer revokes the existing certificate, and apps signed with it stop launching.
- Output of AltServer, netmuxd and the WireGuard loopback goes to the `logs` folder.
- **Anisette data.** This fork supports [Dadoum's anisette-v3-server](https://github.com/Dadoum/anisette-v3-server) directly. To run your own server on the same Linux machine, install Docker Compose and start it from this repository with `docker compose -f compose.anisette.yml up -d`. It listens only on `127.0.0.1:6969`, keeps its provisioning library in a persistent Docker volume, and is tried before the compatible public servers. The server receives a random identity and provisioning data, never your Apple ID, password or verification codes. The script stores each server's identity in `resource/anisette-v3.json`; keep that file, and keep the Docker volume, so provisioning survives restarts. An identity is tied to the server's client info: if that changes, the script provisions a new one. When a server reports a Mac that Apple refuses (a system written `macOS`, which gets HTTP 503 since November 2026, as mac-ani.jkcoxson.com does since December 2026, or Mac OS X older than 11), the script presents a current Mac written `Mac OS X` instead (see [altserver/README.md](altserver/README.md)). To use only a different server, set `ALTSERVER_ANISETTE_V3_SERVER`; to override the client profile, set both `ALTSERVER_ANISETTE_CLIENT_INFO` and `ALTSERVER_ANISETTE_USER_AGENT` together.
- If you fork this repository, set `SCRIPT_REPO` at the top of `main.py` to your fork, or `main.py` updates itself from this repository instead.

To see why an app closes on launch, run `idevicesyslog | grep -iE "altstore|amfi|codesign|signature"` while you open it, or copy the crash reports with `idevicecrashreport -k -e ./crashes` and open the `AltStore-*` one (add `-n` to either over Wi-Fi). A `CODESIGNING` termination or an AMFI message about the signature means the signature was rejected.

**If WiFi refreshing is not working**

A phone only announces itself on the network, which Wi-Fi mode needs, once Wi-Fi sync is on (Finder and iTunes call it "Show this iPhone when on Wi-Fi"). Plug the phone in, unlock it and press `w`: the script turns Wi-Fi sync on over USB, switches to Wi-Fi mode and waits up to 15 seconds for the phone to show up over Wi-Fi. Installing with `i` or `f` over USB turns it on as well. Once it says "Found … over Wi-Fi", you can unplug the phone; `p` shows how each phone is connected. If the phone never shows up, check that the network lets devices see each other (guest networks and some mesh routers don't) and that no firewall blocks mDNS (UDP port 5353).

In Wi-Fi mode netmuxd runs next to usbmuxd, on a socket of its own (`/var/run/netmuxd`), and AltServer reaches phones through it. Neither stops the other, so plugging a phone in, which makes the system start usbmuxd, doesn't break Wi-Fi mode. To use libimobiledevice tools over Wi-Fi yourself, point them at netmuxd: `USBMUXD_SOCKET_ADDRESS=UNIX:/var/run/netmuxd idevice_id -n`. When netmuxd doesn't answer, the script says whether it runs, in which state, and what it last wrote to `logs/netmuxd.log`, which also lists the phones netmuxd sees announcing themselves on the network.

AltStore finds AltServer through Avahi. Check the two services, if they aren't up and running, then these commands down below will start them

`avahi-daemon.service` and `avahi-daemon.socket`

**Check the status**

`systemctl status avahi-daemon.service`

`systemctl status avahi-daemon.socket`

**Start**

`systemctl start avahi-daemon.service`

`systemctl start avahi-daemon.socket`

**To run automatically on boot use the *enable* command**

`systemctl enable avahi-daemon.service`

`systemctl enable avahi-daemon.socket`

# Want to use it as an app?

![Screenshot](https://github.com/powenn/AltServer-Linux-PyScript/blob/rewrite/Images/01.png)

`curl https://raw.githubusercontent.com/powenn/AltServer-Linux-PyScript/rewrite/AltServer.desktop > AltServer.desktop`

You might want to give it an app icon  
I am using `https://altstore.io/images/AltStore_AppIcon-p-500.png` as app icon  
download the image and edit the desktop file

set  
`Icon=THE_ABSOLUTE_PATH_OF_THE_IMAGE`  
set  
`Path=THE_DIR_WHICH_CONTAINS_THE_PYTHON_SCRIPT`  
then  
`sudo cp 'THE_DESKTOP_ENTRY_FILE' '/usr/share/applications/AltServer.desktop'`

[Demo video](https://github.com/powenn/AltServer-Linux-PyScript/discussions/7)

# Credits

[NyaMisty](https://github.com/NyaMisty) for [AltServer-Linux](https://github.com/NyaMisty/AltServer-Linux)

[powenn](https://github.com/powenn) for [AltServer-Linux-PyScript](https://github.com/powenn/AltServer-Linux-PyScript)

[jkcoxson](https://github.com/jkcoxson) for [netmuxd](https://github.com/jkcoxson/netmuxd)

[Dadoum](https://github.com/Dadoum) for [Provision](https://github.com/Dadoum/Provision) and the anisette v3 protocol

[jkcoxson](https://github.com/jkcoxson), SideStore and StikStore for the Mac anisette servers

[Macley](https://github.com/Macleykun) for testing and figure out avahi-daemon issue
