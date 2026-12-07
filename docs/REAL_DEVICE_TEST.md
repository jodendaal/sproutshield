# Real-device end-to-end test guide

This guide walks through testing SproutShield end-to-end with a real Android device.

## What you will test

1. Register a parent account on the web dashboard.
2. Create a family and generate a pairing code.
3. Install the child Android app.
4. Pair the Android device using the code.
5. Set an app-blocking policy from the dashboard.
6. Confirm the blocked app is closed on the Android device.
7. Send a test alert from the device and view it on the dashboard.

---

## Prerequisites

* A computer with Docker and Docker Compose.
* An Android phone or tablet on the **same Wi-Fi network** as the computer.
* USB cable to install the APK, or another way to transfer/install the APK.

---

## Step 1: Start the backend and dashboard

```bash
cd sproutshield
docker compose up -d
```

This starts:
* Backend API on `http://localhost:8000`
* Parent dashboard on `http://localhost:3000`

---

## Step 2: Find your computer's LAN IP

The Android device needs to reach the backend over the local network.

On Linux:

```bash
ip addr show | grep "inet " | head -3
```

Look for an address like `192.168.1.123` (not `127.0.0.1`).

For the rest of this guide, replace `YOUR_LAN_IP` with that address.

> Note: Docker binds the backend to all interfaces, so `YOUR_LAN_IP:8000` should work from the phone as long as the firewall allows port 8000.

---

## Step 3: Get the Android APK

The GitHub Actions build produces a release-signed APK (`sproutshield-android.apk`) and Play Store bundle (`sproutshield-android.aab`) on every push to `main`.

1. Go to the repo's **Actions** tab.
2. Click the latest **Android CI** run.
3. Scroll down to **Artifacts**.
4. Download `sproutshield-child-android-verified` from a successful **main**
   push build. Pull requests produce `sproutshield-child-android-debug` for
   testing only; do not install that over a distribution build.
5. Unzip it and transfer `sproutshield-android.apk` to your Android device.

Or build locally if you have Android Studio.

---

## Step 4: Install and open the child app

Install the APK, then open **SproutShield**.

You will see:
* Device name (pre-filled with your phone model)
* Pairing code field
* Debug section with a "Custom base URL" field

---

## Step 5: Register and create a family on the dashboard

1. Open `http://localhost:3000` in your computer's browser.
2. Click **Create account** and register.
3. Go to **Family** and click **Create family**.

The family ID is stored in the browser; the dashboard will use it automatically.

---

## Step 6: Generate a pairing code

1. In the dashboard, go to **Devices**.
2. Enter a name for the child's device, e.g. "Tim's phone".
3. Click **Generate pairing code**.
4. A 6-character code appears. It is valid for 24 hours.

---

## Step 7: Pair the Android device

1. In the child app, enter the pairing code.
2. In **Custom base URL**, enter `http://YOUR_LAN_IP:8000` (not `localhost`).
3. Tap **Pair device**.

If pairing succeeds, the app stores the device token and starts syncing.

---

## Step 8: Enable the accessibility service

The child app needs the accessibility service to detect and block apps.

1. Open Android **Settings** → **Accessibility** → **SproutShield**.
2. Turn it on.
3. Grant any permissions requested.

---

## Step 9: Block an app from the dashboard

1. In the dashboard, go to **Devices**.
2. Click **Policy** next to the paired device.
3. Enter the package name of an app to block, e.g.:
   * Chrome: `com.android.chrome`
   * YouTube: `com.google.android.youtube`
   * A game you have installed.
4. Click **Block app**, then **Save policy**.

---

## Step 10: Sync the policy manually

1. In the child app, tap **Sync now**.
2. You should see a message like `Policy v2 synced`.
3. If it says `Policy failed`, check the custom base URL and that the device is online.

---

## Step 11: Verify blocking on the device

1. Open the blocked app on the Android device.
2. The app should be closed automatically and you should return to the home screen.
3. The dashboard **Alerts** page should show a `blocked_app_attempt` alert.

If it does not block immediately:
* Tap **Sync now** in the child app to force a policy fetch.
* Check the accessibility service is enabled.
* Check the custom base URL is correct.

---

## Step 12: Send a test alert

1. In the child app, tap **Send test alert**.
2. In the dashboard, go to **Alerts**.
3. You should see a `manual_test` alert.

---

## Step 13: Check location

1. Make sure the child app has location permission.
2. In the dashboard, go to **Location**.
3. After the next sync, the device's latitude and longitude appear.

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| "Cannot connect" in child app | Wrong base URL or firewall | Use `http://YOUR_LAN_IP:8000`; check firewall |
| Pairing fails | Code expired or mistyped | Generate a new code |
| App not blocked | Accessibility service off | Enable it in Settings → Accessibility |
| Dashboard shows no data | Family ID missing | Create a family first |
| Location not shown | Permission denied | Grant location permission to SproutShield |

---

## What to report

If something does not work, please open an issue with:
* The exact step that failed.
* Phone/Android version.
* Any error messages from the app or browser console.
* Output of `docker compose logs server web`.
