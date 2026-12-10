package com.sproutshield.child.service

import android.app.KeyguardManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.PowerManager
import android.provider.Settings
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.repository.ApiException
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

internal enum class LocationSyncOutcome {
    UPLOADED_MOVED_OR_NEW,
    UPLOADED_HEARTBEAT,
    QUEUED_OFFLINE,
    SKIPPED_STATIONARY,
    UNAVAILABLE
}

/**
 * Periodic worker that keeps the device in sync with the SproutShield backend.
 *
 * Each run:
 * - fetches the latest policy and caches it in memory for the accessibility service
 * - obtains the current location and uploads it
 * - sends a check-in heartbeat
 *
 * The work is enqueued when the app starts and after a successful pairing.
 */
class SproutWorker(
    context: Context,
    params: WorkerParameters
) : CoroutineWorker(context, params) {

    private val repository = ChildRepository.getInstance(context)
    private val storage = SecureStorage.getInstance(context)
    private val locationTracker = LocationTracker(context)
    private val screenTimeTracker = ScreenTimeTracker(context)

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val checkInOnly = inputData.getBoolean(KEY_CHECK_IN_ONLY, false)
        val locationSyncOnly = inputData.getBoolean(KEY_LOCATION_SYNC_ONLY, false)
        if (!storage.isPaired) {
            if (checkInOnly || locationSyncOnly) {
                Log.i(TAG, "Device not paired yet; skipping one-shot sync")
                return@withContext Result.success()
            }
            Log.i(TAG, "Device not paired yet; skipping sync")
            return@withContext Result.retry()
        }

        if (checkInOnly) {
            return@withContext runPostUpdateCheckIn()
        }

        if (locationSyncOnly) {
            syncLocationBestEffort(applicationContext, preferFresh = true)
            return@withContext Result.success()
        }

        val powerManager = applicationContext.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val keyguardManager = applicationContext.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        val isScreenOff = powerManager != null && !powerManager.isInteractive
        val isLocked = keyguardManager != null && keyguardManager.isKeyguardLocked
        if (isScreenOff || isLocked) {
            maybeRunIdleSync()
            return@withContext Result.success()
        }

        resetIdleBackoff(applicationContext)

        // 1. Check-in heartbeat first so the server returns the current policy_etag.
        var checkInPolicyEtag: String? = null
        repository.checkIn(ProtectionMonitor.collectStatus(applicationContext)).onSuccess { res ->
            checkInPolicyEtag = res.policyEtag
        }.onFailure {
            Log.e(TAG, "Check-in failed", it)
        }

        // 2. Sync policy only when ETag changed (or no cached policy exists yet).
        val cachedEtag = storage.cachedPolicyEtag
        val hasCachedPolicy = !storage.cachedPolicyJson.isNullOrEmpty()
        if (checkInPolicyEtag != null && checkInPolicyEtag == cachedEtag && hasCachedPolicy) {
            Log.d(TAG, "Policy unchanged (etag=$cachedEtag); skipping GET /policy")
        } else {
            repository.syncPolicyIfChanged().onSuccess { response ->
                if (response != null) {
                    val policy = PolicyCache.persistAndUpdate(applicationContext, response)
                    Log.i(TAG, "Policy synced (version ${policy.version})")
                } else {
                    Log.d(TAG, "Policy unchanged (304 Not Modified)")
                }
            }.onFailure {
                Log.e(TAG, "Policy sync failed", it)
            }
        }

        SproutVpnService.startIfEnabledAndPrepared(applicationContext)

        // 3. Post balanced-power location (skipping redundant uploads <30m within 1h)
        syncLocationBestEffort(applicationContext, preferFresh = true)

        // 4. Upload app usage sessions (best-effort)
        try {
            if (screenTimeTracker.hasUsageStatsPermission()) {
                val batch = screenTimeTracker.collectPendingUsage()
                if (batch.entries.isNotEmpty()) {
                    repository.postUsage(batch.entries).onSuccess {
                        screenTimeTracker.markSynced(batch.windowEndMs)
                        Log.i(TAG, "Uploaded ${batch.entries.size} usage entries")
                    }.onFailure { error ->
                        Log.e(TAG, "Usage upload failed", error)
                    }
                } else {
                    screenTimeTracker.markSynced(batch.windowEndMs)
                }
            } else {
                Log.w(TAG, "Usage stats permission not granted")
            }
        } catch (e: Exception) {
            Log.e(TAG, "Usage read failed", e)
        }

        // 5. Check if accessibility protection was turned off since last run
        checkAccessibilityTamper()

        // 6. Flush any queued alerts that could not be sent while offline.
        AlertReporter.getInstance(applicationContext).flush()

        // We return success even on partial failures so WorkManager does not
        // treat a transient backend outage as a permanent failure.
        Result.success()
    }

    /**
     * Immediately report the newly installed app version (and refresh in-memory policy)
     * without deferring on lock or screen-off state.
     */
    private suspend fun runPostUpdateCheckIn(): Result {
        val currentStamp = ChildRepository.currentVersionStamp()
        if (storage.lastCheckedInVersion == currentStamp) {
            return Result.success()
        }

        // Refresh in-memory policy (best-effort) since updating restarts the app process.
        repository.syncPolicy().onSuccess { response ->
            val policy = PolicyCache.persistAndUpdate(applicationContext, response)
            Log.i(TAG, "Post-update policy synced (version ${policy.version})")
        }.onFailure {
            Log.w(TAG, "Post-update policy sync failed (continuing to check-in)", it)
        }

        return repository.checkIn(ProtectionMonitor.collectStatus(applicationContext)).fold(
            onSuccess = {
                Log.i(TAG, "Post-update check-in succeeded (v${BuildConfig.VERSION_NAME})")
                Result.success()
            },
            onFailure = { error ->
                Log.e(TAG, "Post-update check-in failed", error)
                if (shouldRetryVersionCheckIn(error, runAttemptCount)) Result.retry() else Result.failure()
            }
        )
    }

    private fun checkAccessibilityTamper() {
        val prefs = applicationContext.getSharedPreferences(
            SproutAccessibilityService.TAMPER_PREFS,
            Context.MODE_PRIVATE
        )
        if (!prefs.getBoolean(SproutAccessibilityService.KEY_ACCESSIBILITY_WAS_ENABLED, false)) {
            return
        }

        val enabledServices = Settings.Secure.getString(
            applicationContext.contentResolver,
            Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ) ?: ""
        val isStillEnabled = enabledServices.contains(applicationContext.packageName, ignoreCase = true)

        if (isStillEnabled) {
            prefs.edit().putBoolean(SproutAccessibilityService.KEY_ACCESSIBILITY_DISABLED_ALERTED, false).apply()
        } else if (!prefs.getBoolean(SproutAccessibilityService.KEY_ACCESSIBILITY_DISABLED_ALERTED, false)) {
            prefs.edit().putBoolean(SproutAccessibilityService.KEY_ACCESSIBILITY_DISABLED_ALERTED, true).apply()
            AlertReporter.getInstance(applicationContext).report(
                category = "tamper",
                severity = "high",
                summary = "SproutShield accessibility service is turned off",
                details = "Detected during periodic check while protection was previously enabled."
            )
        }
    }

    /**
     * When the phone is locked or screen-off (e.g., in a school bag or pocket):
     * - While moving (>=30m), checks on every 15-minute tick (14m interval) to catch arrivals.
     * - Once stationary or unable to reach the network/location, backs off 14m -> 30m -> 60m.
     * - Skips location and network calls immediately when internet is not validated.
     */
    private suspend fun maybeRunIdleSync() {
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val stationaryStreak = prefs.getInt(KEY_IDLE_STATIONARY_STREAK, 0)
        val lastIdleSync = prefs.getLong(KEY_LAST_IDLE_SYNC_AT, 0L)
        val requiredInterval = computeIdleSyncIntervalMs(stationaryStreak)
        if (lastIdleSync > 0L && now - lastIdleSync < requiredInterval) {
            Log.d(TAG, "Screen off/locked and within idle sync cooldown (${requiredInterval / 60_000L}m); skipping")
            return
        }

        val outcome = syncLocationBestEffort(applicationContext, preferFresh = false)
        val movedOrFirst = outcome == LocationSyncOutcome.UPLOADED_MOVED_OR_NEW ||
            outcome == LocationSyncOutcome.QUEUED_OFFLINE
        val nextStreak = nextStationaryStreak(stationaryStreak, movedOrFirstFix = movedOrFirst)

        if (!hasUsableInternet(applicationContext)) {
            prefs.edit()
                .putLong(KEY_LAST_IDLE_SYNC_AT, now)
                .putInt(KEY_IDLE_STATIONARY_STREAK, nextStreak)
                .apply()
            Log.d(TAG, "No validated internet while screen off; idle streak=$nextStreak")
            return
        }

        val lastIdlePolicySync = prefs.getLong(KEY_LAST_IDLE_POLICY_SYNC_AT, 0L)
        val editor = prefs.edit()
        if (now - lastIdlePolicySync >= IDLE_MAX_BACKOFF_MS) {
            editor.putLong(KEY_LAST_IDLE_POLICY_SYNC_AT, now)
            repository.syncPolicyIfChanged().onSuccess { response ->
                if (response != null) {
                    val policy = PolicyCache.persistAndUpdate(applicationContext, response)
                    Log.i(TAG, "Idle policy synced (version ${policy.version})")
                }
            }.onFailure {
                Log.e(TAG, "Idle policy sync failed", it)
            }
        }

        SproutVpnService.startIfEnabledAndPrepared(applicationContext)

        editor
            .putLong(KEY_LAST_IDLE_SYNC_AT, now)
            .putInt(KEY_IDLE_STATIONARY_STREAK, nextStreak)
            .apply()
    }

    companion object {
        private const val TAG = "SproutWorker"
        private const val WORK_NAME = "sproutshield_periodic_sync"
        private const val VERSION_CHECK_IN_WORK_NAME = "sproutshield_version_checkin"
        private const val NETWORK_TRANSITION_WORK_NAME = "sproutshield_network_location_sync"
        private const val KEY_CHECK_IN_ONLY = "check_in_only"
        private const val KEY_LOCATION_SYNC_ONLY = "location_sync_only"
        private const val MAX_VERSION_CHECK_IN_ATTEMPTS = 5
        private const val PREFS_NAME = "sproutshield_worker_prefs"
        private const val KEY_LAST_IDLE_SYNC_AT = "last_idle_sync_at"
        private const val KEY_LAST_IDLE_POLICY_SYNC_AT = "last_idle_policy_sync_at"
        private const val KEY_IDLE_STATIONARY_STREAK = "idle_stationary_streak"
        private const val KEY_LAST_LOC_LAT = "last_loc_lat"
        private const val KEY_LAST_LOC_LON = "last_loc_lon"
        private const val KEY_LAST_LOC_SENT_AT = "last_loc_sent_at"
        private const val KEY_LAST_LOC_CHECKED_AT = "last_loc_checked_at"
        internal const val IDLE_ACTIVE_INTERVAL_MS = 14L * 60L * 1000L
        internal const val IDLE_WARM_BACKOFF_MS = 30L * 60L * 1000L
        internal const val IDLE_MAX_BACKOFF_MS = 60L * 60L * 1000L
        internal const val ACTIVE_SCREEN_LOCATION_INTERVAL_MS = 5L * 60L * 1000L
        internal const val HIGH_DETAIL_ACTIVE_INTERVAL_MS = 2L * 60L * 1000L
        internal const val WIFI_TRANSITION_COOLDOWN_MS = 2L * 60L * 1000L
        internal const val CELL_INTERACTIVE_TRANSITION_COOLDOWN_MS = 3L * 60L * 1000L
        internal const val CELL_LOCKED_TRANSITION_COOLDOWN_MS = 15L * 60L * 1000L
        private const val LOCATION_HEARTBEAT_MS = 60L * 60L * 1000L // 1 hour
        private const val MIN_LOCATION_DISPLACEMENT_METERS = 30.0
        private const val HIGH_DETAIL_DISPLACEMENT_METERS = 15.0
        private val locationSyncMutex = Mutex()

        internal fun effectiveDisplacementMeters(highDetailTrail: Boolean): Double =
            if (highDetailTrail) HIGH_DETAIL_DISPLACEMENT_METERS else MIN_LOCATION_DISPLACEMENT_METERS

        internal fun effectiveActiveLocationIntervalMs(highDetailTrail: Boolean): Long =
            if (highDetailTrail) HIGH_DETAIL_ACTIVE_INTERVAL_MS else ACTIVE_SCREEN_LOCATION_INTERVAL_MS

        internal fun computeIdleSyncIntervalMs(stationaryStreak: Int): Long = when {
            stationaryStreak <= 0 -> IDLE_ACTIVE_INTERVAL_MS
            stationaryStreak == 1 -> IDLE_WARM_BACKOFF_MS
            else -> IDLE_MAX_BACKOFF_MS
        }

        internal fun nextStationaryStreak(currentStreak: Int, movedOrFirstFix: Boolean): Int =
            if (movedOrFirstFix) 0 else (currentStreak.coerceAtLeast(0) + 1).coerceAtMost(3)

        internal fun shouldTriggerNetworkLocationSync(
            isPaired: Boolean,
            isValidatedInternet: Boolean,
            networkChanged: Boolean,
            isWifi: Boolean,
            isInteractiveUnlocked: Boolean,
            elapsedSinceLastTriggerMs: Long
        ): Boolean {
            if (!isPaired || !isValidatedInternet || !networkChanged) return false
            val cooldown = when {
                isWifi -> WIFI_TRANSITION_COOLDOWN_MS
                isInteractiveUnlocked -> CELL_INTERACTIVE_TRANSITION_COOLDOWN_MS
                else -> CELL_LOCKED_TRANSITION_COOLDOWN_MS
            }
            return elapsedSinceLastTriggerMs >= cooldown
        }

        internal fun hasUsableInternet(context: Context): Boolean {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
                ?: return false
            val network = cm.activeNetwork ?: return false
            val caps = cm.getNetworkCapabilities(network) ?: return false
            return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        }

        fun getLastLocationCheckedAt(context: Context): Long =
            context.applicationContext
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .getLong(KEY_LAST_LOC_CHECKED_AT, 0L)

        fun resetIdleBackoff(context: Context) {
            val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            if (prefs.getInt(KEY_IDLE_STATIONARY_STREAK, 0) != 0) {
                prefs.edit().putInt(KEY_IDLE_STATIONARY_STREAK, 0).apply()
            }
        }

        fun recordUploadedLocation(
            context: Context,
            lat: Double,
            lon: Double,
            nowMs: Long = System.currentTimeMillis()
        ) {
            context.applicationContext
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .edit()
                .putFloat(KEY_LAST_LOC_LAT, lat.toFloat())
                .putFloat(KEY_LAST_LOC_LON, lon.toFloat())
                .putLong(KEY_LAST_LOC_SENT_AT, nowMs)
                .putLong(KEY_LAST_LOC_CHECKED_AT, nowMs)
                .putInt(KEY_IDLE_STATIONARY_STREAK, 0)
                .apply()
        }

        internal suspend fun syncLocationBestEffort(
            context: Context,
            preferFresh: Boolean = true
        ): LocationSyncOutcome = locationSyncMutex.withLock {
            val appContext = context.applicationContext
            if (!SecureStorage.getInstance(appContext).isPaired) {
                return@withLock LocationSyncOutcome.UNAVAILABLE
            }
            val tracker = LocationTracker(appContext)
            if (!tracker.hasPermission()) {
                Log.w(TAG, "Location permission not granted")
                return@withLock LocationSyncOutcome.UNAVAILABLE
            }

            val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            prefs.edit().putLong(KEY_LAST_LOC_CHECKED_AT, System.currentTimeMillis()).apply()

            val highDetail = PolicyCache.current().locationSettings.highDetailTrail
            val fix = try {
                tracker.getCurrentOrLastLocationFix(preferFresh = preferFresh, highAccuracy = highDetail)
            } catch (e: Exception) {
                Log.e(TAG, "Location read failed", e)
                null
            } ?: return@withLock LocationSyncOutcome.UNAVAILABLE

            processLocationFixLocked(appContext, fix, System.currentTimeMillis(), forceUpload = false)
        }

        internal suspend fun handlePassiveOrGeofenceFix(
            context: Context,
            fix: LocationFix,
            recordedAtMs: Long = System.currentTimeMillis(),
            forceUpload: Boolean = false
        ): LocationSyncOutcome = locationSyncMutex.withLock {
            val appContext = context.applicationContext
            if (!SecureStorage.getInstance(appContext).isPaired) {
                return@withLock LocationSyncOutcome.UNAVAILABLE
            }
            val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            prefs.edit().putLong(KEY_LAST_LOC_CHECKED_AT, System.currentTimeMillis()).apply()
            processLocationFixLocked(appContext, fix, recordedAtMs, forceUpload)
        }

        private suspend fun processLocationFixLocked(
            appContext: Context,
            fix: LocationFix,
            recordedAtMs: Long,
            forceUpload: Boolean
        ): LocationSyncOutcome {
            val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            val highDetail = PolicyCache.current().locationSettings.highDetailTrail
            val hasLast = prefs.contains(KEY_LAST_LOC_LAT) && prefs.contains(KEY_LAST_LOC_LON)
            val lastLat = if (hasLast) prefs.getFloat(KEY_LAST_LOC_LAT, 0f).toDouble() else null
            val lastLon = if (hasLast) prefs.getFloat(KEY_LAST_LOC_LON, 0f).toDouble() else null
            val lastSentAt = prefs.getLong(KEY_LAST_LOC_SENT_AT, 0L)
            val minDisp = effectiveDisplacementMeters(highDetail)

            val movedOrFirst = lastLat == null || lastLon == null || lastSentAt <= 0L ||
                distanceMeters(lastLat, lastLon, fix.latitude, fix.longitude) >= minDisp

            val online = hasUsableInternet(appContext)
            if (!forceUpload && !shouldUploadLocation(fix.latitude, fix.longitude, recordedAtMs, lastLat, lastLon, lastSentAt, minDisp)) {
                if (online) {
                    LocationQueue.getInstance(appContext).flush()
                }
                Log.d(TAG, "Location unchanged (<${minDisp.toInt()}m) and within heartbeat; skipping upload")
                return LocationSyncOutcome.SKIPPED_STATIONARY
            }

            val queue = LocationQueue.getInstance(appContext)
            if (online) {
                queue.flush()
                var uploadedOutcome: LocationSyncOutcome? = null
                ChildRepository.getInstance(appContext).postLocation(
                    latitude = fix.latitude,
                    longitude = fix.longitude,
                    accuracyMeters = fix.accuracyMeters,
                    source = fix.source,
                    precision = fix.precision,
                    recordedAt = Instant.ofEpochMilli(recordedAtMs).toString()
                ).onSuccess {
                    val editor = prefs.edit()
                        .putFloat(KEY_LAST_LOC_LAT, fix.latitude.toFloat())
                        .putFloat(KEY_LAST_LOC_LON, fix.longitude.toFloat())
                        .putLong(KEY_LAST_LOC_SENT_AT, recordedAtMs)
                    if (movedOrFirst) {
                        editor.putInt(KEY_IDLE_STATIONARY_STREAK, 0)
                    }
                    editor.apply()
                    uploadedOutcome = if (movedOrFirst) {
                        LocationSyncOutcome.UPLOADED_MOVED_OR_NEW
                    } else {
                        LocationSyncOutcome.UPLOADED_HEARTBEAT
                    }
                }.onFailure { error ->
                    Log.w(TAG, "Location upload failed; queueing offline", error)
                }
                if (uploadedOutcome != null) {
                    return uploadedOutcome!!
                }
            }

            queue.enqueue(fix, recordedAtMs)
            val editor = prefs.edit()
                .putFloat(KEY_LAST_LOC_LAT, fix.latitude.toFloat())
                .putFloat(KEY_LAST_LOC_LON, fix.longitude.toFloat())
                .putLong(KEY_LAST_LOC_SENT_AT, recordedAtMs)
            if (movedOrFirst) {
                editor.putInt(KEY_IDLE_STATIONARY_STREAK, 0)
            }
            editor.apply()
            return LocationSyncOutcome.QUEUED_OFFLINE
        }

        fun enqueueNetworkTransitionLocationSync(context: Context) {
            val appContext = context.applicationContext
            resetIdleBackoff(appContext)
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = OneTimeWorkRequestBuilder<SproutWorker>()
                .setConstraints(constraints)
                .setInputData(workDataOf(KEY_LOCATION_SYNC_ONLY to true))
                .addTag(NETWORK_TRANSITION_WORK_NAME)
                .build()
            WorkManager.getInstance(appContext).enqueueUniqueWork(
                NETWORK_TRANSITION_WORK_NAME,
                ExistingWorkPolicy.KEEP,
                request
            )
        }

        internal fun distanceMeters(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val earthRadiusM = 6_371_000.0
            val dLat = Math.toRadians(lat2 - lat1)
            val dLon = Math.toRadians(lon2 - lon1)
            val a = sin(dLat / 2) * sin(dLat / 2) +
                cos(Math.toRadians(lat1)) * cos(Math.toRadians(lat2)) *
                sin(dLon / 2) * sin(dLon / 2)
            val c = 2 * atan2(sqrt(a), sqrt(1 - a))
            return earthRadiusM * c
        }

        internal fun shouldUploadLocation(
            lat: Double,
            lon: Double,
            nowMs: Long,
            lastLat: Double?,
            lastLon: Double?,
            lastSentAtMs: Long,
            minDisplacementMeters: Double = MIN_LOCATION_DISPLACEMENT_METERS
        ): Boolean {
            if (lastLat == null || lastLon == null || lastSentAtMs <= 0L) return true
            if (nowMs - lastSentAtMs >= LOCATION_HEARTBEAT_MS) return true
            return distanceMeters(lastLat, lastLon, lat, lon) >= minDisplacementMeters
        }

        internal fun shouldEnqueueVersionCheckIn(
            isPaired: Boolean,
            lastCheckedInVersion: String?,
            currentVersionStamp: String
        ): Boolean = isPaired && lastCheckedInVersion != currentVersionStamp

        internal fun shouldRetryVersionCheckIn(error: Throwable?, attemptCount: Int): Boolean {
            if (attemptCount >= MAX_VERSION_CHECK_IN_ATTEMPTS) return false
            if (error is ApiException && error.statusCode in 400..499 &&
                error.statusCode != 408 && error.statusCode != 429
            ) {
                return false
            }
            return true
        }

        /** Schedule the periodic sync and enqueue an immediate check-in if the app version changed. */
        fun schedule(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()

            val request = PeriodicWorkRequestBuilder<SproutWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .setInitialDelay(1, TimeUnit.MINUTES)
                .addTag(WORK_NAME)
                .build()

            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request
            )

            enqueueVersionCheckInIfNeeded(context)
        }

        /**
         * Enqueue an immediate one-shot check-in when the installed version has not yet
         * been reported to the backend (e.g. right after an APK update or initial pairing).
         */
        fun enqueueVersionCheckInIfNeeded(context: Context) {
            val storage = SecureStorage.getInstance(context)
            val currentStamp = ChildRepository.currentVersionStamp()
            if (!shouldEnqueueVersionCheckIn(storage.isPaired, storage.lastCheckedInVersion, currentStamp)) {
                return
            }

            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()

            val request = OneTimeWorkRequestBuilder<SproutWorker>()
                .setConstraints(constraints)
                .setInputData(workDataOf(KEY_CHECK_IN_ONLY to true))
                .addTag(VERSION_CHECK_IN_WORK_NAME)
                .build()

            WorkManager.getInstance(context).enqueueUniqueWork(
                VERSION_CHECK_IN_WORK_NAME,
                ExistingWorkPolicy.KEEP,
                request
            )
        }
    }
}
