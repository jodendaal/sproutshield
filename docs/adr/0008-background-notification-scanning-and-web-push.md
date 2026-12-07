# ADR 0008: Background Notification Scanning & Built-In PWA Web Push Alerts

- **Status:** Accepted & Implemented
- **Date:** 2026-12-07
- **Scope:** `apps/child-android`, `services/server`, `apps/web`
- **Related docs:** [SPEC.md](../../SPEC.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [ADR 0003](./0003-ephemeral-llm-alert-triage.md)

## Context

Two operational gaps remain in SproutShield's alerting loop compared to Bark:

1. **Unopened Incoming Messages on Android:** Currently, `ScreenTextAnalyzer` only inspects text when a window is open in the foreground via `AccessibilityService`. Incoming DMs, SMS, or social-media notifications that arrive while the child is on the lock screen or in another app are not scanned unless the child opens the notification.
2. **Zero-Config Parent Push Notifications:** Previously, instant push notifications from FastAPI required the self-hoster to configure an external `ntfy` topic or custom webhook (`services/server/app/core/notifications.py`). Non-technical parents using the Next.js web dashboard on their phones expect built-in push alerts without setting up third-party services. `ntfy` support has been removed in favor of built-in VAPID Web Push, while optional generic `NOTIFY_WEBHOOK_URL` webhooks remain available for custom homelab integrations.

## Decision

1. **Android `SproutNotificationListenerService` (Opt-In):**
   - Implement an Android `NotificationListenerService` that extracts title, text, big text, and `MessagingStyle` message lines (`Notification.EXTRA_MESSAGES`) from configured messaging/social packages when notifications arrive.
   - Feed extracted snippets into the exact same on-device `SelectableTextRiskAnalyzer` -> `RollingTextWindow` -> `LlmTriageGate` pipeline used by `ScreenTextAnalyzer`, sharing a SHA-256 fingerprint deduplication cache so a message scanned as a notification is not double-alerted when opened on screen.
   - Preserve SproutShield's privacy invariant: zero raw notification text is persisted or sent to the dashboard (only category, severity, confidence, and optional ephemeral in-memory LLM triage).
2. **Built-In VAPID Web Push (RFC 8030 / RFC 8291):**
   - Add a `PushSubscription` table (`user_id`, `endpoint`, `p256dh`, `auth`, `user_agent`) and endpoints (`GET /api/v1/notifications/vapid-public-key`, `POST/DELETE /api/v1/notifications/subscriptions`) to `services/server`.
   - Auto-generate and persist a server VAPID EC keypair on startup when `VAPID_PRIVATE_KEY` is not provided in `.env`, so self-hosters get working Web Push out of the box.
   - Add a Next.js Service Worker (`apps/web/public/sw.js`) and a **"Enable Push Alerts"** toggle in the web dashboard that subscribes the parent's browser/installed PWA and routes alerts (and child check-ins) directly via Web Push (with optional `NOTIFY_WEBHOOK_URL` webhook support retained).

## Consequences

### Positive
- Catches concerning incoming messages immediately—even if deleted or never opened in full-screen—without requiring cloud social-media logins or password harvesting.
- Delivers zero-config push alerts directly to parents' iOS/Android/Desktop browsers via standard Web Push.

### Negative / Risks
- Android `NotificationListenerService` requires an explicit Special App Access permission toggle in Settings during device setup.
- iOS Safari only delivers Web Push when the web dashboard is added to the Home Screen as a PWA (iOS 16.4+); the dashboard UI should guide iOS parents through "Add to Home Screen".
