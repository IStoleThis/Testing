# Security Policy

## Supported versions

Security reports should identify the affected commit or release. The latest version on the default branch is the primary development target.

## Reporting a vulnerability

Please do not publish credentials, exploit details, private keys, pairing records, or unredacted logs in a public issue.

Use GitHub's private vulnerability reporting feature for this repository if it is enabled. Otherwise, contact the repository maintainer through a private channel listed on their GitHub profile and include:

- A concise description of the issue.
- The affected commit or release.
- Steps to reproduce that do not expose real accounts or private data.
- The impact and any suggested mitigation.

Please allow time for the maintainer to investigate and prepare a fix before public disclosure.

## Sensitive information

Never include Apple IDs, passwords, verification codes, Anisette provisioning data, authorization headers, device identifiers, pairing records, WireGuard private keys, or unredacted diagnostic logs in a public report.

If you believe a credential or private key has been exposed, revoke or rotate it immediately. Removing it from the latest commit does not remove it from Git history or copies already made by others.
