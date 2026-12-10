package com.sproutshield.child.service

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import com.google.android.gms.location.CurrentLocationRequest
import com.google.android.gms.location.FusedLocationProviderClient
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import com.google.android.gms.tasks.CancellationTokenSource
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Wrapper around the Google Play Services Fused Location Provider with an active
 * `getCurrentLocation` request and framework `LocationManager` fallback.
 */
data class LocationFix(
    val latitude: Double,
    val longitude: Double,
    val accuracyMeters: Float? = null,
    val source: String? = null,
    val precision: String = LocationTracker.classifyPrecision(source, accuracyMeters)
)

class LocationTracker(context: Context) {

    private val appContext = context.applicationContext
    private val fusedClient: FusedLocationProviderClient =
        LocationServices.getFusedLocationProviderClient(appContext)

    /** True if the app has been granted fine or coarse location permission. */
    fun hasPermission(): Boolean {
        return hasFineLocationPermission() ||
            ContextCompat.checkSelfPermission(
                appContext,
                Manifest.permission.ACCESS_COARSE_LOCATION
            ) == PackageManager.PERMISSION_GRANTED
    }

    /** True if the app has been granted precise (GPS) location permission. */
    fun hasFineLocationPermission(): Boolean {
        return ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.ACCESS_FINE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
    }

