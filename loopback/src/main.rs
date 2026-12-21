//! altserver-loopback answers the phone's WireGuard tunnel and sends everything the phone addresses to 10.7.0.1
//! straight back to it, the way LocalDevVPN does on the phone itself.
//!
//! AltStore's Remote AltServer installs apps by connecting to the phone's own pairing service at 10.7.0.1:49152
//! (OnDeviceClient in AltStore 2.3). An app on the phone can only reach that service through a VPN that turns the
//! packets around. The WireGuard app can't do that on its own: something has to answer the tunnel. SideStore and
//! StikDebug answer it inside their own apps; AltStore doesn't, so this program answers it on the computer instead.

use std::collections::HashMap;
use std::fmt::Write as _;
use std::fs;
use std::io::{self, Read, Write};
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddr, UdpSocket};
use std::os::unix::fs::OpenOptionsExt;
use std::path::Path;
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use base64::engine::general_purpose::STANDARD as BASE64;
use base64::Engine;
use boringtun::noise::errors::WireGuardError;
use boringtun::noise::{Tunn, TunnResult};
use boringtun::x25519::{PublicKey, StaticSecret};
use qrcode::{Color, EcLevel, QrCode};
use socket2::{Domain, Protocol, SockAddr, Socket, Type};

const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Where AltStore looks for the phone's own services (OnDeviceClient.tunnelHost)
const LOOPBACK_ADDRESS: [u8; 4] = [10, 7, 0, 1];
/// The phone's own address inside the tunnel, the one LocalDevVPN uses by default
const PHONE_ADDRESS: &str = "10.7.1.1/32";
/// The port of the phone's pairing service that AltStore connects to (OnDeviceClient.tunnelPort)
const PAIRING_PORT: u16 = 49152;
const DEFAULT_PORT: u16 = 51820;

/// How long the phone gets to answer a connection to its pairing service before it counts as no answer
/// (AltStore itself gives up after one second)
const ANSWER_TIMEOUT: Duration = Duration::from_secs(3);
/// The same answer is logged again only after this long, so AltStore checking every few seconds doesn't fill the log
const REPEAT_LOG_AFTER: Duration = Duration::from_secs(600);
/// A phone that was quiet for this long is reported again when it comes back
const QUIET_PHONE: Duration = Duration::from_secs(300);
const TRAFFIC_LOG_INTERVAL: Duration = Duration::from_secs(60);
const BAD_HANDSHAKE_LOG_INTERVAL: Duration = Duration::from_secs(60);
/// boringtun's timers (handshake retries, session expiry) want to run about this often
const TIMER_INTERVAL: Duration = Duration::from_millis(250);
const BUFFER_SIZE: usize = 65536 + 256;

const USAGE: &str = "\
usage: altserver-loopback show <state file> <address[:port]>
       altserver-loopback endpoint <state file>
       altserver-loopback serve <state file>
       altserver-loopback self-test
       altserver-loopback --version

show      creates the keys in <state file> if needed, saves the address the phone reaches this computer at, and
          prints the phone's WireGuard tunnel as a QR code and as text
endpoint  prints the saved address
serve     answers the phone's tunnel until stopped
self-test runs a WireGuard handshake and a packet through the loopback on this computer";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let result = match args.as_slice() {
        ["--version"] | ["-V"] => {
            println!("altserver-loopback {VERSION}");
            Ok(())
        }
        ["show", state, endpoint] => show(Path::new(state), endpoint),
        ["endpoint", state] => print_endpoint(Path::new(state)),
        ["serve", state] => serve(Path::new(state)),
        ["self-test"] => self_test().map(|()| println!("self-test passed")),
        _ => {
            eprintln!("{USAGE}");
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}

// MARK: - Keys and the phone's tunnel

/// What the state file holds: both private keys (the phone's too, so its tunnel can be shown again), the UDP port
/// this computer listens on and the address the phone reaches it at.
#[derive(Debug, Clone, PartialEq, Eq)]
struct State {
    server_key: [u8; 32],
    phone_key: [u8; 32],
    port: u16,
    endpoint: Option<String>,
}

impl State {
    fn new() -> Result<State, String> {
        Ok(State { server_key: new_private_key()?, phone_key: new_private_key()?, port: DEFAULT_PORT, endpoint: None })
    }

    /// Ok(None) when the file doesn't exist yet
    fn load(path: &Path) -> Result<Option<State>, String> {
        let text = match fs::read_to_string(path) {
            Ok(text) => text,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(format!("Couldn't read {}: {error}", path.display())),
        };
        let mut values = HashMap::new();
        for line in text.lines() {
            let line = line.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            if let Some((key, value)) = line.split_once('=') {
                values.insert(key.trim().to_string(), value.trim().to_string());
            }
        }
        let key = |name: &str| -> Result<[u8; 32], String> {
            let text = values.get(name).ok_or_else(|| format!("{} has no {name}", path.display()))?;
            decode_key(text).ok_or_else(|| format!("{name} in {} isn't a WireGuard key", path.display()))
        };
        let port = match values.get("ListenPort") {
            Some(text) => text.parse().map_err(|_| format!("ListenPort in {} isn't a port", path.display()))?,
            None => DEFAULT_PORT,
        };
        let endpoint = values.get("Endpoint").filter(|text| !text.is_empty()).cloned();
        Ok(Some(State { server_key: key("ServerPrivateKey")?, phone_key: key("PhonePrivateKey")?, port, endpoint }))
    }

