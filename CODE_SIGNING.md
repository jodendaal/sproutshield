# SproutShield Code Signing Policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

Because the code signing certificate is issued to the **SignPath Foundation**, Windows Authenticode and SmartScreen will display **SignPath Foundation** as the verified publisher.

## Signed Artifacts

Only official Windows release artifacts built automatically from `https://github.com/sproutshield/sproutshield` are covered by this policy:

- `SproutShield.ChildWindows.Service.exe`
- `SproutShield.ChildWindows.Tray.exe`
- `SproutShield.ChildWindows.Core.dll`
- `sproutshield-child-agent-*-setup.exe` (Inno Setup installer)

## Build & Signing Process

- **Automated CI only:** Binaries and installers are built exclusively in GitHub Actions (`.github/workflows/windows.yml` and `.github/workflows/release.yml`) from commits on `main` or tagged releases.
- **No local signing:** Binaries compiled on developer workstations are never signed with the SignPath Foundation certificate.
- **Verification & approval:** Signing requests are bound to the CI build provenance and reviewed by an authorized maintainer before signature approval.

## Team Roles

All project maintainers and approvers are required to use Multi-Factor Authentication (MFA) on both GitHub and SignPath:

- **Committers & Reviewers:** `@jodendaal` (external pull requests require maintainer review before merge)
- **Approvers:** `@jodendaal`

## Related Policies

- [Privacy & Network Communication Policy](./PRIVACY.md)
- [Security Policy](./SECURITY.md)
