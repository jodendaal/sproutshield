# ADR 0007: Location Geofencing (Saved Places) & 1-Tap Child Check-Ins

- **Status:** Accepted & Implemented
- **Date:** 2026-12-07
- **Scope:** `services/server`, `apps/web`, `apps/child-android`, `apps/child-windows`
- **Related docs:** [SPEC.md](../../SPEC.md), [ARCHITECTURE.md](../ARCHITECTURE.md)

## Context

SproutShield currently records periodic device coordinates (`POST /api/v1/devices/{id}/location`) and displays each device's latest position on an OpenStreetMap/Leaflet map (`apps/web/app/dashboard/location/page.tsx`). While `Policy` already includes a `location_rules` field, there is no UI to define Saved Places, no arrival/departure notification logic, and no way for a child to proactively send a 1-tap "I'm safe" check-in.

## Decision

1. **Saved Places (`location_rules`):**
   - Formalize `location_rules` entries as `{ id, name, latitude, longitude, radius_meters (>= 100), notify_on_enter: bool, notify_on_exit: bool }`.
   - Enhance the web dashboard **Location** page (`apps/web/app/dashboard/location/page.tsx` + `LocationMap.tsx`) so parents can click the map or enter an address/coordinates to create, visualize (radius circle), edit, and assign Saved Places per device or family.
2. **Jitter-Resistant Geofence Evaluation:**
   - Evaluate geofence transitions server-side when device GPS updates arrive (`source == "device"`), explicitly **ignoring** coarse server-side GeoIP fallback coordinates (`latitude == 0, longitude == 0` resolved via IP) so desktop PCs never trigger false arrival/departure alerts.
   - Apply hysteresis (`exit_radius = radius_meters * 1.25`) and per-place cooldown/2-sample confirmation to prevent GPS drift near a boundary from spamming notifications.
   - Complement server-side evaluation with Android `GeofencingClient` background triggers so transitions are reported promptly even between periodic `SproutWorker` intervals.
3. **1-Tap Child Check-In:**
   - Add `POST /api/v1/devices/{device_id}/location/check-in` accepting `{ latitude, longitude, note?: string }`, which records the location and emits a low-severity `check_in` alert/notification for parents (e.g. `"Sam checked in at School: Arrived safely"`).
   - Add a prominent **"Check In"** button on the Android child home screen with optional quick presets (`"Arrived safely"`, `"Heading home"`, `"Need a ride"`).

## Consequences

### Positive
- Gives families arrival/departure peace of mind (Home, School, Practice) without continuous invasive location-history tracking.
- Encourages healthy parent-child communication via voluntary 1-tap check-ins.

### Negative / Risks
- Reliable background geofencing on Android requires `ACCESS_BACKGROUND_LOCATION` and battery-optimization exemptions on aggressive OEM skins.
- Indoor GPS drift requires conservative minimum radii (`>= 100m`) and hysteresis to avoid false alerts.