    fn load_or_create(path: &Path) -> Result<State, String> {
        if let Some(state) = State::load(path)? {
            return Ok(state);
        }
        let state = State::new()?;
        state.save(path)?;
        Ok(state)
    }

    /// Written to a new file that only this user can read, then moved over the old one
    fn save(&self, path: &Path) -> Result<(), String> {
        let mut text = String::from(
            "# Keys of the WireGuard tunnel that stands in for LocalDevVPN (altserver-loopback). Keep this file private:\n\
             # anyone with it can use the tunnel. Deleting it makes new keys, and the phone then needs the new QR code.\n",
        );
        let _ = writeln!(text, "ServerPrivateKey = {}", BASE64.encode(self.server_key));
        let _ = writeln!(text, "PhonePrivateKey = {}", BASE64.encode(self.phone_key));
        let _ = writeln!(text, "ListenPort = {}", self.port);
        if let Some(endpoint) = &self.endpoint {
            let _ = writeln!(text, "Endpoint = {endpoint}");
        }
        let temporary = path.with_extension("part");
        let write = || -> io::Result<()> {
            let _ = fs::remove_file(&temporary);
            let mut file = fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&temporary)?;
            file.write_all(text.as_bytes())?;
            file.sync_all()?;
            fs::rename(&temporary, path)
        };
        write().map_err(|error| {
            let _ = fs::remove_file(&temporary);
            format!("Couldn't save {}: {error}", path.display())
        })
    }

    fn phone_config(&self, endpoint: &str) -> String {
        // Only 10.7.0.1 goes through the tunnel, so the phone's other traffic and its DNS stay as they are
        format!(
            "[Interface]\nPrivateKey = {}\nAddress = {PHONE_ADDRESS}\n\n[Peer]\nPublicKey = {}\nAllowedIPs = {}/32\nEndpoint = {endpoint}\n",
            BASE64.encode(self.phone_key),
            BASE64.encode(public_key(&self.server_key)),
            dotted(LOOPBACK_ADDRESS),
        )
    }
}

fn new_private_key() -> Result<[u8; 32], String> {
    let mut key = [0u8; 32];
    fs::File::open("/dev/urandom")
        .and_then(|mut random| random.read_exact(&mut key))
        .map_err(|error| format!("Couldn't read random bytes for a key: {error}"))?;
    // Clamped like `wg genkey` does
    key[0] &= 248;
    key[31] &= 127;
    key[31] |= 64;
    Ok(key)
}

fn public_key(private_key: &[u8; 32]) -> [u8; 32] {
    PublicKey::from(&StaticSecret::from(*private_key)).to_bytes()
}

fn decode_key(text: &str) -> Option<[u8; 32]> {
    BASE64.decode(text).ok()?.try_into().ok()
}

fn dotted(address: [u8; 4]) -> String {
    format!("{}.{}.{}.{}", address[0], address[1], address[2], address[3])
}

/// host or host:port (an IPv6 address in brackets), with this computer's port added when there is none
fn normalize_endpoint(text: &str, port: u16) -> Result<String, String> {
    let text = text.trim();
    let invalid = || format!("'{text}' isn't an address: give a host name or IP address, optionally with :port");
    if text.is_empty() || text.contains(char::is_whitespace) || text.contains('/') {
        return Err(invalid());
    }
    if text.parse::<SocketAddr>().is_ok() {
        return Ok(text.to_string());
    }
    if let Ok(address) = text.parse::<std::net::Ipv6Addr>() {
        return Ok(format!("[{address}]:{port}"));
    }
    match text.rsplit_once(':') {
        Some((host, number)) if !host.is_empty() && !host.contains(':') => {
            number.parse::<u16>().ok().filter(|&number| number != 0).ok_or_else(invalid)?;
            Ok(text.to_string())
        }
        Some(_) => Err(invalid()),
        None => Ok(format!("{text}:{port}")),
    }
}

fn show(path: &Path, endpoint: &str) -> Result<(), String> {
    let mut state = State::load_or_create(path)?;
    let endpoint = normalize_endpoint(endpoint, state.port)?;
    if state.endpoint.as_deref() != Some(endpoint.as_str()) {
        state.endpoint = Some(endpoint.clone());
        state.save(path)?;
    }
    let config = state.phone_config(&endpoint);
    print!("{}\n{config}", render_qr(&config)?);
    Ok(())
}

