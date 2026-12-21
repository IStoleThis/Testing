# WireGuard loopback

After its setup, AltStore 2.3's Remote AltServer installs apps without a computer: AltStore signs them on the phone and connects to the phone's own pairing service at `10.7.0.1:49152` (`OnDeviceClient` in AltStore). An app can only reach that service through a VPN that sends its packets straight back to the phone, with the source and destination swapped. LocalDevVPN did that on the phone, but Apple removed it from the App Store in December 2026.

The WireGuard app from the App Store can't do it by itself: the other end of its tunnel has to send the packets back. SideStore and StikDebug now do that inside their own apps (SideStore's `em_proxy`); AltStore doesn't. `altserver-loopback` does it on this computer instead:

- `altserver-loopback show <state file> <address[:port]>` makes the keys (in the state file, readable only by its owner) the first time, saves the address the phone reaches this computer at, and prints the phone's tunnel as a QR code for the WireGuard app and as text. The tunnel gives the phone `10.7.1.1/32`, like LocalDevVPN, and routes only `10.7.0.1/32` through it, so the phone's other traffic and DNS are unchanged.
- `altserver-loopback serve <state file>` answers the tunnel on UDP port 51820 with [boringtun](https://github.com/cloudflare/boringtun) and sends every IPv4 packet for `10.7.0.1` back to the phone, swapped, as LocalDevVPN does (the checksums stay valid). It logs when the phone connects, whether the phone's pairing service answered AltStore on port 49152 (answered, refused, or no answer), how much traffic went back, and handshakes with keys it doesn't know (a tunnel from an older setup).
- `altserver-loopback endpoint <state file>` prints the saved address; `altserver-loopback self-test` runs a WireGuard handshake and a packet through the loopback on this computer.

`main.py` downloads it, sets it up with the `v` option (keys in `wireguard-loopback.conf` next to `main.py`) and runs `serve` in the background whenever the script runs, logging to `logs/loopback.log`.

The phone has to reach this computer: on the same Wi-Fi, or from elsewhere when the router forwards UDP port 51820 to it and the tunnel uses the public address or a DNS name. iOS only answers on its pairing service while the phone is on Wi-Fi.

`.github/workflows/build-loopback.yml` builds it in Alpine as static binaries for any x86-64 or ARMv8 processor, runs the tests and the self-test, also in QEMU on old processors, and publishes them as the release named in `versions.env`.
