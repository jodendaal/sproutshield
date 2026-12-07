# Architecture & UX Proposal: Zero-Friction Website Blocking, DNS & VPN Filtering

- **Status:** Exploratory Proposal (Awaiting Approval)
- **Date:** 2026-12-07
- **Branch:** `explore/website-blocking-dns-vpn`
- **Scope:** `apps/child-android`, `apps/child-windows`, `services/server`, `apps/web`
- **Supersedes / Expands:** [ADR 0002: Protective DNS Integration](./adr/0002-protective-dns-integration.md)
- **Related Docs:** [ARCHITECTURE.md](./ARCHITECTURE.md), [SPEC.md](../SPEC.md), [ADR 0004: Client Auto-Updates](./adr/0004-client-auto-updates.md)

---

## 1. Executive Summary

SproutShield already has solid foundations for app blocking, screen-time tracking, on-device Lighthouse Keeper risk detection, SHA-256 verified auto-updates, and family member roles (`child`, `teen`, `elder`). However, **website filtering is currently incomplete and requires manual configuration**:

- **Android** relies solely on an `AccessibilityService` scraping URL bars from 6 hardcoded browsers, while `SproutVpnService` is an empty 22-line stub and synced policies are stored only in memory.
- **Windows** relies solely on `HostsFileWebBlocker` (`%SystemRoot%\System32\drivers\etc\hosts`), which has no wildcard support, no categories, no SafeSearch, and is trivially bypassed by browser DNS-over-HTTPS (DoH).
- **Server & Web** only expose a manual domain-by-domain text box, with empty defaults after pairing and no protection health telemetry.

This proposal designs a **nearly automatic, low-friction web protection architecture** optimized for non-technical parents (*"install the app and it configures everything"*):

1. **Role-aware zero-config defaults:** The moment a device pairs (assigned to a `child`, `teen`, or `elder`), the server attaches sensible defaults (Family/Malware protection, SafeSearch, and DoH bypass prevention) so filtering works immediately with zero rule entry.
2. **Hybrid filtering engine (Local Rules + Protective DoH Upstream):** Fast on-device rules (explicit `allow` overrides, wildcard domain blocks, compact category packs like social/gaming/streaming, SafeSearch CNAME/VIP rewrites, and DoH canary suppression) layered in front of encrypted upstream protective DoH (`family.cloudflare-dns.com`, `security.cloudflare-dns.com`, `dns.quad9.net`, `family.adguard-dns.com`), without TLS MITM or custom root CA certificates.
3. **Android (`SproutVpnService` + `SproutAccessibilityService`):** Dual-stack local DNS-filtering `VpnService` (virtual DNS routes + public DoH/DoT IP blackhole routes + `LinkProperties.isPrivateDnsActive()` detection) paired with a 1-tap guided Protection Checklist immediately after QR/deep-link pairing.
4. **Windows (`LocalSystem` Service + Admin Installer):** In-process loopback DNS proxy (`127.0.0.1:53` / `[::1]:53`) + global Windows NRPT rule (`.` -> `127.0.0.1`) + dynamic WFP (`FWPM_SESSION_FLAG_DYNAMIC`) anti-bypass filters + automated browser DoH-disable policies (`HKLM` + Firefox `policies.json`) — **zero extra OS settings prompts for parents**.

---

## 2. Current Codebase Audit (Strengths & Gaps)

### 2.1 Android (`apps/child-android`)

| Area | Current State in Codebase | Strengths | Gaps / Failure Modes |
| --- | --- | --- | --- |
| **VPN Service** | `SproutVpnService.kt` is a 22-line `// TODO` stub. `AndroidManifest.xml` declares `BIND_VPN_SERVICE` and `<service ... android:exported="false">`. | Manifest permission & service registration skeleton already exist; `minSdk = 28` (Android 9+) and `targetSdk = 35` (Android 15). | No TUN setup, no DNS packet loop, no IPv6 handling, no `FOREGROUND_SERVICE_SPECIAL_USE` / `foregroundServiceType="specialUse"` required for Android 14/15 `startForeground()`. |
| **Browser Web Blocking** | `SproutAccessibilityService.kt` + `ScreenTextAnalyzer.kt` read URL bars for 6 browsers (`BROWSER_PACKAGES`: Chrome, Brave, Firefox, Edge, Opera, Samsung Internet) and call `Policy.isDomainBlocked(domain)`. | Works for exact + subdomain matching on those 6 browsers; shows a friendly blocked banner in `MainActivity`; logs `web_blocked` alerts. | Misses in-app WebViews, Chrome Custom Tabs/unlisted browsers, non-browser apps, embedded links; fragile to browser view-ID renames; no SafeSearch or category blocking. |
| **Policy Persistence** | `PolicyCache.kt` holds `MutableStateFlow(Policy(version = 0))` in RAM only. `BootReceiver` schedules `SproutWorker` (1-min initial delay + requires `NetworkType.CONNECTED`). | Clean reactive `StateFlow` model and unit-tested `Policy.isDomainBlocked()` logic (`PolicyTest.kt`). | **Fails open on reboot or offline start:** `PolicyCache` resets to empty (`version = 0`) until `SproutWorker` reaches the backend. |
| **Tamper & PIN** | `SproutAccessibilityService` detects `onUnbind` + `SproutWorker.checkAccessibilityTamper()`. `SecureStorage.kt` + `HomeScreen.kt` implement optional Parent PIN. `AdminReceiver.kt` has `// TODO` stubs. | Parent PIN hashing & tamper alerts for Accessibility already work. | Parent PIN is unset by default; `AdminReceiver` sends no alerts; no `VpnService.onRevoke()` tamper handling; no protection-status telemetry sent to server. |
| **Onboarding UX** | `PairingScreen.kt` requires typing Server URL (`BuildConfig.DEFAULT_BASE_URL` = `http://10.0.2.2:8000`) + 6-char code. `MainActivity.kt` only requests Location + Notifications post-pairing. | Clean Compose UI and APK self-updater (`AppUpdater.kt` + `AppUpdateReceiver.kt`). | Accessibility and Usage Access buttons are hidden inside `Parent Settings` on `HomeScreen.kt`; no VPN activation prompt; sideloaded APKs hit Android 13+ "Restricted settings" with no guidance. |