fn print_endpoint(path: &Path) -> Result<(), String> {
    if let Some(endpoint) = State::load(path)?.and_then(|state| state.endpoint) {
        println!("{endpoint}");
    }
    Ok(())
}

/// The QR code with explicit black and white, so it scans in light and dark terminals alike: each character is
/// two modules, the upper one drawn by the foreground color of '▀' and the lower one by the background.
fn render_qr(text: &str) -> Result<String, String> {
    let code = QrCode::with_error_correction_level(text.as_bytes(), EcLevel::L)
        .map_err(|error| format!("Couldn't make a QR code: {error:?}"))?;
    let width = code.width();
    let colors = code.to_colors();
    let quiet = 2;
    let size = width + 2 * quiet;
    let dark = |x: usize, y: usize| {
        (quiet..quiet + width).contains(&x)
            && (quiet..quiet + width).contains(&y)
            && colors[(y - quiet) * width + (x - quiet)] == Color::Dark
    };
    let mut output = String::new();
    for y in (0..size).step_by(2) {
        let mut current = None;
        for x in 0..size {
            let cell = (dark(x, y), y + 1 < size && dark(x, y + 1));
            if current != Some(cell) {
                let foreground = if cell.0 { 30 } else { 97 };
                let background = if cell.1 { 40 } else { 107 };
                let _ = write!(output, "\x1b[{foreground};{background}m");
                current = Some(cell);
            }
            output.push('▀');
        }
        output.push_str("\x1b[0m\n");
    }
    Ok(output)
}

// MARK: - Turning packets around

/// What the diagnostics need to know about a packet that was sent back
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Reflected {
    length: usize,
    /// For TCP: (source port, destination port, flags), as the phone receives it
    tcp: Option<(u16, u16, u8)>,
}

const TCP: u8 = 6;
const SYN: u8 = 0x02;
const RST: u8 = 0x04;
const ACK: u8 = 0x10;

/// Swaps the source and destination of an IPv4 packet for 10.7.0.1, so the phone receives it from 10.7.0.1.
/// The IPv4, TCP and UDP checksums are sums over both addresses, so they stay valid.
/// Returns None, leaving the packet alone, for anything else.
fn reflect(packet: &mut [u8]) -> Option<Reflected> {
    if packet.len() < 20 || packet[0] >> 4 != 4 || packet[16..20] != LOOPBACK_ADDRESS {
        return None;
    }
    let header_length = usize::from(packet[0] & 0x0f) * 4;
    if header_length < 20 || header_length > packet.len() {
        return None;
    }
    for index in 12..16 {
        packet.swap(index, index + 4);
    }
    // Only the first fragment carries the TCP header
    let first_fragment = u16::from_be_bytes([packet[6], packet[7]]) & 0x1fff == 0;
    let tcp = (packet[9] == TCP && first_fragment && packet.len() >= header_length + 14).then(|| {
        let segment = &packet[header_length..];
        (u16::from_be_bytes([segment[0], segment[1]]), u16::from_be_bytes([segment[2], segment[3]]), segment[13])
    });
    Some(Reflected { length: packet.len(), tcp })
}

/// What happened when AltStore connected to the phone's pairing service
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Answer {
    Answered,
    Refused,
    Silent,
}

impl Answer {
    fn message(self) -> String {
        match self {
            Answer::Answered => format!("The phone's pairing service answered on port {PAIRING_PORT}, so AltStore can reach it"),
            Answer::Refused => format!(
                "The phone refused the connection to port {PAIRING_PORT}: its pairing service isn't listening there. \
                 Restart the phone, and check that Developer Mode is on"
            ),
            Answer::Silent => format!(
                "The phone didn't answer on port {PAIRING_PORT} within {} seconds. Check that it's on Wi-Fi: iOS \
                 doesn't answer over cellular data",
                ANSWER_TIMEOUT.as_secs()
            ),
        }
    }
}

/// Follows AltStore's connections to the pairing service and the amount of traffic, for the log
struct Diagnostics {
    /// AltStore's port of each connection the phone hasn't answered yet, and when it started
    pending: HashMap<u16, Instant>,
    last_answer: Option<(Answer, Instant)>,
    packets: u64,
    bytes: u64,
    traffic_since: Instant,
}

impl Diagnostics {
    fn new() -> Diagnostics {
        Diagnostics { pending: HashMap::new(), last_answer: None, packets: 0, bytes: 0, traffic_since: Instant::now() }
    }

