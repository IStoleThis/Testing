# AltServer for Linux

A Python-based Linux companion for [AltServer](https://altstore.io/) that helps install and refresh apps on iPhone and iPad over USB, Wi-Fi, or Remotely.

This repository is a community-maintained fork of [powenn/AltServer-Linux-PyScript](https://github.com/powenn/AltServer-Linux-PyScript). It includes compatibility updates, automated resource builds, and a patched AltStore build. See [Credits](#credits) and [LICENSE](LICENSE).

> **Status:** USB and Wi-Fi workflows are the recommended starting point. Remote AltServer is an advanced, optional feature and may depend on VPN and network configuration. You do not need Remote AltServer for ordinary Wi-Fi refreshes.

## What it does

- Install and refresh apps over USB, Wi-Fi, or Remotely.
- Download and install the latest successfully built patched AltStore with one menu option.
- Install another IPA that you provide.
- Update the script and its helper components.

## Before you begin

You need:

- A Linux computer on a supported distribution.
- Python 3 and internet access.
- An iPhone or iPad, a USB cable, and a working Apple account.
- Your device unlocked and available to trust the computer.
- The computer and device on the same local network for Wi-Fi mode.

**Important:** This project is an unofficial community fork and is not affiliated with Apple or AltStore. You still use your own Apple account. Never share your Apple password, verification codes, device pairing records, or generated VPN keys in an issue or support request.

## 1. Install system dependencies

Choose the instructions for your distribution.

### Ubuntu / Debian

Open a terminal and run:

```bash
sudo apt update
sudo apt install -y python3 python3-requests curl git usbmuxd \
  libimobiledevice6 libimobiledevice-utils avahi-daemon \
  libavahi-compat-libdnssd-dev
```

### Fedora

```bash
sudo dnf install -y python3 python3-requests curl git usbmuxd \
  libimobiledevice-utils avahi avahi-compat-libdns_sd-devel
```

Other distributions may use different package names. You need Python 3, the Python `requests` package, usbmuxd, libimobiledevice utilities, and Avahi/DNS-SD compatibility libraries.

## 2. Download the project

Clone the repository and enter its folder:

```bash
git clone https://github.com/IStoleThis/Testing.git
cd Testing
```

The default branch is `rewrite`. If you download a ZIP instead, extract it and open a terminal in the extracted folder.

## 3. Connect and trust your device

1. Connect your iPhone or iPad to the computer with USB.
2. Unlock the device.
3. If prompted, tap **Trust** and enter your device passcode.
4. If device pairing is needed, run:

```bash
idevicepair pair
```

Keep the device connected for the first setup.

## 4. Start the script

From the project folder, run:

```bash
python3 main.py
```

Follow the on-screen menu. The script checks for its supported helper components and downloads the required release builds. Keep the terminal open while using AltServer.

If your Linux distribution requires elevated permissions for USB device access, configure the appropriate udev rules for your distribution rather than routinely running the entire script as root.

## Everyday use

| Menu option | What it does |
|---|---|
| `w` | Switch to Wi-Fi mode / enable Wi-Fi syncing for a connected device. |
| `t` | Switch to USB tethered mode. |
| `i` | Download the latest successfully published patched AltStore IPA and install it. |
| `f` | Install an IPA from a file path you choose. |
| `u` | Install available component updates. |
| `p` | Show connected devices and their connection mode. |
| `a` | Set up new anisette data, after Apple refuses it on the phone with `-29004` ("possible environment mismatch"). Installing from the script does this by itself. |

Menu options may vary by platform and the components available on your system. Use the descriptions printed by the running script as the source of truth.

### Wi-Fi refresh

1. Connect the device by USB the first time.
2. Unlock it and accept the Trust prompt.
3. Start the script and choose `w`.
4. Wait until the script reports that the device has been found over Wi-Fi.
5. You can then disconnect the USB cable, provided the device and computer remain on the same network.

Wi-Fi discovery requires the network to allow local devices to communicate. Guest Wi-Fi, client isolation, some mesh configurations, and firewall rules can block discovery. Avahi/mDNS uses UDP port 5353.

## Remote AltServer

Remote AltServer is separate from ordinary Wi-Fi refresh. It requires additional pairing and a compatible VPN/network path. It is not needed for the basic setup in this guide.

The feature is advanced and may not work with every third-party remote server or VPN provider. If Remote AltServer fails but ordinary Wi-Fi refresh works, turn **Prefer Remote AltServer** off in AltStore and use the normal Wi-Fi workflow while investigating the remote setup. See [loopback/README.md](loopback/README.md) for the optional WireGuard loopback component.

Do not expose a pairing file, WireGuard private key, or VPN configuration in public support requests.

## Apple sign-in and Anisette

Apple account sign-in requires Anisette data. This project supports the Anisette v3 protocol and can use a local Anisette service or compatible remote providers.

- A remote Anisette provider receives Anisette identity/provisioning information. It does **not** need your Apple ID password or verification code.
- Your Apple account credentials are used for Apple's sign-in flow. Only enter them into the application when you initiated the sign-in yourself.
- For stronger control over where Anisette data is processed, advanced users can run their own Anisette service. See [the optional self-hosted setup](#optional-self-hosted-anisette).
- Do not post Anisette state files, logs containing authentication details, or provisioning data publicly.

### Apple sign-in investigation and fix

An earlier authentication failure was traced to the Apple client identity used by AltStore Classic's embedded AltSign GrandSlam sign-in flow. The patched build supplies the Xcode client identity consistently in the relevant request headers. This addressed the reported `-20970` sign-in failure.

The fix was merged in [PR #23](https://github.com/IStoleThis/Testing/pull/23) and validated with a successful Apple sign-in and app sideload on a real device. The current `i` workflow installs the latest successfully published patched AltStore build.

For technical background, scope, and troubleshooting guidance, see [docs/apple-sign-in.md](docs/apple-sign-in.md).

**Do not assume every authentication error has the same cause.** HTTP 503, `-29004`, and Anisette connection errors can arise at different stages. A successful normal Wi-Fi refresh does not prove that Remote AltServer is configured correctly.

## Optional: self-hosted Anisette

Advanced users can run the supported Anisette v3 service locally with Docker Compose:

```bash
docker compose -f compose.anisette.yml up -d
```

The supplied Compose configuration binds the service to the local machine rather than exposing its port to the network. Keep the persistent Docker volume so its provisioning data survives restarts. Stop it with:

```bash
docker compose -f compose.anisette.yml down
```

This step is optional. Most users should first get USB or Wi-Fi installation working with the default configuration.

## Troubleshooting

### The device is not detected

- Unlock the device and accept the Trust prompt.
- Try another USB cable or port.
- Check that usbmuxd is installed and running.
- Run `idevice_id -l` to see whether libimobiledevice detects the device.
- If pairing is needed, run `idevicepair pair`.

### Wi-Fi discovery does not work

- First connect by USB and choose `w` in the script.
- Confirm the device and computer are on the same non-guest network.
- Check that Avahi is running and that UDP 5353/mDNS is not blocked.
- Avoid networks with wireless client isolation.

### Apple sign-in fails

- Check Apple's service status and try again later if the response is temporary.
- Make sure the script and helper components are up to date.
- Distinguish an Anisette provider connection error from an Apple authentication response such as HTTP 503 or an environment mismatch such as `-29004`.
- Do not repeatedly switch providers as a first troubleshooting step; providers may supply different client identities.
- See [the Apple sign-in investigation](docs/apple-sign-in.md).

### An app installs but closes immediately

A signing or provisioning problem may be responsible. Check the terminal output first. Do not post full device logs publicly; remove Apple account details, device identifiers, pairing data, and other private information before sharing diagnostic excerpts.

## Privacy and security

- Never commit passwords, Apple verification codes, API tokens, private keys, pairing records, or personal log files.
- Local state, downloaded resources, logs, signing data, and WireGuard configuration are excluded by `.gitignore`. Keep these files private and back them up securely when needed.
- Review the [Security Policy](SECURITY.md) before reporting a vulnerability.
- Public issue reports should include only the minimum redacted diagnostic information needed to reproduce a problem.

## Credits

This project builds on the work of:

- [powenn](https://github.com/powenn) — original AltServer Linux Python script.
- [NyaMisty](https://github.com/NyaMisty) — AltServer-Linux.
- [jkcoxson](https://github.com/jkcoxson) — netmuxd and related tooling.
- [Dadoum](https://github.com/Dadoum) — Provision and Anisette v3 protocol.
- [AltStore team](https://altstore.io/) — AltStore and AltSign.
- [Cloudflare](https://github.com/cloudflare/boringtun) — boringtun.

See [LICENSE](LICENSE) for the applicable license and redistribution terms.