### 2.2 Windows (`apps/child-windows`)

| Area | Current State in Codebase | Strengths | Gaps / Failure Modes |
| --- | --- | --- | --- |
| **Service & Installer** | `SproutShieldChild` runs as **`LocalSystem`** (`sc create ... start= auto`, `sc failure ... restart/5000/...`) via Inno Setup (`PrivilegesRequired=admin` in `sproutshield-child-windows.iss`). `AgentWorker.cs` runs every 5s. | Already has full machine-level privileges (`LocalSystem`), crash recovery, `TrayWatchdog` (1-min scheduled task), and SHA-256 verified silent auto-updates (`WindowsAutoUpdater.cs`). | `appsettings.json` and `TraySettingsStore.cs` default to `http://localhost:8000`; pairing still requires typing URL + code in Tray UI. |
| **Web Blocker** | `HostsFileWebBlocker.cs` (`IWebBlocker`) writes `127.0.0.1` and `::1` lines for `host` and `www.host` to `%SystemRoot%\System32\drivers\etc\hosts`. | Clean `IWebBlocker` interface already wired into `Program.cs` & `AgentWorker.cs`; marker-based atomic replace. | **No wildcard subdomain blocking** (`hosts` cannot express `*.example.com`); **bypassed by browser DoH** (Chrome/Edge/Firefox); no SafeSearch; no category filtering; re-evaluates/reads hosts every 5s; silent `ERR_CONNECTION_REFUSED` with no user explanation. |
| **Tamper & PIN** | `TraySettingsStore.cs` stores SHA-256 Parent PIN hash in `%PROGRAMDATA%\SproutShield\child-windows\settings.json`. | Protects Tray Exit, Settings, and Debug Log when configured; shared across Windows accounts via `%PROGRAMDATA%`. | Parent PIN is optional and not prompted during initial pairing; standard `hosts` file changes don't survive browser DoH. |

### 2.3 Server & Web Dashboard (`services/server`, `apps/web`)

| Area | Current State in Codebase | Strengths | Gaps / Failure Modes |
| --- | --- | --- | --- |
| **Policy Schema** | `Policy` (`models.py`, `schemas.py`, `devices.py`) stores `version`, `rules`, `app_rules`, `web_rules`, `time_rules`, `location_rules`, `ml_settings`. | Additive JSON columns + Pydantic validation make schema evolution backward-compatible with older clients. | No `web_filtering` / `dns_profile` / `categories` / `safesearch` fields. **Minor bug in `devices.py`:** `_derive_typed_rules()` is appended to `policy.web_rules` on `PUT` (line 280) and appended *again* on `GET` (lines 198, 234), duplicating derived rules. |
| **Family Roles** | `families.py` and `family/page.tsx` already distinguish `child`, `teen`, and `elder` members. | Ideal hook for automatic protection presets upon pairing or assignment. | Newly paired devices start with an empty policy (`version = 1`, no web rules, no protective DNS). |
| **Parent Dashboard** | `policy/page.tsx` has a domain text box (`addWebBlock`); `devices/page.tsx` lists online status, version, and location. | Simple, responsive UI; pairing modal already supports assigning a device to a `child`/`teen`/`elder`. | No category switches, no SafeSearch toggle, no `allow` exception list, no QR code / deep-link pairing, no device protection health badges (`Web Shield Active`, `Private DNS Conflict`, etc.). |

---

## 3. Core Filtering Strategy: Upstream DNS vs On-Device Lists vs Hybrid

Before picking platform mechanisms, SproutShield must decide **where domain classification happens**:

| Approach | How It Works | Pros | Cons |
| --- | --- | --- | --- |
| **A. Pure Upstream Protective DNS** *(ADR 0002 baseline)* | Forward all DNS queries to Cloudflare for Families (`1.1.1.3` / `1.1.1.2`), Quad9 (`9.9.9.9`), or AdGuard Family (`family.adguard-dns.com`). | Zero list maintenance; real-time phishing/malware/adult coverage across millions of domains; tiny device footprint. | **Coarse presets only** — cannot block Social/Gaming/Streaming or apply schedules; **parent `allow` exceptions cannot override an upstream block**; zero visibility into *which* domains triggered a block (no `web_blocked` alerts). |
| **B. Pure Server-Synced Blocklists** | Server compiles huge category feeds (HaGeZi/OISD/StevenBlack) into delta bloom/trie files synced to child devices; device forwards allowed queries to ISP/plain DoH. | 100% local decision visibility; granular categories; works offline; per-domain `allow`/`block` overrides. | Large storage/RAM/sync burden (adult+malware lists can exceed 300k–1M domains); SproutShield server/CDN must mirror and rebuild feeds daily; lags behind real-time zero-day phishing feeds. |
| **C. Hybrid Local Rule Engine + Protective DoH Upstream *(Recommended)*** | **Evaluate compact local rules first**, then forward remaining queries over **encrypted DoH** to the chosen protective upstream (or clean non-filtering DoH for explicitly `allow`-listed domains). | **Best of both worlds:** zero large-feed infra for adult/malware tail, yet full support for custom `block` + `allow` overrides, granular `social`/`gaming`/`streaming`/`gambling`/`ai` packs, SafeSearch rewrites, schedules, and parent alerts. | Slightly more DNS proxy logic (must split upstream between protective DoH and clean DoH for parent-allowed exceptions, plus local/captive-portal bypass). |

