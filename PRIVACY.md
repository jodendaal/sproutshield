# SproutShield Privacy & Network Communication Policy

> **Contact:** `privacy@sproutshield.org` | **Security:** `security@sproutshield.org`  
> **Website:** https://sproutshield.org  
> **Repository:** https://github.com/sproutshield/sproutshield

SproutShield is built on a privacy-first architecture for families. This policy explains what data the SproutShield Windows and Android agents process and when network communication occurs.

## 1. Network Communication

SproutShield includes **no hidden telemetry, analytics, or advertising trackers**.

- **Before pairing:** Until a parent or administrator explicitly pairs a device with a chosen SproutShield server URL, the agent sends no usage or screen data over the network.
- **After pairing:** The agent communicates **only** with the configured SproutShield server URL for:
  - Downloading parent-configured policy rules (blocked apps/websites and screen-time limits).
  - Sending device check-ins and checking the update manifest.
  - Sending redacted safety alerts and approximate device location.
  - On Windows, if OS Geolocation is unavailable while paired, falling back to an IP geolocation lookup unless disabled by the server configuration.

## 2. On-Device ML & Zero Raw Message Storage

- Screen-text risk and scam detection runs **locally on the device in memory** using ONNX models (`keeper.onnx` and pattern rules).
- Safety alerts sent to the paired server contain only **category, severity, confidence, summary, and a fingerprint** — never raw private messages or full screen captures.
- If a self-hosted server operator explicitly enables optional ephemeral LLM triage, suspicious snippets are evaluated in memory only and are **never stored or displayed**.

## 3. Interactive Debug Ratings

- Interactive alert rating in the Windows tray app is **disabled by default** and gated behind the parent PIN (when configured).
- Any ratings saved during testing are stored **locally only** on the device and are **never uploaded automatically**.

## 4. System Modifications & Uninstallation (Windows)

- The Windows installer (`sproutshield-child-agent-*-setup.exe`) registers the `SproutShieldChild` Windows Service and installs the tray companion app.
- To enforce parent-configured policies, the service may terminate blocked processes and update the Windows `hosts` file for blocked domains.
- SproutShield can be cleanly uninstalled at any time via Windows **Add or remove programs** (or by running the installer again and selecting **Remove**).