    /// Returns the answer to log, if this packet settles one
    fn saw(&mut self, reflected: Reflected, now: Instant) -> Option<Answer> {
        self.packets += 1;
        self.bytes += reflected.length as u64;
        let (source, destination, flags) = reflected.tcp?;
        if destination == PAIRING_PORT && flags & SYN != 0 && flags & ACK == 0 {
            // AltStore connecting: its packet now goes to the pairing service
            self.pending.insert(source, now);
            return None;
        }
        if source == PAIRING_PORT && self.pending.contains_key(&destination) {
            let answer = if flags & RST != 0 {
                Answer::Refused
            } else if flags & SYN != 0 && flags & ACK != 0 {
                Answer::Answered
            } else {
                return None;
            };
            self.pending.remove(&destination);
            return self.report(answer, now);
        }
        None
    }

    /// Connections the phone left unanswered
    fn expire(&mut self, now: Instant) -> Option<Answer> {
        let before = self.pending.len();
        self.pending.retain(|_, started| now.duration_since(*started) < ANSWER_TIMEOUT);
        if self.pending.len() < before {
            self.report(Answer::Silent, now)
        } else {
            None
        }
    }

    fn report(&mut self, answer: Answer, now: Instant) -> Option<Answer> {
        if let Some((last, at)) = self.last_answer {
            if last == answer && now.duration_since(at) < REPEAT_LOG_AFTER {
                return None;
            }
        }
        self.last_answer = Some((answer, now));
        Some(answer)
    }

    /// "Sent N packets (X) back to the phone" once a minute while there is traffic
    fn traffic(&mut self, now: Instant) -> Option<String> {
        if now.duration_since(self.traffic_since) < TRAFFIC_LOG_INTERVAL {
            return None;
        }
        let summary = (self.packets > 0).then(|| {
            format!("Sent {} packets ({}) back to the phone in the last minute", self.packets, human_bytes(self.bytes))
        });
        self.packets = 0;
        self.bytes = 0;
        self.traffic_since = now;
        summary
    }
}

fn human_bytes(bytes: u64) -> String {
    match bytes {
        0..=9_999 => format!("{bytes} bytes"),
        10_000..=999_999 => format!("{} KB", bytes / 1000),
        _ => format!("{:.1} MB", bytes as f64 / 1_000_000.0),
    }
}

// MARK: - The WireGuard side

struct Loopback {
    tunnel: Tunn,
    /// Where the phone's tunnel was last heard from; replies go there, so the phone can change networks
    phone: Option<SocketAddr>,
    last_heard: Option<Instant>,
    last_bad_handshake: Option<Instant>,
    ignored_reported: bool,
    diagnostics: Diagnostics,
    received: Vec<u8>,
    decrypted: Vec<u8>,
    encrypted: Vec<u8>,
}

impl Loopback {
    fn new(server_key: [u8; 32], phone_public_key: [u8; 32]) -> Loopback {
        Loopback {
            tunnel: Tunn::new(StaticSecret::from(server_key), PublicKey::from(phone_public_key), None, None, 0, None),
            phone: None,
            last_heard: None,
            last_bad_handshake: None,
            ignored_reported: false,
            diagnostics: Diagnostics::new(),
            received: vec![0; BUFFER_SIZE],
            decrypted: vec![0; BUFFER_SIZE],
            encrypted: vec![0; BUFFER_SIZE],
        }
    }

    fn run(&mut self, socket: &UdpSocket, stop: &AtomicBool) -> Result<(), String> {
        socket.set_read_timeout(Some(TIMER_INTERVAL)).map_err(|error| format!("Couldn't set up the socket: {error}"))?;
        let mut last_tick = Instant::now();
        while !stop.load(Ordering::Relaxed) {
            match socket.recv_from(&mut self.received) {
                Ok((length, from)) => {
                    // Lent out while handle() uses the rest of self
                    let received = std::mem::take(&mut self.received);
                    self.handle(socket, &received[..length], from);
                    self.received = received;
                }
                Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => {}
                // A previous reply that couldn't be delivered (ICMP port unreachable) can surface here
                Err(error) if error.kind() == io::ErrorKind::ConnectionRefused => {}
                Err(error) => {
                    log(&format!("Couldn't receive from the network: {error}"));
                    std::thread::sleep(Duration::from_millis(500));
                }
            }
            if last_tick.elapsed() >= TIMER_INTERVAL {
                last_tick = Instant::now();
                self.tick(socket);
            }
        }
        Ok(())
    }

    fn handle(&mut self, socket: &UdpSocket, datagram: &[u8], from: SocketAddr) {
        let mut input = datagram;
        loop {
            match self.tunnel.decapsulate(Some(from.ip()), input, &mut self.decrypted) {
                TunnResult::WriteToNetwork(packet) => {
                    // A handshake answer or a cookie, then whatever was waiting for the session
                    send(socket, packet, from);
                    input = &[];
                }
                TunnResult::WriteToTunnelV4(packet, _) => {
                    match reflect(packet) {
                        Some(reflected) => {
                            match self.tunnel.encapsulate(packet, &mut self.encrypted) {
                                TunnResult::WriteToNetwork(encrypted) => send(socket, encrypted, from),
                                TunnResult::Err(error) => log(&format!("Couldn't encrypt a packet for the phone: {error:?}")),
                                _ => {}
                            }
                            if let Some(answer) = self.diagnostics.saw(reflected, Instant::now()) {
                                log(&answer.message());
                            }
                        }
                        None => self.ignored(),
                    }
                    break;
                }
                TunnResult::WriteToTunnelV6(..) => {
                    self.ignored();
                    break;
                }
                TunnResult::Done => break,
                TunnResult::Err(error) => {
                    // Not from the phone's tunnel, so it says nothing about where the phone is
                    self.rejected(datagram, &error);
                    return;
                }
            }
        }
        self.heard_from(from);
    }

