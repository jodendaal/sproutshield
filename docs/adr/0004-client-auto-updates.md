# ADR 0004: Client Version Tracking & Auto-Update Strategy (Windows & Android)

- **Status:** Accepted & Implemented (Phases 1–3)
- **Date:** 2026-12-04
- **Scope:** `services/server`, `apps/web`, `apps/child-windows`, `apps/child-android`, `.github/workflows`
- **Related docs:** [ARCHITECTURE.md](../ARCHITECTURE.md), [ADR 0003](./0003-ephemeral-llm-alert-triage.md)

## Context

SproutShield runs across a FastAPI server, a Next.js family dashboard, a Windows Service + WPF tray agent, and an Android app. As new features and fixes ship (e.g., ephemeral LLM triage, Scam Shield, cooldown fixes), families need:
1. Visibility into which app version each PC and phone is running.
2. A clear distinction between **optional** updates (new features, UI polish) and **required** updates (breaking API changes or critical security fixes).
3. Safe, low-friction updating on both Windows and Android without risking tampered binaries.

## Decision

Roll out client updates in three phases with SHA-256 verification and non-breaking backend evolution:

### Phase 1 — Foundation (Implemented)
1. **Checksums in Releases:** `.github/workflows/release.yml` generates and publishes `SHA256SUMS.txt` alongside all `.exe`, `.zip`, and `.apk` assets.
2. **Dynamic Android versioning:** `apps/child-android/app/build.gradle.kts` reads `-PversionName` and `-PversionCode` passed by `.github/workflows/android.yml` so Android recognizes newer builds as upgrades.
3. **Version reporting:** Windows and Android send `X-SproutShield-Version` on `POST /api/v1/devices/{device_id}/check-in`. The server stores `Device.app_version` (idempotent startup migration) and surfaces it in the Parent Portal's **Devices** page alongside an **"Update available"** badge.
4. **Update manifest endpoint:** `GET /api/v1/updates/latest?platform=windows|android&current_version=...` caches the latest GitHub Release (30-min TTL), extracts the matching asset URL + SHA-256 from `SHA256SUMS.txt`, and computes `update_available` and `required` (`current < min_supported_version`).

### Phase 2 — Windows Silent Auto-Updater (Proposed)
- The `LocalSystem` Windows Service (`SproutShieldChild`) checks `/api/v1/updates/latest?platform=windows` every ~6 hours (controlled by policy `auto_update_mode: "all" | "required_only" | "off"`).
- Downloads the Inno Setup `.exe` to `%TEMP%`, **verifies its SHA-256** against the manifest, and launches `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`.
- Inno Setup's `InitializeSetup()` stops the service/tray, swaps files, and restarts both automatically.

### Phase 3 — Android 1-Tap In-App Updater (Proposed)
- Android restricts silent background APK installs for non-Play / non-Device-Owner apps.
- Inside Parent Settings, display an **"Update available"** banner (or prominent warning when `required = true`) that downloads the APK, verifies SHA-256, and triggers Android's native installer via `FileProvider` (`REQUEST_INSTALL_PACKAGES`).
- Combined with the persistent `ANDROID_DEBUG_KEYSTORE_BASE64` signing key in CI, upgrades preserve pairing, Parent PIN, and Accessibility/Usage permissions.

## Consequences

### Positive
- Families can immediately see outdated devices in the Parent Portal.
- Backend remains backwards-compatible by default (additive optional JSON fields); `min_supported_version` provides an explicit escape hatch when a mandatory upgrade is truly needed.
- SHA-256 verification prevents executing corrupted or tampered installers as `LocalSystem`.

### Negative / Risks
- GitHub API rate limits (60 req/hr unauthenticated) — mitigated by 30-minute in-memory server caching.
- Android still requires one tap from a parent/carer to confirm installation unless deployed via MDM or Play Store.
