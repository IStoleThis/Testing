# Pairing helper

AltStore 2.3's Remote AltServer setup ("Pair with AltServer") asks AltServer, over a wired connection, for a remote pairing file: the iOS 17+ pairing that CoreDevice uses, which AltStore keeps and later uses to install apps on the phone itself through LocalDevVPN. AltServer on macOS makes it with jkcoxson's [idevice](https://github.com/jkcoxson/idevice) (`tunnel_pair_usb`). AltServer-Linux predates the request and answered "AltServer does not support this request."

`altserver-pairing <UDID> <host name>` does what `tunnel_pair_usb` does, over usbmuxd: it opens the CoreDevice tunnel (CoreDeviceProxy through lockdown, with this computer's pairing record), reads the phone's service list, connects to `com.apple.internal.dt.coredevice.untrusted.tunnelservice` and pairs, which shows a Trust prompt on the phone. It prints the pairing file (an XML plist with `public_key`, `private_key` and `identifier`) and exits with 0, or prints why it failed to standard error and exits with 1.

The patched AltServer (`altserver/patches/upstream/0006-Answer-PairingFileRequest-with-a-pairing-helper.patch`) runs the helper named by `ALTSERVER_PAIRING_HELPER` for a `PairingFileRequest` and answers with a `PairingFileResponse`, or with the helper's message as the error. `main.py` downloads the helper and sets that variable for the AltServer daemon. It always uses usbmuxd at `/var/run/usbmuxd`, since AltServer points `USBMUXD_SOCKET_ADDRESS` at netmuxd in Wi-Fi mode.

`.github/workflows/build-pairing.yml` builds it in Alpine as static binaries for any x86-64 or ARMv8 processor, like netmuxd, checks that they start in QEMU on old processors and report a missing usbmuxd, and publishes them as the release named in `versions.env`.
