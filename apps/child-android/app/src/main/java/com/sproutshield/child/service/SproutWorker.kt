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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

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

        // 1. Sync policy even when locked/screen-off so notifications and unlock scans use fresh rules.
        repository.syncPolicy().onSuccess { response ->
            val policy = PolicyCache.persistAndUpdate(applicationContext, response)
            Log.i(TAG, "Policy synced (version ${policy.version})")
        }.onFailure {
            Log.e(TAG, "Policy sync failed", it)
        }

        SproutVpnService.startIfEnabledAndPrepared(applicationContext)

        val powerManager = applicationContext.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val keyguardManager = applicationContext.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        val isScreenOff = powerManager != null && !powerManager.isInteractive
        val isLocked = keyguardManager != null && keyguardManager.isKeyguardLocked
        if (isScreenOff || isLocked) {
            maybePostIdleLocation()
            return@withContext Result.success()
        }

        // 2. Post location (best-effort)
        try {
            if (locationTracker.hasPermission()) {
                val coords = locationTracker.getCurrentOrLastLocation(preferFresh = true)
                if (coords != null) {
                    repository.postLocation(coords.first, coords.second).onFailure { error ->
                        Log.e(TAG, "Location upload failed", error)
                    }
                } else {
                    Log.w(TAG, "Location permission granted but no GPS fix available")
                }
            } else {
                Log.w(TAG, "Location permission not granted")
            }
        } catch (e: Exception) {
            Log.e(TAG, "Location read failed", e)
        }

        // 3. Upload app usage sessions (best-effort)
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

        // 4. Check if accessibility protection was turned off since last run
        checkAccessibilityTamper()

        // 5. Flush any queued alerts that could not be sent while offline.
        AlertReporter.getInstance(applicationContext).flush()

        // 6. Check-in heartbeat with live protection status
        repository.checkIn(ProtectionMonitor.collectStatus(applicationContext)).onFailure {
            Log.e(TAG, "Check-in failed", it)
        }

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
     * When the phone is locked or screen-off (e.g., in a school bag), skip heavy sync/ML
     * work and only send a passive cached location at most once per hour.
     */
    private suspend fun maybePostIdleLocation() {
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val lastSent = prefs.getLong(KEY_LAST_IDLE_LOCATION_AT, 0L)
        if (now - lastSent < IDLE_LOCATION_INTERVAL_MS) {
            Log.d(TAG, "Screen off/locked and within idle location cooldown; skipping")
            return
        }

        try {
            if (locationTracker.hasPermission()) {
                locationTracker.getCurrentOrLastLocation(preferFresh = false)?.let { (lat, lon) ->
                    repository.postLocation(lat, lon).onSuccess {
                        prefs.edit().putLong(KEY_LAST_IDLE_LOCATION_AT, now).apply()
                    }.onFailure { error ->
                        Log.e(TAG, "Idle location upload failed", error)
                    }
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "Idle location read failed", e)
        }
    }

    companion object {
        private const val TAG = "SproutWorker"
        private const val WORK_NAME = "sproutshield_periodic_sync"
        private const val VERSION_CHECK_IN_WORK_NAME = "sproutshield_version_checkin"
        private const val KEY_CHECK_IN_ONLY = "check_in_only"
        private const val MAX_VERSION_CHECK_IN_ATTEMPTS = 5
        private const val PREFS_NAME = "sproutshield_worker_prefs"
        private const val KEY_LAST_IDLE_LOCATION_AT = "last_idle_location_at"
        private const val IDLE_LOCATION_INTERVAL_MS = 60L * 60L * 1000L // 1 hour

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
