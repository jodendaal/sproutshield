package com.sproutshield.child.service

import android.app.KeyguardManager
import android.content.Context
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
import com.sproutshield.child.service.AppInventoryCollector
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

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
        if (!storage.isPaired) {
            if (checkInOnly) {
                Log.i(TAG, "Device not paired yet; skipping post-update check-in")
                return@withContext Result.success()
            }
            Log.i(TAG, "Device not paired yet; skipping sync")
            return@withContext Result.retry()
        }

        if (checkInOnly) {
            return@withContext runPostUpdateCheckIn()
        }

        val powerManager = applicationContext.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val keyguardManager = applicationContext.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        val isScreenOff = powerManager != null && !powerManager.isInteractive
        val isLocked = keyguardManager != null && keyguardManager.isKeyguardLocked
        if (isScreenOff || isLocked) {
            maybeRunIdleSync()
            return@withContext Result.success()
        }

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
        try {
            if (locationTracker.hasPermission()) {
                val coords = locationTracker.getCurrentOrLastLocation(preferFresh = true, highAccuracy = false)
                if (coords != null) {
                    maybeUploadLocation(coords)
                } else {
                    Log.w(TAG, "Location permission granted but no location fix available")
                }
            } else {
                Log.w(TAG, "Location permission not granted")
            }
        } catch (e: Exception) {
            Log.e(TAG, "Location read failed", e)
        }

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

        // 5. Upload app inventory once per day (best-effort)
        try {
            uploadAppInventoryIfDue()
        } catch (e: Exception) {
            Log.e(TAG, "App inventory upload failed", e)
        }

        // 6. Check if accessibility protection was turned off since last run
        checkAccessibilityTamper()

        // 7. Flush any queued alerts that could not be sent while offline.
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
     * When the phone is locked or screen-off (e.g., in a school bag), back off all
     * background network & location work to at most once per hour.
     */
    private suspend fun maybeRunIdleSync() {
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val lastIdleSync = prefs.getLong(KEY_LAST_IDLE_SYNC_AT, 0L)
        if (now - lastIdleSync < IDLE_SYNC_INTERVAL_MS) {
            Log.d(TAG, "Screen off/locked and within idle sync cooldown; skipping radio wakeup")
            return
        }

        repository.syncPolicyIfChanged().onSuccess { response ->
            if (response != null) {
                val policy = PolicyCache.persistAndUpdate(applicationContext, response)
                Log.i(TAG, "Idle policy synced (version ${policy.version})")
            }
        }.onFailure {
            Log.e(TAG, "Idle policy sync failed", it)
        }

        SproutVpnService.startIfEnabledAndPrepared(applicationContext)

        try {
            if (locationTracker.hasPermission()) {
                locationTracker.getCurrentOrLastLocation(preferFresh = false, highAccuracy = false)?.let { coords ->
                    maybeUploadLocation(coords)
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Idle location read failed", e)
        }

        prefs.edit().putLong(KEY_LAST_IDLE_SYNC_AT, now).apply()
    }

    private suspend fun maybeUploadLocation(coords: Pair<Double, Double>) {
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val hasLast = prefs.contains(KEY_LAST_LOC_LAT) && prefs.contains(KEY_LAST_LOC_LON)
        val lastLat = if (hasLast) prefs.getFloat(KEY_LAST_LOC_LAT, 0f).toDouble() else null
        val lastLon = if (hasLast) prefs.getFloat(KEY_LAST_LOC_LON, 0f).toDouble() else null
        val lastSentAt = prefs.getLong(KEY_LAST_LOC_SENT_AT, 0L)

        if (!shouldUploadLocation(coords.first, coords.second, now, lastLat, lastLon, lastSentAt)) {
            Log.d(TAG, "Location unchanged (<30m) and within heartbeat; skipping upload")
            return
        }

        repository.postLocation(coords.first, coords.second).onSuccess {
            prefs.edit()
                .putFloat(KEY_LAST_LOC_LAT, coords.first.toFloat())
                .putFloat(KEY_LAST_LOC_LON, coords.second.toFloat())
                .putLong(KEY_LAST_LOC_SENT_AT, now)
                .apply()
        }.onFailure { error ->
            Log.e(TAG, "Location upload failed", error)
        }
    }

    private suspend fun uploadAppInventoryIfDue() {
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val lastUpload = prefs.getLong(KEY_LAST_APP_INVENTORY_UPLOAD_AT, 0L)
        if (now - lastUpload < APP_INVENTORY_UPLOAD_INTERVAL_MS) {
            Log.d(TAG, "App inventory uploaded recently; skipping")
            return
        }

        val inventory = AppInventoryCollector(applicationContext).collect()
        if (inventory.isEmpty()) {
            Log.d(TAG, "App inventory empty; skipping upload")
            return
        }

        repository.postAppInventory(inventory).onSuccess { response ->
            prefs.edit().putLong(KEY_LAST_APP_INVENTORY_UPLOAD_AT, now).apply()
            Log.i(TAG, "Uploaded ${response.count} app inventory items")
        }.onFailure { error ->
            Log.e(TAG, "App inventory upload failed", error)
        }
    }

    companion object {
        private const val TAG = "SproutWorker"
        private const val WORK_NAME = "sproutshield_periodic_sync"
        private const val VERSION_CHECK_IN_WORK_NAME = "sproutshield_version_checkin"
        private const val KEY_CHECK_IN_ONLY = "check_in_only"
        private const val MAX_VERSION_CHECK_IN_ATTEMPTS = 5
        private const val PREFS_NAME = "sproutshield_worker_prefs"
        private const val KEY_LAST_IDLE_SYNC_AT = "last_idle_sync_at"
        private const val KEY_LAST_LOC_LAT = "last_loc_lat"
        private const val KEY_LAST_LOC_LON = "last_loc_lon"
        private const val KEY_LAST_LOC_SENT_AT = "last_loc_sent_at"
        private const val KEY_LAST_APP_INVENTORY_UPLOAD_AT = "last_app_inventory_upload_at"
        private const val IDLE_SYNC_INTERVAL_MS = 60L * 60L * 1000L // 1 hour
        private const val LOCATION_HEARTBEAT_MS = 60L * 60L * 1000L // 1 hour
        private const val APP_INVENTORY_UPLOAD_INTERVAL_MS = 24L * 60L * 60L * 1000L // 24 hours
        private const val MIN_LOCATION_DISPLACEMENT_METERS = 30.0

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
            lastSentAtMs: Long
        ): Boolean {
            if (lastLat == null || lastLon == null || lastSentAtMs <= 0L) return true
            if (nowMs - lastSentAtMs >= LOCATION_HEARTBEAT_MS) return true
            return distanceMeters(lastLat, lastLon, lat, lon) >= MIN_LOCATION_DISPLACEMENT_METERS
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