    fn heard_from(&mut self, from: SocketAddr) {
        let now = Instant::now();
        let quiet = self.last_heard.is_none_or(|at| now.duration_since(at) >= QUIET_PHONE);
        if self.phone != Some(from) || quiet {
            log(&format!("The phone's WireGuard tunnel is connected from {}", display(from)));
        }
        self.phone = Some(from);
        self.last_heard = Some(now);
    }

    fn rejected(&mut self, datagram: &[u8], error: &WireGuardError) {
        // A handshake initiation is type 1 and 148 bytes. One this computer can't answer means the phone's tunnel
        // has other keys; anything else is noise, like a port scan
        let initiation = datagram.len() == 148 && datagram[0] == 1;
        if !initiation || !matches!(error, WireGuardError::InvalidMac | WireGuardError::WrongKey) {
            return;
        }
        let now = Instant::now();
        if self.last_bad_handshake.is_some_and(|at| now.duration_since(at) < BAD_HANDSHAKE_LOG_INTERVAL) {
            return;
        }
        self.last_bad_handshake = Some(now);
        log("A phone tried to connect with WireGuard keys this computer doesn't know. Its tunnel is from an older \
             setup: press v in the script and scan the QR code again");
    }

    fn ignored(&mut self) {
        if !self.ignored_reported {
            self.ignored_reported = true;
            log(&format!(
                "Ignoring traffic that isn't for {}: the phone's tunnel should only send that address (AllowedIPs)",
                dotted(LOOPBACK_ADDRESS)
            ));
        }
    }

    fn tick(&mut self, socket: &UdpSocket) {
        let now = Instant::now();
        if let Some(answer) = self.diagnostics.expire(now) {
            log(&answer.message());
        }
        if let Some(summary) = self.diagnostics.traffic(now) {
            log(&summary);
        }
        // Other results need nothing: ConnectionExpired only means the phone has been quiet, and it starts a new
        // handshake when it needs one
        if let TunnResult::WriteToNetwork(packet) = self.tunnel.update_timers(&mut self.encrypted) {
            if let Some(phone) = self.phone {
                send(socket, packet, phone);
            }
        }
    }
}

fn send(socket: &UdpSocket, packet: &[u8], to: SocketAddr) {
    if let Err(error) = socket.send_to(packet, to) {
        log(&format!("Couldn't send to the phone at {}: {error}", display(to)));
    }
}

fn serve(path: &Path) -> Result<(), String> {
    let state = State::load(path)?
        .ok_or_else(|| format!("{} doesn't exist yet: run `altserver-loopback show` first", path.display()))?;
    let socket = listen(state.port).map_err(|error| format!("Couldn't listen on UDP port {}: {error}", state.port))?;
    log(&format!(
        "altserver-loopback {VERSION} is answering the phone's WireGuard tunnel on UDP port {}{}",
        state.port,
        state.endpoint.as_deref().map(|endpoint| format!(" (the phone connects to {endpoint})")).unwrap_or_default()
    ));
    let stop = AtomicBool::new(false);
    Loopback::new(state.server_key, public_key(&state.phone_key)).run(&socket, &stop)
}

/// On IPv6 and IPv4 alike, since a DNS name for use away from home can lead the phone to either, and on IPv4 alone
/// where IPv6 is turned off
fn listen(port: u16) -> io::Result<UdpSocket> {
    let dual_stack = || -> io::Result<UdpSocket> {
        let socket = Socket::new(Domain::IPV6, Type::DGRAM, Some(Protocol::UDP))?;
        socket.set_only_v6(false)?;
        socket.bind(&SockAddr::from(SocketAddr::from((Ipv6Addr::UNSPECIFIED, port))))?;
        Ok(socket.into())
    };
    dual_stack().or_else(|_| UdpSocket::bind((Ipv4Addr::UNSPECIFIED, port)))
}

/// An IPv4 address as such, also when it arrives on the IPv6 socket as ::ffff:a.b.c.d
fn display(address: SocketAddr) -> String {
    match address {
        SocketAddr::V6(v6) => match v6.ip().to_ipv4_mapped() {
            Some(v4) => SocketAddr::from((v4, v6.port())).to_string(),
            None => address.to_string(),
        },
        SocketAddr::V4(_) => address.to_string(),
    }
}

