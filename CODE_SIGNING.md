# SproutShield Release Integrity & Code Signing Policy

## Current Status

- **Android (`sproutshield-android.apk`, `sproutshield-android.aab`):** Release-signed in CI for direct installation, in-app updates, and Google Play distribution.
- **Windows (`SproutShield.ChildWindows.Service.exe`, `SproutShield.ChildWindows.Tray.exe`, `SproutShield.ChildWindows.Core.dll`, `sproutshield-child-agent-*-setup.exe`):** Currently **unsigned** (no Authenticode certificate yet) while the project grows toward commercial or foundation-backed code signing.

## Windows SmartScreen

Because the Windows binaries and Inno Setup installer are not yet Authenticode-signed, Windows Defender SmartScreen may display *"Windows protected your PC"* when you run the installer.

To proceed after verifying your download:
1. Click **More info**.
2. Click **Run anyway**.

## How to Verify Releases

Every official release published from `https://github.com/sproutshield/sproutshield` includes both SHA-256 checksums and cryptographic GitHub Build Provenance Attestations.

### 1. SHA-256 Checksums (`SHA256SUMS.txt`)

Download `SHA256SUMS.txt` alongside your release file and compare the hash:

```powershell
# PowerShell (Windows)
Get-FileHash sproutshield-child-agent-*.exe -Algorithm SHA256
```

```bash
# Linux / macOS
sha256sum -c SHA256SUMS.txt --ignore-missing
```

### 2. GitHub Build Provenance Attestation

Using the [GitHub CLI](https://cli.github.com/), you can cryptographically verify that a downloaded artifact was built directly by GitHub Actions from this repository:

```bash
gh attestation verify <downloaded-file> -R sproutshield/sproutshield
```

## Build & Release Process

- **Automated CI only:** Official release artifacts are built exclusively in GitHub Actions (`.github/workflows/windows.yml`, `.github/workflows/android.yml`, and `.github/workflows/release.yml`) from commits on `main` or tagged releases.
- **No local releases:** Binaries compiled on developer workstations are never published as official releases.

## Maintainers

All project maintainers are required to use Multi-Factor Authentication (MFA) on GitHub:

- **Maintainers & Reviewers:** `@jodendaal` (external pull requests require maintainer review before merge)

## Related Policies

- [Privacy & Network Communication Policy](./PRIVACY.md)
- [Security Policy](./SECURITY.md)
