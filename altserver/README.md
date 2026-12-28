# Patched AltServer-Linux

`main.py` downloads AltServer from this repository's `altserver-ldid-1.7.4-r7` release on x86_64 and aarch64 instead
of NyaMisty's AltServer-Linux v0.0.5. That release is built from the files in this folder by
`.github/workflows/build-altserver.yml`.

## Why

AltServer-Linux v0.0.5 is built on AltServer-Windows 1.5.0 (2022) and signs apps with that version's `ldid`.
iOS 26.4 rejects those signatures, so AltStore and anything else installed with it closes as soon as it opens.
AltStore fixed this in AltServer for Windows 1.7.4 (March 2026) by replacing `ldid`
([rileytestut/AltServer-Windows@62a7a2b](https://github.com/rileytestut/AltServer-Windows/commit/62a7a2be90c08e5e4773e6bbba5484e3704e19fd)),
but AltServer-Linux was never rebuilt.

Apple's sign-in servers (`gsa.apple.com`) also started answering AltServer 1.5.0's requests with HTTP 503
("Received auth response status code: 503", then "Server returned invalid response"). AltStore changed how
AltSign talks to them in late 2026: a new connection for every request, a different `User-Agent` and Xcode version,
and a smaller client dictionary
([rileytestut/AltSign](https://github.com/rileytestut/AltSign) `023265c`, `a6db2d7`, `06c4bdd`; AltServer for
Windows 1.7.5).

Apple also stopped accepting anisette data made with Apple Music for Android's libraries (Provision's
anisette-server, which `main.py` used to run) in October 2026: sign-in requests with it get HTTP 503. `main.py` now
gets anisette data from an anisette v3 server that runs on a Mac and passes it to AltServer, with the matching
User-Agent, through a small local server (see "ANISETTE" in `main.py`).

Apple also refuses some of the Macs that public anisette servers report (measured in December 2026 by
[Sidelight](https://github.com/second-light/Sidelight/blob/main/docs/sign-in.md)): a system written `macOS`, of any
version, gets HTTP 503 at the first password step since 20 November 2026, and Mac OS X older than 11 (the
`Mac OS X;10.12.6;16G29` most servers report) gets HTTP 403 at the two-factor code steps. Around 18 December 2026
mac-ani.jkcoxson.com started reporting `<Mac15,7> <macOS;27.0;26A5378j>`, so every sign-in through it got the 503
(`Received auth response status code: 503`). For such a Mac, `main.py` sends a current Mac written `Mac OS X` and its
matching User-Agent instead (`ANISETTE_MODERN_CLIENT_INFO` and `ANISETTE_MODERN_USER_AGENT`: `<MacBookPro17,1> <Mac OS X;27.2.1;26B131>`
with `akd/1.0 CFNetwork/3896.200.61 Darwin/27.2.0`, the pair Sidelight, iloader and PlumeImpactor use), when
provisioning and signing in, and leaves other server profiles unchanged. The pair used before,
`<MacBookAir10,1> <Mac OS X;27.3;26C5035r>` (a 27.3 beta build), still got HTTP 503 through mac-ani.jkcoxson.com. To provide a different pair, set both
`ALTSERVER_ANISETTE_CLIENT_INFO` and `ALTSERVER_ANISETTE_USER_AGENT`; set them together so the two headers remain
consistent.

With that Mac, Apple accepted the first password step (SRP init, `Received auth response status code: 200`) and
answered the second (SRP complete) with HTTP 503. PlumeImpactor and Sidelight, which sign in through the same server
as the same Mac, send their sign-in requests without AltSign's `X-Xcode-Version` and `X-Apple-App-Info` headers and with
every anisette value in the client dictionary (`cpd`), so AltServer now does the same (patch 0007). Apple also sometimes
answers 503 partway through sign-in to a request it accepts moments later, so after a 503 at either password step
AltServer signs in again from the start with fresh anisette data, three attempts in all, 7 and then 14 seconds apart
(`Signing in again in 7 seconds (attempt 2 of 3).`).

## What changes

On top of AltServer-Linux `78764512` (`versions.env` pins every source):

- `ldid/ldid.cpp` and `ldid/ldid.hpp` are replaced with the files from AltServer-Windows 1.7.4, byte for byte
  (checked against the SHA-256 sums in `versions.env`).
- `patches/upstream/0001-…`: `Signer.cpp` uses the new ldid API, as in 1.7.4, with a `/` path separator for Linux.
- `patches/upstream/0002-…`: AltServer 1.7.2's fix for apps becoming unverified on iOS 18 (it stops removing
  provisioning profiles on iOS 18 and later), unchanged from upstream.
- `patches/upstream/0003-…`: Apple ID sign-in requests sent the way AltSign sends them now (see above), plus a log
  line that explains an HTTP 5xx from Apple.
- `patches/upstream/0004-…`: the rest of AltSign's sign-in changes from October to December 2026. Requests carry the
  User-Agent of the client that made the anisette data (AltSign's `authenticationUserAgent`), the token request,
  code validation and second sign-in use fresh anisette data, and when Apple sends the two-factor code by itself
  (`hsc` 409 without `au`) AltServer asks for it without requesting another one. Also drops the
  `Connection: close` header, because cpprestsdk always adds `Connection: Keep-Alive`.
- `patches/upstream/0005-…`: when Apple answers sign-in with `hsc` 434 (anisette data out of sync), AltServer asks the
  anisette server to resynchronize and signs in again once, like AltSign; GrandSlam errors are logged with their `hsc`.
- `patches/upstream/0006-…`: AltStore 2.3's Remote AltServer setup sends a `PairingFileRequest` over a wired connection,
  which AltServer 1.5.0 answered with "AltServer does not support this request." AltServer now runs the helper named by
  `ALTSERVER_PAIRING_HELPER` (`pairing/` in this repository) with the device's UDID and "AltServer on <host name>",
  and answers with a `PairingFileResponse` holding the remote pairing file it prints, or with the helper's message.
- `patches/upstream/0007-…`: sign-in requests as PlumeImpactor and Sidelight send them in December 2026 (headers
  `Content-Type`, `Accept: */*`, `User-Agent` and `X-MMe-Client-Info` only, and every anisette value in `cpd`), and the
  whole sign-in again after HTTP 503 at either password step (see above). The log says what Apple answered, for
  example `GrandSlam answered complete with HTTP 503 (a web page of 190 bytes).`
- `patches/upstream/0008-…`: identifies the Xcode client in GrandSlam `cpd` and the init/complete request headers.
  This fixes Apple's December 25, 2026 rejection of unnamed app sign-ins with `-20970`.
- `patches/upstream/0009-…`: names Xcode in the two-factor requests too (`X-Apple-Client-App-Name` and
  `X-Apple-I-Client-Bundle-Id`; they carry no `cpd`), as Sidelight 1.4.3 and isideload do. Refused anisette data now
  says that AltServer asked for a new identity, instead of AltServer-Windows' advice to close iTunes and iCloud.
- `patches/altserver-linux/0002-…`: AltServer-Linux reads that User-Agent from an optional `User-Agent` field of the
  anisette server's JSON and fetches fresh anisette data between sign-in steps.
- `patches/altserver-linux/0003-…`: AltServer-Linux passes Apple's resync value to the anisette server as `?sim=`.
- `patches/altserver-linux/0004-…`: when Apple refuses the anisette data's machine identity (GrandSlam `-29004`, see
  below), AltServer asks the anisette server for a new identity (`GET /?reset=1`) and signs in again 12 seconds later.
  AltServer-Windows deletes its provisioning files from iTunes' `adi` folder there; on Linux that threw
  `filesystem error: directory iterator cannot open directory ... [C:\ProgramData\Apple Computer\iTunes\adi]`,
  which hid Apple's error and stopped the second try.
- `patches/altserver-linux/0001-…`: the old ldid needed Windows paths rewritten while building; the new one handles
  both separators, so the rewrite step only renames `main()`.

The signatures it makes have the structure AltServer 1.7.4 makes: hash agility attributes covering both code
directories and canonically ordered DER entitlements, where v0.0.5 covered only the SHA-256 code directory.

## Refused anisette identities (-29004)

Since 22 December 2026 Apple has answered the first password step with `-29004`, "This action could not be completed
due to possible environment mismatch" (`GrandSlam error -29004 (hsc 433)` in AltServer's log), for more and more newly
set-up anisette identities: about half at first, about 19 of 20 by the 25th. The answer belongs to the identity (the
machine record Apple issues when it is set up), not to the account, the password or the headers, so a refused identity
fails at every sign-in, and Apple answers before it checks the account, so retries don't lock it. On 26 December Apple
accepted 43 of 43 identities whose set-up sent the serial number `C02000000000` and 0 of 26 without it
([Sidelight 1.4.3](https://github.com/second-light/Sidelight/blob/main/docs/apple-changes.md); iloader and isideload
send it too). It is nobody's Mac: the fourth character of a real 12-character serial is a letter.

So `main.py` sends that serial in a new identity's set-up requests (`ANISETTE_SET_UP_SERIAL`; sign-ins still send `0`),
and when Apple refuses an identity anyway, AltServer asks for a new one (patch `altserver-linux/0004`) and signs in
again with it. After two refused identities, new ones are set up without the serial, in case Apple stops taking it. The
`a` option in the script does the same by hand, for when the phone shows the error: AltStore signs in on the phone
with the anisette data AltServer gives it, so the phone uses the computer's identity too.

## Building it yourself

```sh
bash altserver/prepare.sh /tmp/AltServer-Linux
docker run --rm -v /tmp/AltServer-Linux:/workdir -w /workdir ghcr.io/nyamisty/altserver_builder_alpine_amd64 \
    bash -c 'mkdir -p build && cd build && make -f ../Makefile -j"$(nproc)"'
cp /tmp/AltServer-Linux/build/AltServer-x86_64 resource/AltServer
```

If you rebuild with different patches, bump `RELEASE_TAG` in `versions.env` and `ALTSERVER_RELEASE` in `main.py`
together, so existing installs download the new binary.

## Apple sign-in investigation — 27 December 2026

The December 25 Apple rejection (`Apple.APIError -20970`) is still under investigation.
Patch 0008 adds the Xcode client identity, but that change has not yet been confirmed
to complete a real sign-in. A later AltStore attempt also displayed a response-parsing
error indicating that the received response content type was not text or JSON. That
message has not yet been tied to a particular HTTP response; it does not by itself
prove whether the unexpected response came from Apple, AltServer, or another layer.

PR [#21 — Add safe Apple sign-in diagnostics](https://github.com/IStoleThis/Testing/pull/21)
adds four flushed, secret-safe stderr trace points around the Apple GrandSlam
authentication path:

- `AppleAPI::Authenticate entered`
- `AuthenticateAttempt entered`
- `GrandSlam request dispatch starting`
- `GrandSlam HTTP response received`

The PR's x86_64 and aarch64 build jobs passed in Actions run
[52065330910](https://github.com/IStoleThis/Testing/actions/runs/52065330910).
The diagnostic x86_64 artifact was downloaded to `~/Downloads/AltServer-x86_64`.
On 27 December, inspection confirmed all four `[AUTH-DIAG]` strings in that
executable and in the executable image of each of three running instances
(PIDs 26657, 26825 and 26954). Their stderr destinations are:

- PID 26657: `~/.xsession-errors`
- PID 26825: `~/.xsession-errors`
- PID 26954: the launching terminal (`/dev/pts/0`)

The previous `~/resource/AltServer` binary is not the diagnostic executable;
the running instances are launched from `~/Downloads/AltServer-x86_64`.
This distinction matters when checking logs or replacing the installed binary.

**Current status:** the diagnostic build is confirmed running, but no
`[AUTH-DIAG]` trace from a controlled sign-in attempt has been collected yet.
Next, inspect the filtered contents of `~/.xsession-errors` and identify the
AltServer listener/process before making one controlled sign-in attempt. Do not
collect or publish raw Anisette payloads, credentials, verification codes, device
identifiers, or unfiltered authentication logs. Avoid repeated sign-in attempts
while diagnosing the response-format failure.

**Not yet verified:** successful Apple ID authentication, trusted-device
two-factor completion, and successful AltStore installation/refresh after sign-in.
PR #21 remains open and unmerged pending diagnosis and validation.


### Follow-up process and socket inspection — 27 December 2026

A subsequent full socket/process snapshot found four AltServer diagnostic instances,
not just the three seen in the earlier snapshot:

| AltServer PID | TCP listener | Companion process |
|---:|---:|---:|
| 26657 | 41397 | `python3` PID 26701 |
| 26825 | 33647 | `python3` PID 26869 |
| 27159 | 55771 | `python3` PID 27204 |
| 27207 | 56883 | `python3` PID 27250 |

All four TCP listeners were bound to `0.0.0.0` on dynamically assigned ports.
The process listing showed all four AltServer executables running from
`~/Downloads/AltServer-x86_64`. The earlier PID 26954 was no longer present;
PID 27207 was running in the current terminal. The socket-FD check found a
socket descriptor for PIDs 26657 and 26825; the command's requested PID list
did not include the two newer processes, so their descriptors were not checked
by that loop.

No listener appeared on the previously guessed ports 43983 or 40437. The
snapshot does **not** identify what each dynamic listener handles, and it does
not establish that any of them is the source of the response-parsing error.
Do not assume these ports are Apple's GrandSlam endpoint or the Anisette API
without tracing the actual requests.

The UDP snapshot showed `netmuxd` listening on port 5353, alongside Avahi.
The log directory contained:
- `altserver-daemon.log` — 335,393 bytes, last modified 26 December 2026 23:18
- `netmuxd.log` — 107,812 bytes, last modified 26 December 2026 23:36
- `anisette-server.log` — 837 bytes, last modified 14 December 2026 11:20
- `usbmuxd.log` — 7,000 bytes, last modified 14 December 2026 15:32

These timestamps show that the listed service logs were not being updated
during this 27 December snapshot. The absence of matching diagnostic lines in
`~/.xsession-errors` therefore remains inconclusive: the current terminal
instance writes stderr to its terminal, and the two newer processes were not
included in the earlier log check.

**Next diagnostic step:** capture only the four `[AUTH-DIAG]` marker lines
from the terminal/session that actually performs the sign-in, and inspect the
newer process descriptors as well. Before another sign-in, reduce the setup to
one known AltServer instance so the request and its listener can be correlated.
Do not kill processes or change listener configuration until the user confirms
which instance is the one they are actively using. Continue to keep credentials,
Anisette data, verification codes, device identifiers, and raw request/response
bodies out of shared logs.


### Duplicate AltServer cleanup — 27 December 2026

The user sent `SIGTERM` to the three background AltServer processes
(PIDs 26657, 26825 and 27159). A follow-up process check confirmed that only
PID 27207 remains:

```text
27207 26946 pts/0 ... /home/tinkerpad/Downloads/AltServer-x86_64
```

PID 27207 is attached to the user's active terminal (`pts/0`), so it was
preserved. This confirms that only one `AltServer-x86_64` process remains.
It does **not** yet confirm that the companion Python processes seen in the
earlier socket listing have exited, nor that their listeners have closed.
Check remaining Python processes and listening sockets before treating the
environment as fully clean.

**Next step:** inspect remaining relevant Python processes and TCP listeners.
Do not terminate an unfamiliar Python process until its command line and parent
relationship are identified.


### Companion-process and listener verification — 27 December 2026

The follow-up check after cleanup found only one AltServer-related Python
process: PID 27250, whose parent is the retained AltServer PID 27207 and whose
TTY is also `pts/0`. Its command registers the Bonjour service
`_altserver._tcp` through `DNSServiceRegister` and waits; it is the active
instance's service-advertising helper, not one of the orphaned helpers from the
stopped instances. Leave it running with PID 27207.

The TCP listener snapshot now shows only one AltServer-related listener:
`0.0.0.0:56883`, shared by AltServer PID 27207 and its helper PID 27250.
Other listeners shown are the system DNS resolver and CUPS. The remaining
Python processes are the unrelated Blueman and system-config-printer desktop
applets.

**Cleanup status:** one AltServer process and its associated Bonjour helper
remain; the three duplicate AltServer instances and their associated Python
helpers are no longer present in the process/socket snapshot. This is a clean
single-instance baseline for the next diagnostic attempt. The dynamic port
56883 is the current listener, not a fixed port to hard-code.


### Stalled sign-in / live process inspection — 27 December 2026

During a sign-in attempt, the user reported that AltStore remained on its thinking spinner and AltServer continued running, but no diagnostic output appeared in the AltServer terminal.

The live process inspection for the retained instance (PID 27207) found:

- Both stdout and stderr (/proc/27207/fd/1 and /proc/27207/fd/2) point to the active terminal, /dev/pts/0. Diagnostic output should therefore be visible in that terminal if the instrumented code path is reached and writes to stderr.
- The process was in state Sl+, at 0.0% CPU, with wait channel hrtimer_nanosleep. This is consistent with an idle/sleeping process at the instant sampled; it does not prove a deadlock.
- `ss -tnp | grep -E '27207|27250'` returned no established TCP connections involving either process at the time of inspection.
- The process had descriptors 0–2 attached to the terminal, eventfd 3, epoll fd 4, listening socket fd 5 (socket inode 171802), and inotify fd 6. No additional socket descriptors were shown.
- The previous listener snapshot identified the active listener as TCP port 56883, shared by AltServer PID 27207 and Bonjour helper PID 27250. The current command inspected established TCP connections, not listening sockets, so its empty result is not evidence that the listener disappeared.

**Interpretation:** no [AUTH-DIAG] messages and no active TCP connection involving the AltServer process were observed during the reported spinner. This does not yet establish whether AltStore failed to discover/connect to AltServer, whether the request was handled by another component, or whether a request reached AltServer and stalled before the instrumented GrandSlam path. The spinner alone is not proof of an Apple-side authentication rejection.

**Next step:** while the spinner is still visible, capture a narrowly scoped snapshot of all TCP connections and the listener, then inspect the terminal output immediately after one controlled attempt. Correlate the AltStore client connection with port 56883 and the AltServer diagnostic markers before changing authentication patches. Do not repeatedly retry sign-in, terminate the retained instance, or expose raw credentials, Anisette values, verification codes, device identifiers, or HTTP bodies.


### TCP connection snapshot during the AltStore sign-in spinner — 27 December 2026

While the user reported that the AltStore app remained on its thinking spinner, a full `sudo ss -tnp` snapshot showed no established TCP connection involving AltServer PID 27207 or its Bonjour helper PID 27250. The AltServer listener was still present on `0.0.0.0:56883`, owned by both processes, and AltServer remained in state `Sl+` at 0.0% CPU with wait channel `hrtimer_nanosleep`.

The only LAN TCP connections in the snapshot were owned by `netmuxd` PID 26074, between host `192.168.0.215` and device-side address `192.168.0.123` (host ports 43244 and 49136; peer ports 50023 and 62078). These are not connections to AltServer's listener on port 56883. The snapshot therefore provides no evidence that the sign-in attempt reached this AltServer instance. It also does not prove the iPhone-to-host USB/network transport is broken: the observed netmuxd connections show that a separate device transport was active.

**Important diagnostic distinction:** the `[AUTH-DIAG]` markers added by PR #21 are in the Linux AltServer GrandSlam authentication path. If the sign-in spinner is generated by the AltStore iOS app performing its own Apple ID authentication directly with Apple's servers, that operation would not necessarily contact this Linux AltServer and would not produce these server-side markers. The absence of an AltServer connection/trace during the spinner is therefore consistent with the sign-in flow not traversing AltServer; it is not proof of a failure inside AltServer's GrandSlam code. Confirm which component owns the sign-in request before changing server-side patches.

**Next step:** do not repeat sign-in yet. Identify whether the spinner is on the iPhone's AltStore app or in a Linux AltServer UI, and inspect the corresponding client-side diagnostic/log path. Keep the single AltServer instance running; port 56883 is listening and no connection to it was present in this snapshot. Do not publish credentials, verification codes, Anisette values, device identifiers, or raw authentication bodies.


### netmuxd exit and next Bonjour discovery check — 27 December 2026

A later inspection found that `netmuxd` PID 26074 had exited. Attempts to inspect
`/proc/26074` consequently returned “No such file or directory”; this is
consistent with the process no longer existing, not a filesystem fault.
Neither a system-level `netmuxd.service` nor a user-level `netmuxd.service`
was found, and no matching user service unit appeared in
`systemctl --user list-units --all`. The process's former parent was the
user systemd manager (PID 1121), but the process has since exited.

The terminal that originally launched AltServer has been closed, so its
`DNSServiceRegister result` startup line cannot be recovered from that
terminal. The DNS-SD library itself was present at
`/lib/x86_64-linux-gnu/libdns_sd.so` (with the versioned
`libdns_sd.so.1` also registered by the dynamic linker).

**Next diagnostic step:** check whether netmuxd has stayed stopped, whether
the single AltServer instance and its helper are still running, whether Avahi
can now see the advertised `_altserver._tcp` service, and whether Avahi is
active. Run:

```sh
echo "===== CURRENT NETMUXD ====="
pgrep -a netmuxd || echo "netmuxd is not running"

echo
echo "===== CURRENT ALTSERVER ====="
pgrep -a -f 'AltServer|DNSServiceRegister' || echo "AltServer is not running"

echo
echo "===== ALTSERVER DISCOVERY ====="
avahi-browse -rt _altserver._tcp

echo
echo "===== AVAHI STATUS ====="
systemctl is-active avahi-daemon
```

The output of this check has not yet been collected. Do not infer that
Bonjour discovery is fixed merely because netmuxd exited; the service must
actually appear in the Avahi browse result. Do not restart or terminate
processes until this snapshot is reviewed.


### Active netmuxd device connections and missing Bonjour advertisement — 27 December 2026

The latest read-only process/socket snapshot found that netmuxd had restarted
under a new PID; the earlier PID 26074 was gone, but netmuxd is not currently
stopped:

- Current process: PID 28335, parent PID 1121 (the user systemd manager),
  running `/home/tinkerpad/resource/netmuxd --disable-usb --socket-path /var/run/netmuxd`.
- Its parent/process tree confirms it is a user-session child, not a discovered
  `netmuxd.service` unit. The earlier `systemctl --user status netmuxd`
  result still reported that no such unit exists.
- Two established TCP connections are owned by netmuxd PID 28335:
  host `192.168.0.215:38154` to device `192.168.0.123:62078`, and host
  `192.168.0.215:42220` to device `192.168.0.123:50024`.
  These show that netmuxd currently has active connections to the iPhone-side
  address. Do not stop or signal netmuxd as a casual mDNS test; doing so may
  interrupt active device transport.

The same socket snapshot shows both netmuxd PID 28335 and avahi-daemon PID 597
with UDP sockets on port 5353 (IPv4 and IPv6). This is consistent with the
previously observed duplicate-mDNS-stack warnings and makes mDNS interference
a plausible hypothesis, but does not prove which process is preventing
discovery. Avahi is active, yet `avahi-browse -rt _altserver._tcp` returned
no service.

AltServer PID 27207 and its Python DNS-SD helper PID 27250 are still running
from the user's terminal. The helper's displayed command constructs the
registration call with `sdRef = c_int()`, then calls
`DNSServiceRegister(...)` for `_altserver._tcp`, advertising port
`13278` and TXT data `serverID=1234567`, before waiting indefinitely.
Its stdout and stderr both point to `/dev/pts/0`; the registration return
value may be visible in that terminal, but was not included in the captured
output. The helper's use of `ctypes.c_int()` for a DNS-SD service reference
is suspicious on 64-bit Linux because the DNS-SD API uses an opaque,
pointer-sized `DNSServiceRef`; this is a candidate implementation defect,
not yet a confirmed cause. A safe correction should use pointer-sized storage
(e.g. `ctypes.c_void_p`) and check the return code before relying on the
registration.

The current listener snapshot shows the AltServer/helper TCP listener at
`0.0.0.0:56883`, whereas the helper command advertises DNS-SD port
`13278`. This discrepancy needs source-level verification before changing
either port; the snapshot alone does not establish whether 13278 is intentional
or whether the advertised service is stale/misconfigured.

**Current interpretation:** there are at least two independent discovery
questions: whether the helper's DNS-SD registration succeeds, and whether
mDNS packets are reliably handled while netmuxd and Avahi both bind UDP 5353.
The empty Avahi browse result confirms that the service is not currently
visible to this local browse, but does not by itself distinguish a failed
registration, multicast interference, or an incorrect advertised service
record.

**Next steps:** preserve the working netmuxd/iPhone connections. First inspect
the helper's registration return value from its existing terminal and verify
the DNS-SD helper source/port selection in the repository. Then design a
controlled, reversible mDNS test that does not terminate netmuxd while it is
carrying the two observed device connections. Do not change the advertised
port, stop netmuxd, restart Avahi, or alter authentication patches until the
registration code and intended port are confirmed. Keep credentials,
Anisette data, verification codes, device identifiers, and raw authentication
payloads out of shared logs.


### Bonjour DNS-SD helper source inspection and pointer-size fix — 27 December 2026

Inspection of the exact pinned upstream source
(`NyaMisty/AltServer-Linux` commit
`78764512b735e7a731ef4ff36aca8d80dbd8d7c8`) traced the Python helper
seen as PID 27250 to `libraries/dnssd_loader/dnssd_loader.cpp`. The helper
is generated by the C++ `DNSServiceRegister` compatibility wrapper; it is
not launched by `main.py`.

The pinned `libraries/dnssd_loader/dns_sd.h` declares
`DNSServiceRef` as `struct _DNSServiceRef_t *` (line 88), and
`DNSServiceRegister` accepts a `DNSServiceRef *`. The wrapper instead
generated `sdRef = c_int()` and passed `byref(sdRef)`. On this 64-bit
host, that provides only four bytes for an eight-byte pointer output
parameter. This is a confirmed ABI/type-size defect in the helper and can
corrupt adjacent Python-managed memory during registration.

The wrapper also printed the immediate `DNSServiceRegister` return code
and then waited forever regardless of whether registration succeeded. A
nonzero return could therefore leave a live Python helper process even
though it had failed to register a service. The new patch
`0010-Use-pointer-sized-storage-for-DNSServiceRef.patch` changes the
storage to `c_void_p()` and exits the helper on a nonzero registration
result, so a failed registration is visible rather than masquerading as
a healthy, indefinitely waiting helper.

**Port interpretation correction:** the DNS-SD header documents the
`port` argument as being in network byte order. The helper's command
shows the host-order value `13278`; on little-endian x86_64, passing that
integer directly produces the network-order port value observed by the
socket/browser as `56883`. Thus the `13278` argument and the
`0.0.0.0:56883` listener are consistent with the API's byte-order
convention. The earlier note describing this as a likely port mismatch
was incorrect; do not change either port based on that observation.

The pointer-size fix is proposed on branch
`fix/dnssd-service-ref-pointer`. It has not yet been built or tested on
the user's machine. The existing `netmuxd` process was deliberately left
running because the latest snapshot showed two active TCP connections to
the iPhone. The separate mDNS coexistence question (netmuxd and Avahi both
binding UDP 5353) remains unresolved and should be revisited only after
the corrected helper's registration result is available.

**Validation required:** the pull-request build must apply patch 0010 to
the pinned upstream source and compile both architectures. After a passing
build, install only the resulting diagnostic binary when the user is ready,
capture the helper's `DNSServiceRegister result`, and confirm whether
`avahi-browse -rt _altserver._tcp` now discovers the service. A zero
return code confirms the API accepted the registration request, but
discovery must still be verified independently. Do not stop netmuxd or
restart Avahi while it is carrying active device connections.

### Apple GrandSlam -20970 investigation update — 27 December 2026

The user confirmed the affected client is **AltStore Classic 2.3.4 on iPhone**. The
Linux AltServer is now running the build containing the Bonjour pointer-size fix
(PR #22), and the user confirmed that AltServer is advertising successfully:
`avahi-browse -rt _altserver._tcp` returned the `Tinkerpad` service on
`192.168.0.215:39081` (TXT `serverID=1234567`). This supersedes the earlier
empty browse result and the old listener/port snapshots above. Do not reuse
historical PIDs or ports from those snapshots.

#### Confirmed Apple-side change

The current evidence strongly identifies the present `-20970` as Apple's
December 25 GrandSlam client-identification rejection, not a bad password or
a Bonjour failure:

- [AltStore issue #1922](https://github.com/altstoreio/AltStore/issues/1922)
  reports the same `-20970` from official AltServer 1.8.7 across multiple
  macOS versions and iOS devices.
- [SideInstaller issue #260](https://github.com/FrizzleM/SideInstaller/issues/260)
  documents that Apple's initial `init` request returns `-20970` before
  the password is sent or checked. Do not keep retrying or change the Apple
  ID password because of this specific error.
- SideInstaller 2.7.1 reports a working fix: explicitly identify the client
  app in the GrandSlam request. Its changelog says it now identifies itself
  as SideInstaller. This is independent evidence that the missing app identity
  is the immediate cause of the first rejection.
- [AltSign PR #68](https://github.com/rileytestut/AltSign/pull/68) adds
  `capp=Xcode` to the client dictionary and adds
  `X-Apple-Client-App-Name: Xcode` plus
  `X-Apple-I-Client-Bundle-Id: com.apple.dt.Xcode` to authentication
  headers. The PR is open and unmerged in the latest inspected state. Its
  discussion reports that the change gets past `-20970`, but the test then
  fails at the next Apple check with `-29004`; it does not establish a
  complete successful sign-in.

#### What this means for this repository

Patch
`patches/upstream/0008-Identify-the-Xcode-client-in-Apple-GrandSlam-sign-in.patch`
already adds the same Xcode client identity to this Linux AltServer's
GrandSlam init/complete requests and trusted-device two-factor requests.
Therefore, blindly adding the same four headers again is not the next fix.

The key unresolved question is **which component is making the failing
GrandSlam request**. The user's error is shown in AltStore Classic on the
iPhone. Earlier controlled process/socket snapshots during the iPhone spinner
showed no connection to the Linux AltServer listener and no
`[AUTH-DIAG]` markers. Those observations are consistent with the iPhone
AltStore app performing its own Apple sign-in request directly, rather than
routing that credential sign-in through this Linux AltServer. They are not
conclusive for the current run, but they make an AltServer-only patch an
unproven fix for the iPhone Settings sign-in screen.

The Xcode identity used by AltSign PR #68 is appropriate to that AltSign
implementation, but do not blindly copy it into a different app if that app
has its own client identity. A client should identify itself consistently
with its actual app name and bundle identifier.

#### Next investigation

1. Inspect the AltStore 2.3.4 sign-in flow and its pinned AltSign dependency
   to establish whether the iPhone Settings sign-in uses the same GrandSlam
   implementation as AltServer, and whether the client identity is added to
   both `init` and `complete`.
2. Compare that code with SideInstaller 2.7.1 and AltSign PR #68. Identify the
   correct AltStore app name and bundle identifier from its own project
   metadata; do not assume Xcode is the right identity for the iOS app.
3. Treat `-29004` as a possible subsequent anisette-identity screening
   failure only after `-20970` is passed. The December 26 iLoader analysis
   reports that many newly provisioned identities are rejected and that
   device-ID case must match the identity used at provisioning. Do not
   transplant its hard-coded client-info values or retry loop without
   verifying compatibility with this repository's anisette provider and
   device-ID handling.
4. Keep the working AltServer and netmuxd/device transport running. Do not
   repeat sign-in merely to collect more logs, and never capture or publish
   passwords, 2FA codes, anisette payloads, device identifiers, or raw
   authentication bodies.

**Current status:** Bonjour advertisement is now confirmed working. The
December 25 `-20970` cause is strongly identified as missing GrandSlam app
identity. The Linux AltServer patch already contains an Xcode identity, but
the iPhone AltStore 2.3.4 sign-in path has not yet been proven to use that
server path or to carry the appropriate AltStore identity. No new auth patch
or successful end-to-end sign-in is claimed yet.

### AltStore iPhone client source comparison — 27 December 2026

The AltStore source tree was inspected to resolve whether the iPhone Settings
sign-in uses Linux AltServer. Its `AuthenticationOperation.signIn()` obtains
anisette data with `FetchAnisetteDataOperation` and then calls
`ALTAppleAPI.shared.authenticate(appleID:password:anisetteData:...)`
directly. The authentication UI passes the Apple ID and password into that
operation. This is a client-side AltSign call; it is not a request routed
through the Linux AltServer's GrandSlam implementation.

The AltStore repository tracks AltSign as a Git submodule. The inspected
AltStore tree points to AltSign commit
`4746156408ca633bbfce4c267949053ca45886fe`. In that exact source revision,
`AltSign/Sources/ALTAppleAPI+Authentication.swift`:

- Builds the GrandSlam client dictionary without a `capp` field.
- Sends GrandSlam `init` and `complete` through
  `sendAuthenticationRequest` with `Content-Type`,
  `X-MMe-Client-Info`, `Accept`, and `User-Agent`, but no
  `X-Apple-Client-App-Name` or
  `X-Apple-I-Client-Bundle-Id`.
- Uses the Xcode auth app identifier (`com.apple.gs.xcode.auth`) later
  for app-token acquisition, and Xcode-related headers for two-factor
  requests, but that does not supply the missing app identity on the initial
  GrandSlam init/complete requests.

This matches the exact gap described in
[AltSign PR #68](https://github.com/rileytestut/AltSign/pull/68): add
`capp=Xcode` to the client dictionary, add
`X-Apple-Client-App-Name: Xcode` and
`X-Apple-I-Client-Bundle-Id: com.apple.dt.Xcode` to the GrandSlam
authentication request headers, and add the client-name header to the
two-factor request. PR #68 was still open and unmerged when inspected.
Its discussion reports that this change passes the `-20970` gate, but
then encounters `-29004` with rejected anisette identities; full sign-in
was not demonstrated.

**Diagnosis:** the iPhone AltStore authentication code contains the missing
client-identification fields at the source revision inspected. The server-side
patch 0008 cannot change this client-side call. The direct code-level fix
belongs in AltSign (and then in the AltSign revision bundled by AltStore),
not in Bonjour, netmuxd, or another Linux AltServer patch. The existing
Linux patch remains relevant for sign-ins that actually traverse the Linux
AltServer, but it is not a fix for the iPhone app's own Settings sign-in.

**Implementation decision:** do not add another server-only patch.
The repository's dedicated patched-AltStore workflow now applies the four
client-identity additions against a pinned AltSign source and builds a separate
AltStore IPA. See "Building AltStore with the GrandSlam client-identity fix"
below. A successful build still needs an on-device test; if Apple then returns
`-29004`, investigate anisette identity provisioning as a separate
second-stage issue.

### Building AltStore with the GrandSlam client-identity fix

The repository already contains a dedicated macOS GitHub Actions workflow at
`.github/workflows/build-altstore.yml`. It checks out the pinned AltStore
Classic source and its pinned AltSign dependency, applies the four-line
client-identity change from [AltSign PR #68](https://github.com/rileytestut/AltSign/pull/68),
and builds an unsigned iOS app which AltServer can sign during installation.
This is separate from the Linux AltServer build: changing the Linux binary
alone cannot change the AltSign copy embedded in the iPhone app.

The workflow now also runs for pull requests targeting `rewrite` when this
workflow or this README changes. Before compiling, it checks that the pinned
AltSign source contains exactly:
- one `capp = Xcode` entry in the GrandSlam client dictionary;
- two `X-Apple-Client-App-Name: Xcode` header entries;
- one `X-Apple-I-Client-Bundle-Id: com.apple.dt.Xcode` header entry.

It runs `git diff --check` before showing the patch. The build step compares
the built app's Core Data model with the current official AltStore app and
stops if they differ, checks that the client-name header made it into the
built app, signs the app bundle for packaging, and uploads
`AltStore-patched.ipa` as a workflow artifact. The artifact is installed
from the Linux AltServer script using its `f` (install IPA) option.

**Important verification limit:** this workflow validates compilation,
packaging, and presence of the patch; it cannot prove Apple will accept the
anisette identity. Upstream AltSign PR #68 has a report that the new identity
passes Apple's `-20970` rejection but then receives `-29004` during
anisette screening. Do not interpret a successful build as a successful
Apple sign-in. `-29004` is a refused anisette identity: see "Refused
anisette identities (-29004)" above. The build also sets up Remote
AltServer's own anisette identities with the serial number Apple accepts;
one AltStore already set up without it stays refused until another Remote
AltServer is chosen, which makes AltStore set up a new one.
