# Apple sign-in investigation

## Summary

This project previously encountered Apple account sign-in failures while using AltStore Classic on Linux. The investigation identified an incompatibility in the Apple client identity used by AltStore Classic's embedded AltSign GrandSlam authentication flow.

The corrective change supplies the Xcode client identity consistently across the relevant authentication request headers. It was merged in [PR #23](https://github.com/IStoleThis/Testing/pull/23).

The patched IPA was built by the repository's GitHub Actions workflow. Device-level validation confirmed that the patched IPA updated an existing AltStore installation, allowed Apple sign-in, and completed an app sideload. This confirmed that the original `-20970` failure was resolved for the tested setup.

## What changed

The patched AltStore build identifies the GrandSlam client as Xcode using the corresponding client name and bundle identifier in the authentication request headers. The goal is consistency across the sign-in and two-factor authentication requests.

The patch does not bypass Apple authentication, remove two-factor authentication, or provide access to an account. Users still authenticate directly with Apple using their own credentials and verification method.

## Distribution

The build workflow validates and packages the patched AltStore IPA. After a successful build on the configured development branch, it publishes the asset under the stable prerelease tag `altstore-patched`.

From the Linux script, the `i` option downloads that published asset and verifies the archive and AltStore bundle identifier before installation. The `f` option remains available for installing a user-supplied IPA.

Only use builds produced by a workflow you trust. Review the workflow source and release history before installing community-built software.

## Troubleshooting by symptom

These errors should not be treated as interchangeable:

| Symptom | What it indicates | First checks |
|---|---|---|
| `-20970` | The original sign-in failure addressed by the client-identity patch. | Confirm that the patched AltStore build is installed and that the IPA came from a successful build. |
| HTTP 503 | A server returned an unavailable or unsuccessful response. The message alone does not identify which component caused it. | Record whether it came from an Anisette provider or Apple's authentication endpoint; retry later if it appears transient. |
| `-29004` | "Possible environment mismatch": Apple refuses the anisette identity (the machine record Apple issued when the anisette data was set up), not the account. Since 22 December 2026 it refuses most identities set up without a serial number. | Installing from the script replaces the identity by itself and signs in again. After the error on the phone, choose `a` in the script, then try again. With Remote AltServer, choose another Remote AltServer so AltStore sets up a new identity. |
| Anisette connection error | AltStore could not obtain the required Anisette response from the selected provider. | Check provider availability and network connectivity. |

A successful normal Wi-Fi refresh does not prove that Remote AltServer is configured correctly. Remote AltServer is an optional, separate path. If ordinary Wi-Fi refresh works but Remote AltServer fails, disable **Prefer Remote AltServer** until that separate path is diagnosed.

## Safe diagnostics

When reporting a sign-in problem, include:

- AltStore version and whether it is the patched build.
- Linux distribution and CPU architecture.
- The exact error code/message and the stage where it appears.
- Whether USB, normal Wi-Fi, or Remote AltServer was selected.
- Whether the same operation works with Remote AltServer disabled.

Before sharing logs, remove or redact:

- Apple ID email addresses, passwords, and verification codes.
- Anisette data, provisioning records, cookies, and authorization headers.
- Device identifiers, serial numbers, UDIDs, and pairing records.
- Public IP addresses, private network details, VPN keys, and configuration files.
- Personal file paths and usernames.

Never attach the full Anisette state file, WireGuard configuration, pairing records, or an unredacted log bundle to a public issue.

## Scope and limitations

The successful test confirms the original `-20970` issue was fixed for the tested AltStore build and setup. It does not guarantee that every Anisette provider, Remote AltServer, network, Apple account, or future Apple server change will behave identically. New errors should be investigated at the component and request stage where they occur rather than assuming the original issue has returned.