### Recommended Hybrid DNS Evaluation Order

Every DNS query intercepted by the Android VPN proxy or Windows local DNS proxy evaluates in strict priority order:

1. **Local / Private / Captive-Portal Passthrough:**
   - Unqualified hostnames, `.local`, `.lan`, `.home.arpa`, `.internal`, `in-addr.arpa`, `ip6.arpa`, and OS captive-portal probes (`connectivitycheck.gstatic.com`, `clients3.google.com`, `msftconnecttest.com`, `captive.apple.com`) bypass upstream protective DoH and resolve via the active network's DHCP DNS (with a short-circuit offline fallback) so hotel, school, and airport Wi-Fi logins **never break**.
2. **DoH Canary & Bootstrap Suppression:**
   - When DoH bypass protection is enabled, return `NXDOMAIN` for browser DoH canary domains (`use-application-dns.net`, `mask.icloud.com`, `mask-h2.icloud.com`) and public DoH bootstrap domains (`dns.google`, `cloudflare-dns.com`, `mozilla.cloudflare-dns.com`, `dns.quad9.net`, `dns.adguard-dns.com`, `doh.opendns.com`), causing compliant browsers to downgrade cleanly to the local DNS proxy.
3. **Explicit Parent `allow` Overrides (Highest Rule Priority):**
   - Checked against a fast in-memory **reversed-label domain trie** (matches exact domain + all subdomains, e.g., `bbc.co.uk` matches `news.bbc.co.uk` but not `notbbc.co.uk`).
   - If matched: **bypass upstream family/malware filtering** and resolve via clean non-filtering DoH (`1.1.1.1` / `dns.google`) or system DHCP DNS so a parent can always unblock a false positive.
4. **Explicit Parent `block` Domains:**
   - Checked against the reversed-label domain trie (with optional schedule window check).
   - If matched: return `0.0.0.0` / `::` (or `NXDOMAIN` — see §3.1), trigger debounced user notification + `web_blocked` parent alert.
5. **Compact Local Category Packs & SafeSearch:**
   - **Curated compact packs** (~50–500 root domains each, bundled in the app and hot-updatable via policy/manifest):
     - `social_media` (TikTok, Instagram, Snapchat, X/Twitter, Reddit, Threads, Facebook, Discord web + associated API/CDN domains)
     - `gaming` (Roblox, Steam, Epic Games, Twitch, Discord gaming endpoints, Poki/CrazyGames)
     - `video_streaming` (YouTube, Netflix, Kick, Rumble, etc.)
     - `gambling` / `ai_companions` (major betting/casino & AI companion sites)
   - **SafeSearch / Restricted Mode Rewrites** (when enabled):
     - Google Search TLDs (`www.google.com`, `google.co.uk`, `google.ca`, etc.) -> resolve & return A/AAAA of `forcesafesearch.google.com`
     - Bing (`www.bing.com`, `bing.com`) -> `strict.bing.com`
     - DuckDuckGo (`duckduckgo.com`, `www.duckduckgo.com`, `start.duckduckgo.com`) -> `safe.duckduckgo.com`
     - YouTube (optional separate toggle: `off` | `moderate` | `strict`) -> `restrictmoderate.youtube.com` or `restrict.youtube.com` for `www.youtube.com`, `m.youtube.com`, `youtubei.googleapis.com`, `youtube.googleapis.com`, `www.youtube-nocookie.com`.
6. **Encrypted Upstream Protective DoH:**
   - All remaining public domains forward over **DNS-over-HTTPS (RFC 8484)** to the configured profile:
     - `family`: Cloudflare for Families (`https://family.cloudflare-dns.com/dns-query`, blocks malware + adult + enforces SafeSearch) or AdGuard Family (`https://family.adguard-dns.com/dns-query`).
     - `malware`: Cloudflare Security (`https://security.cloudflare-dns.com/dns-query`) or Quad9 (`https://dns.quad9.net/dns-query`).
     - `clean` / `custom_only`: Cloudflare Standard (`https://cloudflare-dns.com/dns-query`) — encrypts DNS against ISP/Wi-Fi snooping while enforcing only SproutShield's local rules.
     - `off`: Pass through to active network DHCP DNS (local custom `block` rules can still run or pause cleanly).
   - *Why DoH for SproutShield's own upstream forwarder?* Works over standard TLS port 443 even on public/school Wi-Fi that blocks outbound UDP 53 or DoT 853, prevents local router DNS hijacking, and avoids plaintext ISP snooping.

### 3.1 Why No TLS MITM / Local Root CA

Both platforms intentionally **reject TLS MITM / local Root CA injection** for website blocking:
- Self-signed root certificates break certificate-pinned apps (banking, Steam, Discord, Windows Update, Google Play), introduce severe device security risk, trigger OS/AV security warnings, and conflict with Google Play policy.
- **Friendly block feedback without MITM:** Instead of showing a confusing browser `ERR_NAME_NOT_RESOLVED` error with no context:
  - **Android:** `SproutVpnService` posts a local high-priority notification (`"Blocked by SproutShield: example.com"`), and `SproutAccessibilityService` (when enabled) immediately brings up `MainActivity`'s `"Blocked by your family policy"` screen.
  - **Windows:** `SproutShield.ChildWindows.Service` notifies `SproutShield.ChildWindows.Tray` via a local Named Pipe, and the Tray displays a clear Windows toast notification (`"Blocked by SproutShield: example.com"`) while also logging the `web_blocked` alert to the parent dashboard.

