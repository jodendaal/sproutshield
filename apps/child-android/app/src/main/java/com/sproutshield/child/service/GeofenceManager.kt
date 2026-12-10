package com.sproutshield.child.service

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import com.google.android.gms.location.Geofence
import com.google.android.gms.location.GeofencingRequest
import com.google.android.gms.location.LocationServices
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.model.LocationRule
import java.util.Locale

/**
 * Registers policy saved places with Android's native GeofencingClient so
 * arrival/departure transitions are detected at the OS level even when the
 * screen is locked or WorkManager is deferred.
 */
object GeofenceManager {

    private const val TAG = "GeofenceManager"
    private const val PREFS_NAME = "sproutshield_geofence_prefs"
    private const val KEY_SIGNATURE = "registered_places_signature"
    private const val REQUEST_CODE = 4201
    private const val MAX_GEOFENCES = 100
    private const val MIN_RADIUS_METERS = 100f
    private const val NOTIFICATION_RESPONSIVENESS_MS = 30_000

    fun syncGeofences(context: Context, places: List<LocationRule>, force: Boolean = false) {
        val appContext = context.applicationContext
        val tracker = LocationTracker(appContext)
        if (!SecureStorage.getInstance(appContext).isPaired ||
            !tracker.hasFineLocationPermission() ||
            !tracker.hasBackgroundLocationPermission()
        ) {
            clear(appContext)
            return
        }

        val signature = computePlacesSignature(places)
        val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        if (!force && signature == prefs.getString(KEY_SIGNATURE, null)) {
            return
        }

        val client = LocationServices.getGeofencingClient(appContext)
        val pendingIntent = geofencePendingIntent(appContext)

        client.removeGeofences(pendingIntent).addOnCompleteListener {
            if (places.isEmpty()) {
                prefs.edit().putString(KEY_SIGNATURE, signature).apply()
                return@addOnCompleteListener
            }

            val geofences = places.take(MAX_GEOFENCES).mapIndexed { index, place ->
                val reqId = place.id.ifBlank { "place_$index" }
                Geofence.Builder()
                    .setRequestId(reqId)
                    .setCircularRegion(
                        place.latitude,
                        place.longitude,
                        place.radiusMeters.toFloat().coerceAtLeast(MIN_RADIUS_METERS)
                    )
                    .setExpirationDuration(Geofence.NEVER_EXPIRE)
                    .setTransitionTypes(
                        Geofence.GEOFENCE_TRANSITION_ENTER or Geofence.GEOFENCE_TRANSITION_EXIT
                    )
                    .setNotificationResponsiveness(NOTIFICATION_RESPONSIVENESS_MS)
                    .build()
            }

            val request = GeofencingRequest.Builder()
                .setInitialTrigger(GeofencingRequest.INITIAL_TRIGGER_ENTER)
                .addGeofences(geofences)
                .build()

            registerGeofences(client, request, pendingIntent, prefs, signature)
        }
    }

    @SuppressLint("MissingPermission")
    private fun registerGeofences(
        client: com.google.android.gms.location.GeofencingClient,
        request: GeofencingRequest,
        pendingIntent: PendingIntent,
        prefs: android.content.SharedPreferences,
        signature: String
    ) {
        client.addGeofences(request, pendingIntent)
            .addOnSuccessListener {
                prefs.edit().putString(KEY_SIGNATURE, signature).apply()
                Log.i(TAG, "Registered OS geofences")
            }
            .addOnFailureListener { exc ->
                Log.w(TAG, "Failed to register OS geofences", exc)
            }
    }

    fun clear(context: Context) {
        val appContext = context.applicationContext
        LocationServices.getGeofencingClient(appContext)
            .removeGeofences(geofencePendingIntent(appContext))
        appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .remove(KEY_SIGNATURE)
            .apply()
    }

    private fun geofencePendingIntent(context: Context): PendingIntent {
        val intent = Intent(context, GeofenceBroadcastReceiver::class.java)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
        return PendingIntent.getBroadcast(context, REQUEST_CODE, intent, flags)
    }

    internal fun computePlacesSignature(places: List<LocationRule>): String {
        if (places.isEmpty()) return ""
        return places
            .sortedBy { it.id.ifBlank { "${it.latitude}_${it.longitude}" } }
            .joinToString("|") { p ->
                String.format(
                    Locale.US,
                    "%s:%.5f:%.5f:%.1f",
                    p.id,
                    p.latitude,
                    p.longitude,
                    p.radiusMeters
                )
            }
    }
}
