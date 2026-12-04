# ADR 0002: Protective DNS Integration (Cloudflare for Families, Quad9, AdGuard DNS)

- **Status:** Proposed (Future TODO)
- **Date:** 2026-12-04
- **Scope:** `apps/child-windows`, `apps/child-android`, `apps/web`, `services/server`
- **Related docs:** [ARCHITECTURE.md](../ARCHITECTURE.md), [SETUP.md](../SETUP.md)

## Context

Currently, SproutShield blocks specific parent-entered domains via:
- Windows: `HostsFileWebBlocker` (`C:\Windows\System32\drivers\etc\hosts`)
- Android: Accessibility browser address-bar blocking (`SproutAccessibilityService`)

While effective for explicitly blocked sites (e.g., `bbc.co.uk`), parents and carers of elderly family members also benefit from **automatic network-level blocking** of known phishing, malware, scam, and (for children) adult domains—without having to maintain a manual blocklist.

Free, privacy-respecting public DNS resolvers already maintain continuously updated threat/family blocklists:

| Provider | Malware & Phishing Only (Elder / General) | Malware + Adult Content (Child) | Private DNS (DoT) Hostname |
| --- | --- | --- | --- |
| **Cloudflare for Families** | `1.1.1.2` / `1.0.0.2` | `1.1.1.3` / `1.0.0.3` | `security.cloudflare-dns.com` / `family.cloudflare-dns.com` |
| **Quad9** | `9.9.9.9` / `149.112.112.112` | — | `dns.quad9.net` |
| **AdGuard DNS** | `94.140.14.14` | `94.140.14.15` | `dns.adguard-dns.com` / `family.adguard-dns.com` |

## Platform Trade-Offs

### Windows (`apps/child-windows`)
- The `SproutShieldChild` service runs as `LocalSystem`, so it already has the privileges required to configure DNS servers on active network adapters (and enable DNS-over-HTTPS on Windows 11).
- Note: Modern browsers with built-in **Secure DNS (DoH)** enabled can bypass OS DNS unless browser DoH is disabled or aligned.

### Android (`apps/child-android`)
- Android 9+ has native **Private DNS (DNS-over-TLS)** in system settings (`Settings -> Network & internet -> Private DNS`), which works across Wi-Fi and mobile data with zero battery overhead.
- Standard apps cannot modify system Private DNS programmatically (requires manual setup or Device Owner).
- Alternatively, `SproutVpnService` can run as a local on-device DNS-filtering VPN forwarding queries to the chosen upstream resolver (`1.1.1.2`, `1.1.1.3`, `9.9.9.9`) while also blocking parent-configured custom domains.

## Proposed Design

Add an optional `dns_profile` setting to device policies (`off` | `malware` | `family` | `quad9` | `adguard_family`):
1. **Parent dashboard (`Policy` page):** Dropdown to select the protective DNS profile per device, plus a concise setup guide for Android Private DNS / home routers.
2. **Windows Service:** Apply the selected DNS servers to active interfaces (and restore DHCP DNS cleanly when set back to `off` or uninstalled).
3. **Android App:** Surface the recommended Private DNS hostname in Parent Controls, with optional future `SproutVpnService` local DNS forwarding.

## Future Implementation TODOs

- [ ] Add `dns_profile: str = "off"` to `Policy` / `MlSettings` schema in `services/server` and `apps/web`.
- [ ] Add a `ProtectiveDnsEnforcer` in `SproutShield.ChildWindows.Core.Enforcement` with clean rollback to DHCP DNS on `off` / uninstall.
- [ ] Add Private DNS setup guidance card to Android `HomeScreen` parent controls.
- [ ] Evaluate implementing local UDP/DoH DNS forwarding in `SproutVpnService` for non-browser / in-app WebView protection on Android.
