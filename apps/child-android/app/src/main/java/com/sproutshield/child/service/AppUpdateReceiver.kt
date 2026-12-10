package com.sproutshield.child.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.sproutshield.child.data.local.SecureStorage

/**
 * Triggers an immediate version check-in and ensures periodic sync remains
 * scheduled immediately after an APK update completes.
 */
class AppUpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            if (SecureStorage.getInstance(context).isPaired) {
                val policy = PolicyCache.ensureLoaded(context)
                SproutWorker.schedule(context)
                runCatching { SproutVpnService.startIfEnabledAndPrepared(context) }
                runCatching { GeofenceManager.syncGeofences(context, policy.locationRules, force = true) }
                runCatching { BackgroundLocationManager.syncRegistration(context, policy.locationSettings.highDetailTrail, force = true) }
            }
        }
    }
}