---

## 4. Android Architecture & Trade-Offs (`apps/child-android`)

### 4.1 Options Evaluated

| Option | Mechanism | Battery & Performance | Bypass Coverage | Implementation & Maintenance |
| --- | --- | --- | --- | --- |
| **A1. Local DNS-Intercepting `VpnService` + DoH/DoT IP Blackhole *(Recommended)*** | Pure Kotlin `VpnService` captures packets routed to virtual IPv4/IPv6 DNS (`10.10.0.2/32`, `fd00:10:10::2/128`) + `/32` & `/128` routes for known public DNS/DoH/DoT IPs. Non-DNS traffic bypasses TUN completely. | **Excellent** (~<1% battery/day; zero video/gaming throughput impact; no user-space TCP/IP stack). | Blocks standard DNS (IPv4 + IPv6), browser auto-DoH (canary + bootstrap + IP blackhole), and `HTTPS` RR (QTYPE 65) hints. Detects Strict Private DNS via `LinkProperties`. | Pure Kotlin (~500–800 LOC, zero native JNI `.so` bloat, small APK, high stability). |
| **A2. Full-TUN (`0.0.0.0/0`, `::/0`) + `tun2socks`/gVisor + TLS SNI Inspection** | Routes *all* device packets into user-space netstack, drops UDP/443 QUIC, parses TLS ClientHello SNI, and proxies remaining TCP/UDP via `protect(socket)`. | **Moderate/Poor** (every video/game packet crosses JNI + user-space TCP state machine; battery & latency penalty). | Catches hardcoded IP + custom DoH servers + SNI even if DNS is bypassed (still defeated by ECH unless MITM). | Heavy native C/Go/Rust dependency (`arm64-v8a`, `armeabi-v7a`, `x86_64`), crash/stall surface on VoIP/MMS/Wi-Fi calling. **Defer as optional v2 "Strict Mode".** |
| **A3. System Private DNS Only (`ADR 0002` manual config)** | Instruct parent to type `family.cloudflare-dns.com` in Android `Settings -> Network -> Private DNS`. | Best (OS native DoT). | Weak against Chrome DoH if toggled; zero custom `web_rules`, zero `allow` overrides, zero category/schedule rules, zero `web_blocked` alerts. | Manual Settings navigation — fails the "install and it configures itself" goal. **Reject as primary; keep only as conflict-aware fallback.** |

### 4.2 Detailed Design for Option A1 (`SproutVpnService`)

1. **Dual-Stack TUN Builder (Fixes IPv6 Leaks):**
   - `addAddress("10.10.0.1", 32)` and `addAddress("fd00:10:10::1", 128)` (when IPv6 connectivity is present or unconditionally for dual-stack loopback safety).
   - `addDnsServer("10.10.0.2")` and `addDnsServer("fd00:10:10::2")`.
   - `addRoute("10.10.0.2", 32)` and `addRoute("fd00:10:10::2", 128)`.
   - `addDisallowedApplication(packageName)` (`com.sproutshield.child`) so SproutShield's own DoH upstream client, policy sync, and alert reporting bypass the TUN cleanly without loop or deadlock.