fn log(message: &str) {
    println!("[{}] {message}", local_time());
}

fn local_time() -> String {
    // SAFETY: time() and localtime_r() only write to the tm passed in
    unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut tm: libc::tm = std::mem::zeroed();
        if libc::localtime_r(&now, &mut tm).is_null() {
            return now.to_string();
        }
        format!(
            "{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
            tm.tm_year + 1900,
            tm.tm_mon + 1,
            tm.tm_mday,
            tm.tm_hour,
            tm.tm_min,
            tm.tm_sec
        )
    }
}

// MARK: - Self-test

/// A phone's side of the tunnel, made with boringtun too, sends AltStore's first packet to the pairing service
/// through a loopback on this computer and checks that it comes back turned around. Runs the whole handshake and the
/// encryption, so CI can check under QEMU that nothing needs instructions an older processor lacks.
fn self_test() -> Result<(), String> {
    let server_key = new_private_key()?;
    let phone_key = new_private_key()?;
    // The socket `serve` uses, so where IPv6 works the phone's IPv4 packets arrive as IPv4-mapped addresses
    let server = listen(0).map_err(|error| format!("listen: {error}"))?;
    let port = server.local_addr().map_err(|error| format!("local_addr: {error}"))?.port();
    let server_address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let stop = Arc::new(AtomicBool::new(false));
    let thread = {
        let stop = Arc::clone(&stop);
        let mut loopback = Loopback::new(server_key, public_key(&phone_key));
        std::thread::spawn(move || loopback.run(&server, &stop))
    };
    let result = run_phone(phone_key, public_key(&server_key), server_address);
    stop.store(true, Ordering::Relaxed);
    thread.join().map_err(|_| "the loopback thread panicked".to_string())??;
    result
}

fn run_phone(phone_key: [u8; 32], server_public_key: [u8; 32], server: SocketAddr) -> Result<(), String> {
    let socket = UdpSocket::bind("127.0.0.1:0").map_err(|error| format!("bind: {error}"))?;
    socket.set_read_timeout(Some(Duration::from_secs(2))).map_err(|error| format!("timeout: {error}"))?;
    let mut phone = Tunn::new(StaticSecret::from(phone_key), PublicKey::from(server_public_key), None, None, 1, None);
    let syn = tcp_packet([10, 7, 1, 1], 50123, LOOPBACK_ADDRESS, PAIRING_PORT, SYN);
    let mut expected = syn.clone();
    reflect(&mut expected).ok_or("reflect() refused the test packet")?;

    let mut out = vec![0u8; BUFFER_SIZE];
    let mut received = vec![0u8; BUFFER_SIZE];
    // No session yet: this queues the packet and returns the handshake initiation
    match phone.encapsulate(&syn, &mut out) {
        TunnResult::WriteToNetwork(packet) => socket.send_to(packet, server).map_err(|error| format!("send: {error}"))?,
        _ => return Err("the phone's side didn't start a handshake".into()),
    };
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline {
        let length = match socket.recv_from(&mut received) {
            Ok((length, _)) => length,
            Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => continue,
            Err(error) => return Err(format!("receive: {error}")),
        };
        let mut input = &received[..length];
        loop {
            match phone.decapsulate(Some(server.ip()), input, &mut out) {
                TunnResult::WriteToNetwork(packet) => {
                    socket.send_to(packet, server).map_err(|error| format!("send: {error}"))?;
                    input = &[];
                }
                TunnResult::WriteToTunnelV4(packet, source) => {
                    if packet != expected.as_slice() || source.octets() != LOOPBACK_ADDRESS {
                        return Err(format!("the packet came back as {packet:02x?} from {source}"));
                    }
                    if !checksums_valid(packet) {
                        return Err("the packet came back with a bad checksum".into());
                    }
                    return Ok(());
                }
                TunnResult::Done => break,
                TunnResult::WriteToTunnelV6(..) => return Err("got an IPv6 packet back".into()),
                TunnResult::Err(error) => return Err(format!("the phone's side couldn't read an answer: {error:?}")),
            }
        }
    }
    Err("no packet came back within 10 seconds".into())
}

/// An IPv4 TCP packet with no payload and correct checksums
fn tcp_packet(source: [u8; 4], source_port: u16, destination: [u8; 4], destination_port: u16, flags: u8) -> Vec<u8> {
    let mut packet = vec![0u8; 40];
    packet[0] = 0x45;
    packet[2..4].copy_from_slice(&40u16.to_be_bytes());
    packet[4..6].copy_from_slice(&0x1234u16.to_be_bytes());
    packet[6] = 0x40; // don't fragment
    packet[8] = 64;
    packet[9] = TCP;
    packet[12..16].copy_from_slice(&source);
    packet[16..20].copy_from_slice(&destination);
    let checksum = internet_checksum(&packet[..20], 0);
    packet[10..12].copy_from_slice(&checksum.to_be_bytes());
    packet[20..22].copy_from_slice(&source_port.to_be_bytes());
    packet[22..24].copy_from_slice(&destination_port.to_be_bytes());
    packet[24..28].copy_from_slice(&0x0102_0304u32.to_be_bytes());
    packet[32] = 5 << 4;
    packet[33] = flags;
    packet[34..36].copy_from_slice(&65535u16.to_be_bytes());
    let checksum = internet_checksum(&packet[20..], pseudo_header_sum(&packet));
    packet[36..38].copy_from_slice(&checksum.to_be_bytes());
    packet
}

