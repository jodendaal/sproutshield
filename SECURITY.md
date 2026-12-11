# Security policy

SproutShield protects children online, so we take security seriously.

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.2.x   | Supported |
| < 0.2.0 | Not supported |

## Reporting a vulnerability

Please do **not** open a public issue for security problems.

Instead, report privately via [GitHub Security Advisories](https://github.com/sproutshield/sproutshield/security/advisories/new).

We will:
1. Acknowledge the report within 72 hours.
2. Investigate and share a fix timeline.
3. Credit the reporter (with permission) in the release notes.

## Security practices for self-hosters

- Change the default `JWT_SECRET` and `ADMIN_PASSWORD` before exposing the server to the internet.
- Keep Docker images and dependencies up to date.
- Run behind HTTPS; use a reverse proxy or Cloudflare Tunnel.
- Place the `docker-compose.override.yml` in `.gitignore` and never commit secrets.
- Review the branch protection and CI checks before merging external contributions.

## Threat model

SproutShield assumes a trusted parent or carer manages the server. Protected devices are treated as partially untrusted:

- **On-device key storage & Proof-of-Possession:**
  - **Android** stores credentials in `EncryptedSharedPreferences` (AES-256-GCM `MasterKey`) and generates a hardware-backed ECDSA P-256 keypair in `AndroidKeyStore`.
  - **Windows** encrypts stored credentials and its ECDSA P-256 keypair at rest with Windows DPAPI (`LocalMachine` scope, shared between the LocalSystem service and tray app).
  - **Server** authenticates device API requests with per-request `X-Device-Proof` ECDSA P-256 Proof-of-Possession signatures verified with timestamp skew checks and nonce replay protection.
- **Tamper detection & resistance:**
  - **Android** emits `tamper` alerts when Device Admin (uninstall protection), the Accessibility Service, or the Web Shield VPN is disabled, and reports protection health in device check-ins.
  - **Windows** runs a LocalSystem service and Scheduled Task watchdog that automatically restarts the tray app if closed or killed.
- **Future hardening:**
  - Optional pairing-time (TOFU) TLS certificate pinning for self-hosted servers (standard OS TLS verification is used today) and server-side tamper alerts on Windows.