2. **Hardened DoH / DoT Bypass Prevention (Without Full-Tunneling):**
   - **Canary & Bootstrap Blocking:** Return `NXDOMAIN` for `use-application-dns.net` and known DoH hostnames (`dns.google`, `cloudflare-dns.com`, `mozilla.cloudflare-dns.com`, etc.).
   - **QTYPE Completeness (Fixes HTTP/3 & `HTTPS` RR Leaks):** Filter **all** query types (`A` = 1, `AAAA` = 28, `CNAME` = 5, `HTTPS` = 65, `SVCB` = 64, `ANY` = 255) for blocked domains. For allowed domains when SafeSearch is active, return `NODATA` for `HTTPS`/`SVCB` (type 65/64) on search/YouTube domains so browsers don't bypass DNS A-record SafeSearch rewrites via `ipv4hint`/`ipv6hint` inside `HTTPS` records.
   - **Known Resolver IP Blackhole Routes (Phase 2 Hardening):** Add `/32` and `/128` routes in `VpnService.Builder` for ~30 well-known public DNS/DoH/DoT servers (`8.8.8.8`, `8.8.4.4`, `1.1.1.1`, `1.0.0.1`, `9.9.9.9`, `149.112.112.112`, `94.140.14.14`, `94.140.15.15`, `208.67.222.222`, etc. + IPv6 equivalents). When any app/browser sends TCP/UDP packets to ports `53`, `853`, or `443` on those bypass IPs, `SproutVpnService` immediately drops / replies with TCP RST / ICMP Port Unreachable so Chrome/Firefox fail over to `10.10.0.2` in `<100ms` (while SproutShield itself reaches its chosen DoH upstream because of `addDisallowedApplication`).
   - **Android Private DNS (`DoT` 853) Detection:** Because `minSdk = 28` guarantees Android 9+, `ConnectivityManager.NetworkCallback` can inspect `LinkProperties.isPrivateDnsActive()` and `LinkProperties.getPrivateDnsServerName()` on the active underlying network.
     - If Private DNS is `Automatic` (opportunistic), `10.10.0.2` handles DNS cleanly (and any TCP SYN to `10.10.0.2:853` receives an immediate TCP RST so `netd` doesn't stall probing DoT).
     - If a child/parent manually enabled Strict Private DNS (`privateDnsServerName != null`), SproutShield detects it immediately, reports `private_dns_conflict` in device health to the parent dashboard, and surfaces a 1-tap fix prompt (`Settings.ACTION_WIRELESS_SETTINGS` / Network settings).
3. **Android 14/15 (`targetSdk = 35`) Lifecycle, Persistence & Coexistence:**
   - **Manifest & FGS:** Add `android.permission.FOREGROUND_SERVICE_SPECIAL_USE`, set `android:foregroundServiceType="specialUse"` on `SproutVpnService`, and declare `<property android:name="android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE" android:value="Local parental-control DNS filter VPN" />`. Call `startForeground(id, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)` on API 34+. *(Note: if distributing via Google Play, requires the Play Console Foreground Service declaration + short demo video.)*
   - **Persistent Policy Cache:** Persist synced `PolicyResponse` JSON in `EncryptedSharedPreferences` or Room (`AppDatabase`) so `PolicyCache` loads synchronously on process start/reboot instead of starting at `version = 0`.
   - **Boot & Always-On VPN:** On Android 15, `BOOT_COMPLETED` restricts launching certain FGS types directly from a broadcast receiver. The clean solution is:
     1. Guide parents in setup (optional hardening step) to toggle **Always-On VPN** in `Settings.ACTION_VPN_SETTINGS` — Android's system `ConnectivityService` natively binds and starts `SproutVpnService` at boot with OS privileges.
     2. Have `SproutAccessibilityService.onServiceConnected()` and `MainActivity` / `SproutWorker` verify VPN state (`VpnService.prepare(context) == null` and service not running) and start/prompt cleanly.
   - **Coexistence with `SproutAccessibilityService`:**
     - **Complementarity:** `SproutVpnService` blocks across *all* apps, WebViews, and browsers without scraping UI trees; `SproutAccessibilityService` remains essential for app blocking, screen-time limits, Lighthouse Keeper ML screen-text scanning, displaying the friendly `"Blocked website"` screen when the child types a blocked URL in a supported browser, and watching Settings tamper attempts (guarding SproutShield's App Info / VPN / Accessibility / Device Admin pages behind the Parent PIN when enabled).
     - **Tamper Detection:** Implement `SproutVpnService.onRevoke()` to immediately send a high-severity `"tamper"` alert (`"SproutShield Web Shield (VPN) was turned off"`) via `AlertReporter` and post a persistent `"Protection paused — tap to resume"` notification. Wire `AdminReceiver.onDisabled()` to send a tamper alert as well.

---

## 5. Windows Architecture & Trade-Offs (`apps/child-windows`)

### 5.1 Options Evaluated

| Option | Mechanism | Parent Friction | Bypass & Compatibility | Complexity & Maintenance |
| --- | --- | --- | --- | --- |
| **W1. `LocalSystem` DNS Proxy (`127.0.0.1:53`) + Global NRPT + Dynamic WFP + Browser Policy *(Recommended)*** | Run an async UDP/TCP DNS proxy inside `SproutShield.ChildWindows.Service` (`LocalSystem`), route OS DNS globally via Windows NRPT (`.` -> `127.0.0.1`), lock down external 53/853/DoH-IPs via dynamic WFP (`fwpuclnt.dll`), and set browser `DnsOverHttpsMode="off"`. | **Zero** (100% automated by existing Admin installer + `LocalSystem` service). | Covers all browsers & apps, wildcard subdomains, IPv4 & IPv6, SafeSearch, blocks DoH/DoT/direct-53 without breaking corporate VPNs or requiring a kernel driver. | Pure C# (.NET 8) + ~150 LOC P/Invoke to built-in `fwpuclnt.dll`; zero `.sys` drivers; zero AV false positives. |
| **W2. WinDivert Packet Driver (`WinDivert64.sys`)** | Kernel driver intercepts outbound UDP/TCP 53, 853, QUIC (UDP 443), and TLS SNI packets in-flight without changing NRPT or adapter DNS. | Zero (installed by Admin Inno Setup). | Very strong (catches raw `nslookup`, non-standard ports/IPs, QUIC drop). | Bundles third-party `.sys` driver, higher AV/EDR false-positive risk, C interop, driver signing/Windows upgrade fragility. **Defer unless raw-socket bypasses become a real need.** |
| **W3. Virtual TUN/VPN Adapter (`Wintun`)** | Full virtual NIC + routing + IPv4/IPv6 NAT in Windows user space. | Zero (or extra driver prompt). | High compatibility headaches with corporate/school VPNs, WSL, Hyper-V, local LAN printers, and Windows Firewall network profiles. | Massive unnecessary complexity when `LocalSystem` already has native DNS + WFP control. **Reject.** |

### 5.2 Detailed Design for Option W1 (`LocalDnsProxyWebBlocker`)

1. **In-Process Loopback DNS Proxy (`127.0.0.1:53` & `[::1]:53`):**
   - Hosted as an `IHostedService` / `IWebBlocker` inside `SproutShield.ChildWindows.Service` (`LocalSystem`), sharing the already-synced `Policy` in `AgentWorker` (eliminating the current 5-second `HostsFileWebBlocker` disk rewrite loop).
   - Binds specifically to loopback (`127.0.0.1:53` UDP + TCP, and `[::1]:53` if IPv6 loopback is enabled; fallback secondary loopback `127.0.0.53:53` if another local service such as ICS/Docker holds `127.0.0.1:53`) so it never exposes an open resolver on the LAN.
   - Implements RFC 1035 wire parsing + EDNS0/UDP-to-TCP fallback + upstream **DoH (`HttpClient`)** connection pooling + in-memory TTL response cache.
   - Retains `HostsFileWebBlocker` as an optional fallback/defense-in-depth layer (e.g., flushed clean when NRPT + local DNS proxy are active, or populated for core blocked domains if the DNS proxy cannot bind port 53).
2. **Windows DNS Steering: NRPT (`.`) vs Per-Adapter DNS:**
   - **Primary: Windows Name Resolution Policy Table (NRPT)** under `HKLM\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig\SproutShieldGlobal` with `Name = "."` and `GenericDNSServers = "127.0.0.1"` (plus `DnsFlushResolverCache` via `dnsapi.dll`).
     - *Why NRPT is ideal for zero-friction setup:* One global policy automatically covers **all current and future adapters** (Wi-Fi, Ethernet, phone USB/hotspot tethering) without overwriting DHCP or static adapter DNS settings! On Windows 10/11 Home & Pro, the Windows `Dnscache` service reads this local store directly.
     - *Caveat & Fallback:* Traditional `nslookup` bypasses NRPT (though `Resolve-DnsName` and all WinHTTP/Winsock/browser apps honor it), and third-party VPN clients can inject competing NRPT/adapter rules. In Phase 2, add an adapter-watcher fallback (`NetworkChange.NetworkAddressChanged`) if a conflicting NRPT/VPN state is detected.
3. **Never-Brick-The-Internet Crash Safety (Dynamic WFP + Lifecycle Hooks):**
   - **NRPT Cleanup:** Remove the `SproutShieldGlobal` NRPT key + flush DNS cache inside:
     - `IHostApplicationLifetime.ApplicationStopping` / `StopAsync`
     - Inno Setup `[Code] InitializeSetup()` (before stopping service on upgrade) and `[UninstallRun]` (on uninstall).
   - **Dynamic Windows Filtering Platform (`FWPM_SESSION_FLAG_DYNAMIC`):**
     - When `SproutShieldChild` opens WFP via `fwpuclnt.dll` (`FwpmEngineOpen0`) with `FWPM_SESSION_FLAG_DYNAMIC`, Windows kernel **automatically deletes all SproutShield WFP filters the instant the process exits or crashes**. Combined with `sc failure ... restart/5000`, a crash neither leaks permanently nor bricks internet connectivity.
     - Active WFP rules block:
       1. Outbound UDP/TCP port `53` to non-loopback IPs, **except** `SproutShield.ChildWindows.Service.exe` (via `FWPM_CONDITION_ALE_APP_ID`).
       2. Outbound TCP/UDP port `853` (DoT).
       3. Outbound TCP/UDP port `443` to known public DoH resolver IPv4/IPv6 addresses (`1.1.1.1`, `1.0.0.1`, `8.8.8.8`, `8.8.4.4`, `9.9.9.9`, `149.112.112.112`, `94.140.14.14`, etc.), **except** `SproutShield.ChildWindows.Service.exe`.
4. **Automated Browser DoH Policies (Defense-in-Depth & Unmanaged-PC Caveat):**
   - The `LocalSystem` service / installer automatically configures:
     - **Chrome / Edge / Brave** (`HKLM\SOFTWARE\Policies\Google\Chrome`, `...\Microsoft\Edge`, `...\BraveSoftware\Brave`):
       - `DnsOverHttpsMode = "off"` (`REG_SZ`) — ensures browsers use the OS DNS stack instead of silently upgrading to external DoH.
     - **Firefox** (`%ProgramFiles%\Mozilla Firefox\distribution\policies.json` and x86 if present):
       - `{ "policies": { "DNSOverHTTPS": { "Enabled": false, "Locked": true } } }`.
   - **Important Chromium Caveat on Non-Domain Windows PCs:** Modern Chromium builds block/ignore *sensitive* registry policies like `ForceGoogleSafeSearch` and `URLBlocklist` when the Windows machine is not AD/Entra-joined or MDM-enrolled. Therefore, SproutShield **must NOT rely on `ForceGoogleSafeSearch` or `URLBlocklist` registry keys** for SafeSearch or site blocking — doing SafeSearch rewrites and domain blocking inside the **`LocalSystem` DNS proxy** works identically across Chrome, Edge, Firefox, Brave, Opera, and desktop apps on Windows 10/11 Home!
   - *(Note: Setting `HKLM\...\Policies` causes Chrome/Edge to display `"Managed by your organization"` in browser settings. On a parent-managed family PC this is normal and locks out the DoH toggle, though it should be documented in release notes and cleaned up on uninstall.)*

---

## 6. Zero-Friction Parent Install & Setup UX ("Install and it handles everything")

### 6.1 Eliminating Manual Server URL & Code Entry

| Current Friction | Proposed Automatic Flow |
| --- | --- |
| Parent types server URL (`10.0.2.2:8000` / `localhost:8000`) and 6-char code manually. | **QR Code + Deep Link Pairing:** Web dashboard pairing modal displays a QR code and clickable link encoding `sproutshield://pair?code=ABC123&server=https%3A%2F%2F...` alongside the 6-char fallback code. |
| Release builds default to emulator/localhost URLs. | Support optional build-time default server URL (`DEFAULT_BASE_URL` / CI env) for hosted deployments while keeping custom URL override tucked under "Advanced / Self-hosted server". |
| Device starts with empty policy (`version = 1`, no web blocking). | **Role-Based Automatic Policy Provisioning:** When `POST /devices/pairing-code` or `POST /devices/pair` associates a device with a member role (`child`, `teen`, `elder`), server auto-populates an active initial `Policy`:<br>• `child`: `family` DoH + SafeSearch ON + YouTube Moderate + DoH guard ON<br>• `teen`: `family` DoH + SafeSearch ON + YouTube Off + DoH guard ON<br>• `elder`: `malware` DoH (phishing/scam protection) + Scam Shield banner ON + SafeSearch OFF |

### 6.2 Windows Parent Experience (~60 Seconds, Zero Network Settings)

1. Parent downloads and runs `sproutshield-child-agent-<version>-setup.exe` (1 Windows UAC click).
2. Inno Setup (`PrivilegesRequired=admin`) installs `SproutShieldChild` (`LocalSystem`), registers the `sproutshield://` URI handler in `HKLM\Software\Classes\sproutshield`, configures the Tray watchdog, and launches `SproutShield.ChildWindows.Tray.exe --setup`.
3. Parent clicks **"Pair this PC"** in the browser dashboard on that PC (triggers `sproutshield://pair?...`) **or** enters the 6-char code.
4. Tray immediately prompts **"Create a 4-digit Parent PIN"** (strongly encouraged, prevents child from closing Tray or uninstalling casually).
5. `SproutShieldChild` receives the role-default policy and **automatically** enables:
   - Loopback DNS Proxy (`127.0.0.1:53`)
   - Global Windows NRPT rule + DNS cache flush
   - Dynamic WFP anti-bypass rules (external 53/853/DoH IPs)
   - Browser DoH-off policies (Chrome/Edge/Brave/Firefox)
6. **Done.** Parent never opens Network Connections, `hosts`, Registry, or browser settings.

### 6.3 Android Parent Experience (Guided 3-Tap Protection Checklist)

Android forbids apps from silently enabling VPN, Accessibility, Usage Access, or Device Admin without explicit OS consent (unless factory-reset Device Owner provisioning is used, which is impractical for typical parents). Instead of hiding toggles inside `Parent Settings`, replace the post-pairing step with a **Guided Setup Checklist** (`SetupWizardScreen`):

1. **Pair in 1 Scan:** Scan QR code (using CameraX/ML Kit barcode or tap `sproutshield://pair` link) -> pairs device & syncs/persists role-default policy immediately.
2. **Card 1 — Web & SafeSearch Shield (1 Tap):** Plain-English card (*"Blocks unsafe & blocked websites across all browsers and apps"*). Tapping **"Turn On"** calls `VpnService.prepare()` -> **1 system "OK" tap** -> `SproutVpnService` starts immediately. *(Crucially, `VpnService` does NOT hit Android 13+ "Restricted settings" even on sideloaded APKs!)*
3. **Card 2 — App Limits & Risk Alerts (Accessibility + Usage Access):** Deep-links directly to SproutShield's Accessibility & Usage Access pages. If installed via sideloaded APK on Android 13+, automatically shows a 2-step visual guide (*"Tap App Info -> 3-dot menu -> Allow restricted settings"*).
4. **Card 3 — Lock It Down (Parent PIN + Optional Hardening):** Prompts to set the 4-digit Parent PIN right away, offers a 1-tap shortcut to enable **Device Admin** (`AdminReceiver`), and shows an optional **"Make Web Shield tamper-proof (Always-On VPN)"** deep-link (`Settings.ACTION_VPN_SETTINGS`) for older children.
5. **HomeScreen Status Pill:** Child `My Activity` home screen shows a clean `"Protected"` badge (or `"Action needed — ask parent"` if VPN or Accessibility is off), while the parent dashboard shows real-time capability health per device.

---

## 7. Server, Policy Schema & Parent Dashboard Changes

### 7.1 Additive Policy Schema (`services/server/app/schemas.py` & clients)

Keep `rules` and `web_rules` fully backward-compatible while adding a structured `web_settings` (or extending `Policy` with an optional `web_filtering` block so older clients ignore unknown fields safely):

```json
{
  "version": 4,
  "rules": [
    { "type": "web", "action": "block", "target": "example.com", "details": {} },
    { "type": "web", "action": "allow", "target": "khanacademy.org", "details": {} }
  ],
  "web_rules": [
    { "host": "example.com", "action": "block", "details": {} },
    { "host": "khanacademy.org", "action": "allow", "details": {} }
  ],
  "web_filtering": {
    "enabled": true,
    "dns_profile": "family",          // "off" | "malware" | "family" | "quad9" | "adguard_family" | "clean"
    "blocked_categories": ["adult", "malware_phishing", "gambling"],
    "safesearch_enabled": true,
    "youtube_restricted_mode": "moderate", // "off" | "moderate" | "strict"
    "block_doh_bypass": true,
    "friendly_block_alerts": true
  }
}
```

- **Bug Fix Required During Implementation:** Fix `services/server/app/api/v1/devices.py` lines 198, 234, and 280 so `_derive_typed_rules()` is computed cleanly without duplicating derived `web_rules` on every `PUT` -> `GET` round-trip.
- **Protection Health Telemetry (`POST /devices/{id}/check-in`):** Allow devices to attach an optional JSON body on check-in (`protection_status`: `{ "web_shield": "active|off|error", "accessibility": "active|off", "private_dns_conflict": false, "always_on_vpn": false, "browser_doh_locked": true }`) stored on `Device` and rendered as green/amber/red status pills on `/dashboard/devices`.

### 7.2 Parent Dashboard UX (`apps/web/app/dashboard/devices/[deviceId]/policy/page.tsx`)

Replace the bare domain box with a clear, non-technical **Web & Search Safety** card:
1. **Simple Protection Preset Selector (Top-Level):**
   - **Strict Child** (Family DoH + SafeSearch + YouTube Moderate + Adult/Gambling/Social/AI presets)
   - **Balanced Teen** (Family DoH + SafeSearch + Adult/Malware/Gambling)
   - **Scam & Phishing Shield (Elder / General)** (Malware/Phishing DoH only, SafeSearch off)
   - **Custom / Off**
2. **Simple Toggles:** SafeSearch (`On/Off`), YouTube Restricted Mode (`Off / Moderate / Strict`), Category chips (`Adult`, `Malware & Phishing`, `Social Media`, `Gaming`, `Video Streaming`, `Gambling`), and Bypass Guard (`Block Private/Secure DNS workarounds`).
3. **Custom Exceptions (`Always Allow` & `Always Block`):** Two clear lists so parents can unblock a false positive (`allow`) just as easily as blocking a site (`block`).

---

## 8. Phased Rollout Plan

### Phase 1 — MVP (Immediate Zero-Friction Protection)
- **Server & Web:**
  - Add `web_filtering` policy schema + role-based default policy provisioning (`child`/`teen`/`elder`) on device creation/pairing.
  - Fix `_derive_typed_rules` duplication in `devices.py`; add optional `protection_status` telemetry to `check-in` and `DeviceOut`.
  - Add QR code / `sproutshield://pair` link to `devices/page.tsx` and the Web & Search Safety preset/category/allow-block UI to `policy/page.tsx`.
- **Android (`apps/child-android`):**
  - Persist synced `PolicyResponse` locally (Room or `EncryptedSharedPreferences`) so `PolicyCache` loads synchronously offline/at boot.
  - Implement `SproutVpnService` dual-stack local DNS packet proxy (`A`, `AAAA`, `CNAME`, `HTTPS`/`SVCB`, `ANY`), reversed-label domain trie, compact category packs, SafeSearch rewrites, DoH canary/bootstrap `NXDOMAIN`, and encrypted upstream DoH forwarding (`family`/`malware`/`clean`).
  - Add `FOREGROUND_SERVICE_SPECIAL_USE` + `foregroundServiceType="specialUse"`, `onRevoke()` tamper alerts, and `SetupWizardScreen` (QR scan + 1-tap VPN + Accessibility/Usage checklist + Parent PIN setup).
- **Windows (`apps/child-windows`):**
  - Implement `LocalDnsProxyWebBlocker` (`127.0.0.1:53` UDP/TCP proxy + upstream DoH + SafeSearch + category packs + local trie) inside `SproutShield.ChildWindows.Service`.
  - Apply global Windows NRPT rule (`.` -> `127.0.0.1`) + DNS cache flush on startup, with guaranteed cleanup on service stop, upgrade (`InitializeSetup`), and uninstall (`[UninstallRun]`).
  - Apply `DnsOverHttpsMode = "off"` HKLM registry policies (Chrome/Edge/Brave) and Firefox `policies.json`.
  - Register `sproutshield://` URI handler in `sproutshield-child-windows.iss`, add Tray Parent PIN prompt during pairing, and add Named Pipe service -> Tray block toast notifications.

### Phase 2 — Hardened v2 (Bypass & Tamper Resistance)
- **Windows:**
  - Add dynamic WFP (`FWPM_SESSION_FLAG_DYNAMIC` via `fwpuclnt.dll`) blocking outbound 53 (non-service), 853 (DoT), and known public DoH IPs on port 443.
  - Add `[::1]:53` IPv6 loopback DNS listener and `NetworkAddressChanged` adapter-DNS fallback if a third-party VPN overrides NRPT.
- **Android:**
  - Add `/32` + `/128` public DNS/DoH/DoT IP blackhole routes inside `VpnService.Builder` (dropping/RSTing port 53/853/443 to bypass IPs).
  - Monitor `LinkProperties.isPrivateDnsActive()` to flag Strict Private DNS overrides to the parent dashboard.
  - Add optional Accessibility tamper-guard (PIN prompt before disabling SproutShield VPN/Accessibility/Device Admin in Settings) + wire `AdminReceiver.onDisabled()` alerts + Always-On VPN prompt.

---

## 9. Open Decisions for Approval Before Implementation

1. **Default Upstream Protective DNS Provider:** Prefer **Cloudflare for Families** (`family.cloudflare-dns.com` / `security.cloudflare-dns.com`) or **AdGuard DNS** (`family.adguard-dns.com` / `dns.adguard-dns.com`) as SproutShield's default upstream DoH? *(Cloudflare has lowest global latency; AdGuard also blocks trackers/ads, which can occasionally break affiliate/shopping links.)*
2. **YouTube Restricted Mode Default for `child` Role:** Should **Strict Child** default YouTube Restricted Mode to `moderate` (blocks mature videos while allowing most kid/school content) or `off` (less likely to surprise parents when benign videos disappear)?
3. **Google Play vs Sideload Distribution Priority on Android:** Publishing `VpnService` (`specialUse`) + `AccessibilityService` on Google Play requires strict Play Console disclosures, demo videos, and prominent in-app disclosure dialogs before permission prompts. Confirm whether to include Play-compliant pre-prompt disclosure screens in Phase 1.
4. **Parent PIN Enforcement During Initial Setup:** Should setting a 4-digit Parent PIN be **mandatory** to finish onboarding on child devices, or **strongly prompted with a "Skip for now"** option (e.g. for `elder` / trusted family use)?
5. **Windows Browser `"Managed by your organization"` Trade-Off:** Confirm approval to write `HKLM\SOFTWARE\Policies\...` (`DnsOverHttpsMode = "off"`) and Firefox `policies.json` during setup (causes browsers to display `"Managed by your organization"`, cleanly reverted on uninstall), paired with Phase 2 dynamic WFP rules.