fn pseudo_header_sum(packet: &[u8]) -> u32 {
    let length = (packet.len() - 20) as u32;
    let words = |bytes: &[u8]| -> u32 { bytes.chunks(2).map(|pair| u32::from(u16::from_be_bytes([pair[0], pair[1]]))).sum() };
    words(&packet[12..20]) + u32::from(packet[9]) + length
}

fn internet_checksum(bytes: &[u8], initial: u32) -> u16 {
    let mut sum = initial;
    for chunk in bytes.chunks(2) {
        sum += u32::from(u16::from_be_bytes([chunk[0], *chunk.get(1).unwrap_or(&0)]));
    }
    while sum > 0xffff {
        sum = (sum & 0xffff) + (sum >> 16);
    }
    !(sum as u16)
}

/// For packets made by tcp_packet(): both checksums add up
fn checksums_valid(packet: &[u8]) -> bool {
    internet_checksum(&packet[..20], 0) == 0 && internet_checksum(&packet[20..], pseudo_header_sum(packet)) == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reflect_turns_the_packet_around_and_keeps_the_checksums() {
        let mut packet = tcp_packet([10, 7, 1, 1], 50000, LOOPBACK_ADDRESS, PAIRING_PORT, SYN);
        let reflected = reflect(&mut packet).unwrap();
        assert_eq!(packet[12..16], LOOPBACK_ADDRESS);
        assert_eq!(packet[16..20], [10, 7, 1, 1]);
        assert!(checksums_valid(&packet));
        assert_eq!(reflected, Reflected { length: 40, tcp: Some((50000, PAIRING_PORT, SYN)) });
    }

    #[test]
    fn reflect_leaves_other_packets_alone() {
        let mut other = tcp_packet([10, 7, 1, 1], 50000, [10, 7, 0, 2], PAIRING_PORT, SYN);
        let copy = other.clone();
        assert_eq!(reflect(&mut other), None);
        assert_eq!(other, copy);
        let mut ipv6 = vec![0x60; 40];
        assert_eq!(reflect(&mut ipv6), None);
        assert_eq!(reflect(&mut [0x45; 10]), None);
    }

    #[test]
    fn reflect_reads_no_ports_from_later_fragments() {
        let mut packet = tcp_packet([10, 7, 1, 1], 50000, LOOPBACK_ADDRESS, PAIRING_PORT, SYN);
        packet[6..8].copy_from_slice(&0x0010u16.to_be_bytes());
        assert_eq!(reflect(&mut packet).unwrap().tcp, None);
    }

    fn seen(source: u16, destination: u16, flags: u8) -> Reflected {
        Reflected { length: 40, tcp: Some((source, destination, flags)) }
    }

    #[test]
    fn diagnostics_follow_altstores_connections() {
        let start = Instant::now();
        let mut diagnostics = Diagnostics::new();
        assert_eq!(diagnostics.saw(seen(50000, PAIRING_PORT, SYN), start), None);
        assert_eq!(diagnostics.saw(seen(PAIRING_PORT, 50000, SYN | ACK), start), Some(Answer::Answered));
        // The same answer again isn't logged again soon
        diagnostics.saw(seen(50001, PAIRING_PORT, SYN), start);
        assert_eq!(diagnostics.saw(seen(PAIRING_PORT, 50001, SYN | ACK), start), None);
        // A different one is
        diagnostics.saw(seen(50002, PAIRING_PORT, SYN), start);
        assert_eq!(diagnostics.saw(seen(PAIRING_PORT, 50002, RST | ACK), start), Some(Answer::Refused));
        diagnostics.saw(seen(50003, PAIRING_PORT, SYN), start);
        assert_eq!(diagnostics.expire(start + Duration::from_secs(1)), None);
        assert_eq!(diagnostics.expire(start + ANSWER_TIMEOUT), Some(Answer::Silent));
        assert!(diagnostics.pending.is_empty());
        // Packets of an open connection settle nothing
        assert_eq!(diagnostics.saw(seen(PAIRING_PORT, 50000, ACK), start), None);
    }

    #[test]
    fn traffic_is_summed_up_once_a_minute() {
        let start = Instant::now();
        let mut diagnostics = Diagnostics::new();
        diagnostics.traffic_since = start;
        diagnostics.saw(Reflected { length: 1_500_000, tcp: None }, start);
        assert_eq!(diagnostics.traffic(start + Duration::from_secs(10)), None);
        let summary = diagnostics.traffic(start + TRAFFIC_LOG_INTERVAL).unwrap();
        assert!(summary.contains("1 packets (1.5 MB)"), "{summary}");
        assert_eq!(diagnostics.traffic(start + TRAFFIC_LOG_INTERVAL * 2), None);
    }

    fn temporary_path(name: &str) -> std::path::PathBuf {
        std::env::temp_dir().join(format!("altserver-loopback-test-{}-{name}", std::process::id()))
    }

    #[test]
    fn state_is_saved_privately_and_read_back() {
        use std::os::unix::fs::PermissionsExt;
        let path = temporary_path("state");
        let _ = fs::remove_file(&path);
        assert_eq!(State::load(&path).unwrap(), None);
        let mut state = State::load_or_create(&path).unwrap();
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(state.port, DEFAULT_PORT);
        assert_ne!(state.server_key, state.phone_key);
        state.endpoint = Some("192.168.1.50:51820".into());
        state.save(&path).unwrap();
        assert_eq!(State::load_or_create(&path).unwrap(), state);
        fs::remove_file(&path).unwrap();
    }

    #[test]
    fn broken_state_files_are_reported() {
        let path = temporary_path("broken");
        fs::write(&path, "ServerPrivateKey = nope\n").unwrap();
        assert!(State::load(&path).unwrap_err().contains("ServerPrivateKey"));
        fs::remove_file(&path).unwrap();
    }

    #[test]
    fn the_phone_config_only_routes_the_loopback_address() {
        let state = State::new().unwrap();
        let config = state.phone_config("192.168.1.50:51820");
        assert!(config.contains(&format!("PrivateKey = {}", BASE64.encode(state.phone_key))));
        assert!(config.contains(&format!("PublicKey = {}", BASE64.encode(public_key(&state.server_key)))));
        assert!(config.contains("Address = 10.7.1.1/32\n"));
        assert!(config.contains("AllowedIPs = 10.7.0.1/32\n"));
        assert!(config.contains("Endpoint = 192.168.1.50:51820\n"));
        assert!(!config.contains("DNS"));
    }

    #[test]
    fn endpoints_get_this_computers_port_when_they_have_none() {
        assert_eq!(normalize_endpoint("192.168.1.50", 51820).unwrap(), "192.168.1.50:51820");
        assert_eq!(normalize_endpoint(" home.example.net:4500 ", 51820).unwrap(), "home.example.net:4500");
        assert_eq!(normalize_endpoint("fd00::5", 51820).unwrap(), "[fd00::5]:51820");
        assert_eq!(normalize_endpoint("[fd00::5]:7", 51820).unwrap(), "[fd00::5]:7");
        for bad in ["", "a b", "host:", "host:0", "host:99999", "http://x", "a:b:c"] {
            assert!(normalize_endpoint(bad, 51820).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_qr_code_has_two_modules_per_line() {
        let state = State::new().unwrap();
        let config = state.phone_config("192.168.100.200:51820");
        let code = QrCode::with_error_correction_level(config.as_bytes(), EcLevel::L).unwrap();
        let rendered = render_qr(&config).unwrap();
        assert_eq!(rendered.lines().count(), (code.width() + 4).div_ceil(2));
        assert!(rendered.lines().all(|line| line.ends_with("\x1b[0m")));
    }

    #[test]
    fn listens_on_ipv4_and_ipv6_and_shows_ipv4_plainly() {
        let socket = listen(0).unwrap();
        let port = socket.local_addr().unwrap().port();
        let client = UdpSocket::bind("127.0.0.1:0").unwrap();
        client.send_to(b"hi", ("127.0.0.1", port)).unwrap();
        let mut buffer = [0u8; 8];
        socket.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let (length, from) = socket.recv_from(&mut buffer).unwrap();
        assert_eq!(&buffer[..length], b"hi");
        assert_eq!(display(from), client.local_addr().unwrap().to_string());
        assert_eq!(display("[fd00::5]:7".parse().unwrap()), "[fd00::5]:7");
    }

    #[test]
    fn self_test_passes() {
        self_test().unwrap();
    }

    #[test]
    fn a_phone_with_other_keys_gets_no_answer() {
        let server_key = new_private_key().unwrap();
        let stranger = new_private_key().unwrap();
        let server = UdpSocket::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let thread = {
            let stop = Arc::clone(&stop);
            let mut loopback = Loopback::new(server_key, public_key(&new_private_key().unwrap()));
            std::thread::spawn(move || loopback.run(&server, &stop))
        };
        let error = run_phone(stranger, public_key(&server_key), address).unwrap_err();
        stop.store(true, Ordering::Relaxed);
        thread.join().unwrap().unwrap();
        assert!(error.contains("no packet came back"), "{error}");
    }
}
