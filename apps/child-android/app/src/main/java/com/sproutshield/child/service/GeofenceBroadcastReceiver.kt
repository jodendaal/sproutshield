package com.sproutshield.child.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.google.android.gms.location.Geofence
import com.google.android.gms.location.GeofencingEvent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Receives OS geofence enter/exit transitions and immediately records/uploads
 * the fix (or queues it offline if signal is unavailable).
 */
class GeofenceBroadcastReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val event = GeofencingEvent.fromIntent(intent) ?: return
        if (event.hasError()) {
            Log.w(TAG, "GeofencingEvent error code=${event.errorCode}")
            return
        }

        val transition = event.geofenceTransition
        if (transition != Geofence.GEOFENCE_TRANSITION_ENTER &&
            transition != Geofence.GEOFENCE_TRANSITION_EXIT
        ) {
            return
        }

        val appContext = context.applicationContext
        val pendingResult = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val triggerLoc = event.triggeringLocation
                val fix = triggerLoc?.let { LocationTracker.fromAndroidLocation(it) }
                if (fix != null) {
                    val recordedAtMs = triggerLoc.time.takeIf { it > 0L } ?: System.currentTimeMillis()
                    SproutWorker.handlePassiveOrGeofenceFix(
                        context = appContext,
                        fix = fix,
                        recordedAtMs = recordedAtMs,
                        forceUpload = true
                    )
                } else {
                    SproutWorker.syncLocationBestEffort(appContext, preferFresh = true)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed handling geofence transition", e)
            } finally {
                pendingResult.finish()
            }
        }
    }

    companion object {
        private const val TAG = "GeofenceReceiver"
    }
}
