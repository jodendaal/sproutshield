package com.sproutshield.child.service

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import com.sproutshield.child.data.local.SecureStorage

/**
 * Registers a distance-based FusedLocationProvider PendingIntent so moving devices
 * record location fixes while the screen is locked without polling in a foreground service.
 */
object BackgroundLocationManager {

    private const val TAG = "BackgroundLocManager"
    private const val PREFS_NAME = "sproutshield_bg_loc_prefs"
    private const val KEY_MODE = "registered_mode"
    private const val REQUEST_CODE = 4202

    fun syncRegistration(context: Context, highDetailTrail: Boolean, force: Boolean = false) {
        val appContext = context.applicationContext
        val tracker = LocationTracker(appContext)
        if (!SecureStorage.getInstance(appContext).isPaired ||
            !tracker.hasPermission() ||
            !tracker.hasBackgroundLocationPermission()
        ) {
            stop(appContext)
            return
        }

        val useHighDetail = highDetailTrail && tracker.hasFineLocationPermission()
        val targetMode = if (useHighDetail) "high_detail" else "standard"
        val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        if (!force && targetMode == prefs.getString(KEY_MODE, null)) {
            return
        }

        val request = if (useHighDetail) {
            LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, 120_000L)
                .setMinUpdateIntervalMillis(60_000L)
                .setMinUpdateDistanceMeters(25f)
                .setMaxUpdateDelayMillis(180_000L)
                .build()
        } else {
            LocationRequest.Builder(Priority.PRIORITY_BALANCED_POWER_ACCURACY, 180_000L)
                .setMinUpdateIntervalMillis(120_000L)
                .setMinUpdateDistanceMeters(50f)
                .setMaxUpdateDelayMillis(300_000L)
                .build()
        }

        requestUpdates(appContext, request, prefs, targetMode)
    }

    @SuppressLint("MissingPermission")
    private fun requestUpdates(
        appContext: Context,
        request: LocationRequest,
        prefs: android.content.SharedPreferences,
        targetMode: String
    ) {
        LocationServices.getFusedLocationProviderClient(appContext)
            .requestLocationUpdates(request, locationPendingIntent(appContext))
            .addOnSuccessListener {
                prefs.edit().putString(KEY_MODE, targetMode).apply()
                Log.i(TAG, "Registered background location updates ($targetMode)")
            }
            .addOnFailureListener { exc ->
                Log.w(TAG, "Failed to register background location updates", exc)
            }
    }

    fun stop(context: Context) {
        val appContext = context.applicationContext
        LocationServices.getFusedLocationProviderClient(appContext)
            .removeLocationUpdates(locationPendingIntent(appContext))
        appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .remove(KEY_MODE)
            .apply()
    }

    private fun locationPendingIntent(context: Context): PendingIntent {
        val intent = Intent(context, BackgroundLocationReceiver::class.java)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
        return PendingIntent.getBroadcast(context, REQUEST_CODE, intent, flags)
    }
}
