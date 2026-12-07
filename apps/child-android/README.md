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

Android also checks that an update has the same signing certificate as the
installed app. Main CI uses the repository secrets `ANDROID_RELEASE_KEYSTORE_BASE64`,
`ANDROID_RELEASE_KEYSTORE_PASSWORD`, `ANDROID_RELEASE_KEY_ALIAS`, and
`ANDROID_RELEASE_KEY_PASSWORD` to sign `sproutshield-android.apk` and
`sproutshield-android.aab`, and verifies the finished APK against that
certificate before uploading a distributable artifact. Back up the keystore
securely. If the secret must be restored, use the **same key**, not a newly
generated one. Pull-request and local debug APKs are not distribution builds.

Devices previously running older `app-debug.apk` builds have a different
signing certificate and require a one-time uninstall and fresh install of
`sproutshield-android.apk` (export any rated feedback outside the app before
uninstalling; reinstalling requires pairing the device again and granting
permissions). After that, future `sproutshield-android.apk` releases update
in place.

Manual checks work even when automatic updates are off or restricted to required
updates; they do not change that policy. Checks use the configured server's
release cache, so a newly published release may take up to 30 minutes to appear.

## Interactive debug feedback (opt-in)

On a paired **test device**, open **Parent Settings** (unlock the Parent PIN if
configured), tap **Interactive debug feedback: Off**, read the text-retention
notice and tap **Enable**. Allow SproutShield notifications in Android Settings
to receive prompts. No overlay or background activity launch is used.

For a no-server check, pair using **Use mock backend** and a six-character
test code. In **Parent Settings → Diagnostics & Testing → Show**, tap **Send
test alert**. For a trainable sample, enter synthetic text in **Sample text to
test local model** and tap **Analyse message** to produce a review/high alert,
or trigger a screen-text alert. One generic, silent notification is
requested per sent, offline-queued, or triage-created alert; suppressed results
and queue retries do not prompt. No source text, category, or app name is put in
the notification. The debug channel requests secret lock-screen visibility.

Changing the mode (on or off) requires the parent PIN if one is configured. Tapping a notification opens only that pending alert, without unlocking Parent Settings or asking for the PIN again. Choose a rating and
tap **Save rating**. Use **Review feedback** to reopen entries, including when
notifications are denied, dismissed, or grouped by Android. Supported tags:
`true_positive`, `false_positive`, `ui_noise`, `wrong_category`, and
`missed_threat` (for an underestimated risk on an existing alert). Select an
expected Lighthouse category for the last two.

Feedback starts off. While enabled, encrypted app-private storage retains the
newest 100 pending and 100 rated entries, each with up to 512 characters of the
analyzed input. **Export rated feedback (includes text)** writes UTF-8
`feedback.jsonl` to the destination you choose. This copy is **plaintext**;
choose a trusted local location and transfer it yourself. It uses the Windows
feedback importer’s `FeedbackTag`, `ExpectedCategory`, `Category`, `Severity`,
and `TextPreview` fields. Non-text alerts (policy blocks, tamper, the test
button) are rateable but have no training text and the importer skips them.
Feedback is not uploaded automatically and does not alter the normal alert or
triage policy.

Use **Correct alert** or **Actually safe** to save a rating immediately for classifier alerts. Close without rating to skip. While an entry is retained, the same analyzed text (ignoring case and whitespace) does not produce another feedback prompt. Different text beyond the 512-character preview still counts as a new input. This does not suppress normal safety alerts.

Turn feedback off to stop capture, dismiss its notifications and discard
unrated entries. Rated entries remain available for review/export. **Delete
local feedback** removes both lists; signing out clears them too. Neither
operation deletes exported copies.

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
- Feedback labels, alert identity, bounded retention and importer JSONL (`AlertFeedbackTest`)

```bash
./gradlew :app:testDebugUnitTest
```

Without a wrapper, use Gradle 8.9, JDK 17 and Android SDK 35: run
`gradle :app:assembleDebug :app:testDebugUnitTest` from this directory. The APK
is `app/build/outputs/apk/debug/app-debug.apk`. For the feedback storage and
notification instrumentation test, start a fresh test emulator and run:

```bash
gradle :app:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.class=com.sproutshield.child.service.InteractiveFeedbackTest
```

## Roadmap / beyond MVP

- Screen-time limits and schedules
- VPN-based web filtering
- Geofences
- Finer-grained app watchlists for screen-text analysis
- Keyword/slang fallback alongside Lighthouse Keeper
- Tamper resistance and uninstall protection