    /** True if background ("Allow all the time") location permission is granted (or not required < Q). */
    fun hasBackgroundLocationPermission(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return true
        return ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.ACCESS_BACKGROUND_LOCATION
        ) == PackageManager.PERMISSION_GRANTED
    }

    /**
     * Obtain a fresh GPS/network fix when [preferFresh] is true, falling back to
     * Play Services' cached location and Android's framework [LocationManager].
     *
     * When [highAccuracy] is false, uses [Priority.PRIORITY_BALANCED_POWER_ACCURACY]
     * (Wi-Fi + cell towers) to avoid waking the dedicated GPS radio during routine
     * background syncs.
     */
    suspend fun getCurrentOrLastLocation(
        preferFresh: Boolean = true,
        highAccuracy: Boolean = true
    ): Pair<Double, Double>? {
        return getCurrentOrLastLocationFix(preferFresh = preferFresh, highAccuracy = highAccuracy)
            ?.let { Pair(it.latitude, it.longitude) }
    }

    suspend fun getCurrentOrLastLocationFix(
        preferFresh: Boolean = true,
        highAccuracy: Boolean = true
    ): LocationFix? {
        if (!hasPermission()) return null

        val fallbackMaxAgeMs = if (highAccuracy) {
            DEFAULT_INTERACTIVE_CACHE_MAX_AGE_MS
        } else {
            DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS
        }

        if (preferFresh) {
            val priority = if (highAccuracy && hasFineLocationPermission()) {
                Priority.PRIORITY_HIGH_ACCURACY
            } else {
                Priority.PRIORITY_BALANCED_POWER_ACCURACY
            }
            requestCurrentLocationFix(
                priority = priority,
                maxUpdateAgeMs = if (highAccuracy) 60_000L else 90_000L,
                durationMs = if (highAccuracy) 10_000L else 5_000L
            )?.let { return it }

            runCatching { getLastLocationFix(fallbackMaxAgeMs) }.getOrNull()?.let { return it }
            return getFrameworkLastKnownLocationFix(fallbackMaxAgeMs)
        }

        runCatching { getLastLocationFix(DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS) }.getOrNull()?.let { return it }
        requestCurrentLocationFix(
            priority = Priority.PRIORITY_BALANCED_POWER_ACCURACY,
            maxUpdateAgeMs = 90_000L,
            durationMs = 5_000L
        )?.let { return it }
        return getFrameworkLastKnownLocationFix(DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS)
    }

    /**
     * Try to get the last known location without starting active updates.
     * Returns null if no recent location is available or permission is missing.
     */
    suspend fun getLastLocation(
        maxAgeMs: Long = DEFAULT_INTERACTIVE_CACHE_MAX_AGE_MS
    ): Pair<Double, Double>? = getLastLocationFix(maxAgeMs)?.let { Pair(it.latitude, it.longitude) }

    @SuppressLint("MissingPermission")
    suspend fun getLastLocationFix(
        maxAgeMs: Long = DEFAULT_INTERACTIVE_CACHE_MAX_AGE_MS
    ): LocationFix? =
        suspendCancellableCoroutine { continuation ->
            if (!hasPermission()) {
                continuation.resume(null)
                return@suspendCancellableCoroutine
            }
            fusedClient.lastLocation
                .addOnSuccessListener { location ->
                    val fix = location?.takeIf {
                        isValidCoords(it.latitude, it.longitude) && isFreshEnough(it, maxAgeMs)
                    }?.toLocationFix()
                    continuation.resume(fix)
                }
                .addOnFailureListener { continuation.resumeWithException(it) }
                .addOnCanceledListener { continuation.cancel() }
        }

    @SuppressLint("MissingPermission")
    private suspend fun requestCurrentLocationFix(
        priority: Int,
        maxUpdateAgeMs: Long,
        durationMs: Long
    ): LocationFix? {
        if (!hasPermission()) return null
        return withTimeoutOrNull(durationMs + 2_000L) {
            suspendCancellableCoroutine { continuation ->
                val request = CurrentLocationRequest.Builder()
                    .setPriority(priority)
                    .setMaxUpdateAgeMillis(maxUpdateAgeMs)
                    .setDurationMillis(durationMs)
                    .build()
                val cts = CancellationTokenSource()
                continuation.invokeOnCancellation { cts.cancel() }

                fusedClient.getCurrentLocation(request, cts.token)
                    .addOnSuccessListener { location ->
                        val fix = location?.takeIf { isValidCoords(it.latitude, it.longitude) }?.toLocationFix()
                        if (continuation.isActive) {
                            continuation.resume(fix)
                        }
                    }
                    .addOnFailureListener { exc ->
                        Log.w(TAG, "getCurrentLocation failed", exc)
                        if (continuation.isActive) {
                            continuation.resume(null)
                        }
                    }
                    .addOnCanceledListener {
                        if (continuation.isActive) {
                            continuation.resume(null)
                        }
                    }
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun getFrameworkLastKnownLocationFix(
        maxAgeMs: Long = DEFAULT_INTERACTIVE_CACHE_MAX_AGE_MS
    ): LocationFix? {
        if (!hasPermission()) return null
        val manager = appContext.getSystemService(Context.LOCATION_SERVICE) as? LocationManager
            ?: return null
        val providers = listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)
        var best: Location? = null
        for (provider in providers) {
            val loc = runCatching { manager.getLastKnownLocation(provider) }.getOrNull() ?: continue
            if (!isValidCoords(loc.latitude, loc.longitude) || !isFreshEnough(loc, maxAgeMs)) continue
            if (best == null || loc.time > best.time) {
                best = loc
            }
        }
        return best?.toLocationFix()
    }

    private fun Location.toLocationFix(): LocationFix? = fromAndroidLocation(this)

    private fun isFreshEnough(location: Location, maxAgeMs: Long): Boolean =
        isLocationFresh(
            fixElapsedRealtimeNanos = location.elapsedRealtimeNanos,
            nowElapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos(),
            fixWallTimeMs = location.time,
            nowWallTimeMs = System.currentTimeMillis(),
            maxAgeMs = maxAgeMs
        )

    /**
     * Stream location updates. The caller is responsible for stopping collection
     * (e.g. inside a WorkManager coroutine worker).
     */
    @SuppressLint("MissingPermission")
    fun locationUpdates(intervalMs: Long = 30_000L): Flow<Pair<Double, Double>> = callbackFlow {
        if (!hasPermission()) {
            close(SecurityException("Location permission not granted"))
            return@callbackFlow
        }

        val request = LocationRequest.Builder(Priority.PRIORITY_BALANCED_POWER_ACCURACY, intervalMs)
            .setMinUpdateIntervalMillis(intervalMs / 2)
            .build()

        val callback = object : LocationCallback() {
            override fun onLocationResult(result: LocationResult) {
                result.lastLocation?.let {
                    if (isValidCoords(it.latitude, it.longitude)) {
                        trySend(Pair(it.latitude, it.longitude))
                    }
                }
            }
        }

        fusedClient.requestLocationUpdates(
            request,
            callback,
            Looper.getMainLooper()
        )

        awaitClose {
            fusedClient.removeLocationUpdates(callback)
        }
    }

    companion object {
        private const val TAG = "LocationTracker"
        internal const val DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS = 2L * 60_000L // 2 minutes
        internal const val DEFAULT_INTERACTIVE_CACHE_MAX_AGE_MS = 5L * 60_000L // 5 minutes

        internal const val PRECISE_ACCURACY_THRESHOLD_METERS = 50f

        fun classifyPrecision(provider: String?, accuracyMeters: Float?): String {
            if (accuracyMeters != null && accuracyMeters >= 0f) {
                return if (accuracyMeters <= PRECISE_ACCURACY_THRESHOLD_METERS) "precise" else "approximate"
            }
            return when (provider?.trim()?.lowercase()) {
                "gps" -> "precise"
                "network", "cell", "wifi" -> "approximate"
                else -> "unknown"
            }
        }

        internal fun isLocationFresh(
            fixElapsedRealtimeNanos: Long,
            nowElapsedRealtimeNanos: Long,
            fixWallTimeMs: Long,
            nowWallTimeMs: Long,
            maxAgeMs: Long
        ): Boolean {
            if (maxAgeMs <= 0L) return false
            if (fixElapsedRealtimeNanos > 0L && nowElapsedRealtimeNanos >= fixElapsedRealtimeNanos) {
                return (nowElapsedRealtimeNanos - fixElapsedRealtimeNanos) / 1_000_000L <= maxAgeMs
            }
            if (fixWallTimeMs > 0L && nowWallTimeMs >= fixWallTimeMs) {
                return (nowWallTimeMs - fixWallTimeMs) <= maxAgeMs
            }
            return false
        }

        fun fromAndroidLocation(location: Location): LocationFix? {
            if (!isValidCoords(location.latitude, location.longitude)) return null
            val acc = if (location.hasAccuracy()) location.accuracy else null
            val src = location.provider?.lowercase() ?: "fused"
            return LocationFix(
                latitude = location.latitude,
                longitude = location.longitude,
                accuracyMeters = acc,
                source = src,
                precision = classifyPrecision(src, acc)
            )
        }

        private fun isValidCoords(lat: Double, lon: Double): Boolean {
            return lat.isFinite() && lon.isFinite() && (lat != 0.0 || lon != 0.0)
        }
    }
}
