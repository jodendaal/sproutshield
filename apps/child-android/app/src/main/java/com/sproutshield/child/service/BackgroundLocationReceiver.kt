package com.sproutshield.child.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.google.android.gms.location.LocationResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Receives batched/distance-based background location updates via PendingIntent.
 */
class BackgroundLocationReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val result = LocationResult.extractResult(intent) ?: return
        if (result.locations.isEmpty()) return

        val appContext = context.applicationContext
        val pendingResult = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                for (loc in result.locations.sortedBy { it.time }) {
                    val fix = LocationTracker.fromAndroidLocation(loc) ?: continue
                    val recordedAtMs = loc.time.takeIf { it > 0L } ?: System.currentTimeMillis()
                    SproutWorker.handlePassiveOrGeofenceFix(
                        context = appContext,
                        fix = fix,
                        recordedAtMs = recordedAtMs,
                        forceUpload = false
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed handling background location update", e)
            } finally {
                pendingResult.finish()
            }
        }
    }

    companion object {
        private const val TAG = "BgLocationReceiver"
    }
}
