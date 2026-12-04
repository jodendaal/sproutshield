# SproutShield Child Android App

This is the Android app that runs on the child's device. It enforces rules locally and syncs with the SproutShield server when available.

## MVP features

- **Pairing** — enter the 6-character parent-generated pairing code to register the device.
- **Secure credential storage** — `device_id`, `access_token`, and `family_id` are stored with `EncryptedSharedPreferences`.
- **Background sync** — periodic WorkManager task fetches policy, uploads location, and sends check-in heartbeats.
- **App blocking** — accessibility service detects foreground apps and blocks packages listed in `policy.app_rules` (action = `block`).
- **Alert reporting** — helper that POSTs alerts to `/devices/{id}/alerts`. Alerts are queued locally and retried when the device is offline.
- **Mock backend** — built-in mock API lets you test pairing without a real server.

- **On-device risk analysis** — Lighthouse Keeper text classifier runs locally. It can analyse text manually or scan on-screen text via the AccessibilityService and alert on high-risk content.

## Tech stack

- Kotlin
- Jetpack Compose
- Retrofit + Gson
- EncryptedSharedPreferences (AndroidX Security)
- WorkManager
- FusedLocationProvider
- AccessibilityService
- ONNX Runtime Mobile

## Project structure

```
app/src/main/java/com/sproutshield/child/
├── MainActivity.kt
├── SproutApplication.kt
├── data/
│   ├── local/
│   │   ├── SecureStorage.kt          # Encrypted credentials
│   │   ├── AppDatabase.kt            # Room database for offline alert queue
│   │   ├── PendingAlert.kt           # Alert queue entity
│   │   └── PendingAlertDao.kt        # Alert queue DAO
│   ├── model/
│   │   └── Policy.kt                  # Normalised policy + parser
│   ├── remote/
│   │   ├── api/
│   │   │   ├── SproutApi.kt           # Retrofit interface
│   │   │   └── MockSproutApi.kt       # In-memory mock API
│   │   └── model/
│   │       └── ApiModels.kt           # DTOs
│   └── repository/
│       └── ChildRepository.kt         # Backend calls + Result wrapper
├── service/
│   ├── SproutAccessibilityService.kt  # App blocking + screen-text analysis
│   ├── SproutWorker.kt                # Periodic policy/location/check-in sync
│   ├── LocationTracker.kt             # Fused location wrapper
│   ├── AlertReporter.kt               # Fire-and-forget alerts
│   ├── PolicyCache.kt                 # In-memory active policy
│   ├── BootReceiver.kt                # Reschedule sync after reboot
│   └── ScreenTextAnalyzer.kt          # Accessibility text → Lighthouse Keeper
├── ml/
│   ├── TextRiskAnalyzer.kt            # Lighthouse Keeper ONNX inference
│   ├── KeeperTokenizer.kt             # Pure-Kotlin SentencePiece tokenizer
│   ├── LighthouseConfig.kt            # Model categories/levels
│   └── RiskResult.kt                  # Analysis result
└── ui/
    ├── pairing/
    │   ├── PairingScreen.kt
    │   └── PairingViewModel.kt
    ├── home/
    │   └── HomeScreen.kt
    └── theme/
```

## Build

1. Download the on-device ML model:

   ```bash
   ../../scripts/fetch-keeper.sh
   ```

2. Open `apps/child-android` in Android Studio (Ladybug or newer recommended).
3. Sync Gradle.
4. Select an Android 9+ (API 28+) device or emulator.
5. Click **Run**.

### Command line

If the Gradle wrapper is present:

```bash
cd apps/child-android
./gradlew :app:assembleDebug
```

To run unit tests:

```bash
./gradlew :app:testDebugUnitTest
```

## Configure the backend

The default base URL is `http://10.0.2.2:8000`, which points from an Android emulator to the host loopback interface.

To change it:
- In the pairing screen, enable **Use mock backend** for a no-server demo, or
- Enter a custom base URL (e.g. `http://192.168.1.5:8000`) and disable the mock.
- Or set `SecureStorage.baseUrl` programmatically.

## Check for app updates

Open **Parent Settings** (enter the Parent PIN if set) and tap **Check for updates**.
The app shows checking, up-to-date, available-update, or failure feedback.
If an update is available, tap **Download & Install**, allow installs from this
source if prompted, and confirm Android's installer. The APK is verified using
its SHA-256 checksum before the installer opens.

Manual checks work even when automatic updates are off or restricted to required
updates; they do not change that policy. Checks use the configured server's
release cache, so a newly published release may take up to 30 minutes to appear.

## Required permissions

The app requests runtime permissions where possible; some must be granted in system settings:

| Permission | Purpose |
|------------|---------|
| `INTERNET` | Talk to the SproutShield API |
| `ACCESS_FINE_LOCATION` / `ACCESS_COARSE_LOCATION` | Location uploads |
| `ACCESS_BACKGROUND_LOCATION` | Location when the app is in the background (Android 10+) |
| `POST_NOTIFICATIONS` | WorkManager notifications (Android 13+) |
| `PACKAGE_USAGE_STATS` | Future screen-time tracking |
| Accessibility service | App blocking |
| VPN service | Future web filtering |
| Device admin | Future tamper resistance |

## Pairing flow

1. Parent creates a device in the SproutShield parent app/dashboard, which generates a 6-character code.
2. Child opens the SproutShield Child app and types the code.
3. App calls `POST /api/v1/devices/pair` and stores the returned credentials.
4. WorkManager schedules periodic sync every 15 minutes.
5. Enable the SproutShield accessibility service in system settings to activate app blocking.

## Running tests

Unit tests cover:
- Retrofit API contract against a MockWebServer (`SproutApiTest`)
- Policy parser (`PolicyTest`)

```bash
./gradlew :app:testDebugUnitTest
```

## Roadmap / beyond MVP

- Screen-time limits and schedules
- VPN-based web filtering
- Geofences
- Finer-grained app watchlists for screen-text analysis
- Keyword/slang fallback alongside Lighthouse Keeper
- Tamper resistance and uninstall protection
