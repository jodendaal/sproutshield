# ADR 0005: Screen Time Schedules, Daily Time Limits & 1-Tap Pause Internet

- **Status:** Accepted & Implemented
- **Date:** 2026-12-07
- **Scope:** `services/server`, `apps/web`, `apps/child-windows`, `apps/child-android`
- **Related docs:** [SPEC.md](../../SPEC.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [ADR 0002](./0002-protective-dns-integration.md)

## Context

SproutShield already tracks per-app foreground screen time on Android and Windows and supports always-on app blocking and category/domain web filtering. However, compared to incumbent parental control apps such as Bark, families lack time-aware controls:

1. **Recurring Screen Time Schedules / Routines** (e.g., blocking social media and games during School Hours, or pausing entertainment/internet at Bedtime).
2. **1-Tap Pause Internet** for immediate family moments (dinner, homework, or device cool-downs) with optional auto-resume timers.
3. **Daily Time Limits** (total device screen-time caps and per-app daily budgets) that give families structured limits rather than binary all-day blocks.

## Decision

Introduce an additive `screen_time` JSON configuration (`ScreenTimeSettings`) on per-device `Policy` documents, kept separate from shared `PolicyProfile.web_filtering` so pausing or scheduling one child's device never overwrites or gets clobbered by a shared family Web Safety profile.

### 1. Data Contract & API
- **1-Tap Pause Internet:** Add `POST /api/v1/devices/{device_id}/pause` accepting `{ paused: bool, duration_minutes?: int }`. Timed pauses compute a UTC `pause_until` timestamp so devices automatically resume when the timer expires even if offline. Devices and family listings surface `internet_paused` and `pause_until`, and `policy.version` increments so agents pick up changes on the next sync.
- **Recurring Schedules (`schedules`):** Each `ScheduleRoutine` specifies `id`, `name`, `enabled`, ISO weekdays `days_of_week` (`1` = Monday through `7` = Sunday), device-local `HH:MM` `start_time` and `end_time`, `mode` (`"block_selected" | "pause_internet" | "allow_only"`), and optional `blocked_apps`, `allowed_apps`, `blocked_categories`, and `blocked_domains`. Overnight windows (`start_time > end_time`, e.g. `21:00`–`07:00`) are anchored to the evening start weekday so Sunday–Thursday school-night bedtimes end Monday–Friday morning at `07:00`.
- **Daily Time Limits:** Support device-wide `daily_limit_minutes` and per-app `app_limits` (`{ target, daily_minutes }`) evaluated from local midnight.

### 2. Cross-Platform Enforcement & Anti-Lockout Invariants
- **Control-Plane Anti-Lockout:** Windows DNS proxy (`LocalDnsProxyWebBlocker` + `DnsPolicyEvaluator`) always exempts the SproutShield backend hostname (derived from `AgentSettings.BaseUrl`) and local/captive-portal domains so a paused Windows PC can still fetch the parent's unpause policy. Android's `SproutVpnService` already excludes SproutShield itself via `addDisallowedApplication`.
- **Critical App & Process Exemptions:**
  - Android always exempts SproutShield itself, `com.android.systemui`, `android`, the active home launcher, active input methods/keyboards, permission controllers, and emergency/phone/dialer/telecom packages.
  - Windows never terminates Session 0 services, critical Windows shell/system processes (`explorer`, `dwm`, `svchost`, `csrss`, `lsass`, `winlogon`, `sihost`, `TextInputHost`, etc.), or `SproutShield.ChildWindows.*`.
- **Cross-Platform App Target Matching:** `AppTargetMatcher` on both Windows and Android maps friendly preset names (`youtube`, `tiktok`, `roblox`, `discord`, `instagram`, `snapchat`, `minecraft`, `fortnite`, etc.) to native Android package names and Windows executables.
- **On-Time Schedule Transitions:** Android `SproutAccessibilityService` runs a lightweight foreground ticker while the screen is unlocked so schedules starting mid-session or daily limits expiring mid-app take effect promptly without waiting for a window switch.

## Consequences

### Positive
- Families gain 1-tap instant internet pause, school/bedtime/homework routines, and daily app/device budgets across both Android and Windows.
- Backwards-compatible: omitting `screen_time` on legacy `PUT /devices/{id}/policy` payloads preserves existing pause/schedule state.
- Offline-resilient: schedules, `pause_until` expiry, and daily usage snapshots are evaluated locally on the child device.

### Negative / Risks
- Devices use local wall-clock time for schedules (`LocalDateTime.Now` / `DateTime.Now`); if a child has OS permission to change the device clock, schedule enforcement could be shifted unless OS time-change restrictions are enabled.
- Windows `ProcessAppBlocker` polls on the worker loop (~5s) rather than using a kernel driver; determined tech-savvy users with local admin rights could attempt to bypass user-mode controls.
