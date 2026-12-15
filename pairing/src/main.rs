//! altserver-pairing <UDID> <host name>
//!
//! Pairs this computer with an iPhone or iPad plugged in over USB using remote pairing (iOS 17+), the way AltServer
//! on macOS does when AltStore's Remote AltServer setup sends a PairingFileRequest, and prints the pairing file
//! (an XML plist with the host's keys) to standard output. AltServer-Linux sends it back to AltStore.
//!
//! The phone shows a Trust prompt. Only an error message goes to standard error, which AltServer shows in AltStore;
//! the exit code is 0 only when a pairing file was printed.

use std::io::Write;
use std::process::ExitCode;
use std::time::Duration;

use idevice::{
    IdeviceError, IdeviceService, RemoteXpcClient,
    core_device_proxy::CoreDeviceProxy,
    remote_pairing::{RemotePairingClient, RpPairingFile},
    rsd::RsdHandshake,
    usbmuxd::{Connection, UsbmuxdAddr, UsbmuxdConnection},
};

/// Long enough to unlock the phone and tap Trust.
const PAIRING_TIMEOUT: Duration = Duration::from_secs(180);

const TUNNEL_SERVICE: &str = "com.apple.internal.dt.coredevice.untrusted.tunnelservice";

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 2 && args[1] == "--version" {
        println!("altserver-pairing {}", env!("CARGO_PKG_VERSION"));
        return ExitCode::SUCCESS;
    }
    if args.len() != 3 {
        eprintln!("Usage: altserver-pairing <UDID> <host name>");
        return ExitCode::from(2);
    }
    let (udid, host_name) = (&args[1], &args[2]);

    match tokio::time::timeout(PAIRING_TIMEOUT, pair(udid, host_name)).await {
        Ok(Ok(pairing_file)) => {
            let mut stdout = std::io::stdout().lock();
            if let Err(error) = stdout.write_all(&pairing_file).and_then(|_| stdout.flush()) {
                eprintln!("Couldn't write the pairing file: {error}");
                return ExitCode::FAILURE;
            }
            ExitCode::SUCCESS
        }
        Ok(Err(message)) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
        Err(_) => {
            eprintln!(
                "The phone didn't finish pairing within {} seconds. Unlock it, tap Trust when it asks, and try again.",
                PAIRING_TIMEOUT.as_secs()
            );
            ExitCode::FAILURE
        }
    }
}

async fn pair(udid: &str, host_name: &str) -> Result<Vec<u8>, String> {
    // usbmuxd, not USBMUXD_SOCKET_ADDRESS: in Wi-Fi mode AltServer points that at netmuxd, which has no USB phones
    let mut muxer = UsbmuxdConnection::default()
        .await
        .map_err(|e| format!("Couldn't connect to usbmuxd, which handles phones plugged in over USB ({e}). Plug the phone in and try again."))?;
    let device = muxer
        .get_devices()
        .await
        .map_err(|e| format!("usbmuxd didn't list the connected phones ({e})."))?
        .into_iter()
        .find(|device| device.udid == udid && matches!(device.connection_type, Connection::Usb))
        .ok_or_else(|| "This phone isn't connected over USB. Plug it in, unlock it, and try again.".to_string())?;
    let provider = device.to_provider(UsbmuxdAddr::default(), "altserver-pairing");

    let proxy = CoreDeviceProxy::connect(&provider).await.map_err(|e| {
        format!("Couldn't open the CoreDevice tunnel over USB ({}). Remote pairing needs iOS 17 or later and a phone that trusts this computer: unlock it and try again.", describe(&e))
    })?;
    let rsd_port = proxy.tunnel_info().server_rsd_port;
    let mut adapter = proxy
        .create_software_tunnel()
        .map_err(|e| format!("Couldn't start the tunnel ({e})."))?
        .to_async_handle();

    let rsd_stream = adapter
        .connect(rsd_port)
        .await
        .map_err(|e| format!("Couldn't reach the phone's service list through the tunnel ({e})."))?;
    let handshake = RsdHandshake::new(rsd_stream)
        .await
        .map_err(|e| format!("The phone's service list didn't answer ({}).", describe(&e)))?;
    let service = handshake
        .services
        .get(TUNNEL_SERVICE)
        .ok_or_else(|| format!("The phone doesn't offer {TUNNEL_SERVICE}."))?;

    let service_stream = adapter
        .connect(service.port)
        .await
        .map_err(|e| format!("Couldn't reach the phone's pairing service ({e})."))?;
    let mut xpc = RemoteXpcClient::new(service_stream)
        .await
        .map_err(|e| format!("The phone's pairing service didn't answer ({}).", describe(&e)))?;
    xpc.do_handshake()
        .await
        .map_err(|e| format!("The phone's pairing service didn't answer ({}).", describe(&e)))?;
    let _ = xpc.recv_root().await;

    let mut pairing_file = RpPairingFile::generate(host_name);
    let mut client = RemotePairingClient::new(xpc, host_name);
    // iPhones and iPads don't show a PIN; idevice uses 000000 for them too
    client
        .connect(&mut pairing_file, async || "000000".to_string())
        .await
        .map_err(|e| format!("Pairing failed ({}). Make sure the phone is unlocked, then tap Trust when it asks.", describe(&e)))?;

    Ok(pairing_file.to_bytes())
}

fn describe(error: &IdeviceError) -> String {
    let text = error.to_string();
    if text.is_empty() { format!("{error:?}") } else { text }
}
