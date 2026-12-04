package com.sproutshield.child.service

import android.app.KeyguardManager
import android.content.Context
import android.os.PowerManager
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.model.toPolicy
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

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        if (!storage.isPaired) {
            Log.i(TAG, "Device not paired yet; skipping sync")
            return@withContext Result.retry()
        }

        val powerManager = applicationContext.getSystemService(Context.POWER_SERVICE) as? PowerManager
        val keyguardManager = applicationContext.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        val isScreenOff = powerManager != null && !powerManager.isInteractive
        val isLocked = keyguardManager != null && keyguardManager.isKeyguardLocked
        if (isScreenOff || isLocked) {
            Log.d(TAG, "Device screen is off or locked; skipping background sync")
            return@withContext Result.success()
        }

        // 1. Sync policy
        repository.syncPolicy().onSuccess { response ->
            val policy = response.toPolicy()
            PolicyCache.update(policy)
            Log.i(TAG, "Policy synced (version ${policy.version})")
        }.onFailure {
            Log.e(TAG, "Policy sync failed", it)
        }

        // 2. Post location (best-effort)
        try {
            if (locationTracker.hasPermission()) {
                locationTracker.getLastLocation()?.let { (lat, lon) ->
                    repository.postLocation(lat, lon).onFailure { error ->
                        Log.e(TAG, "Location upload failed", error)
                    }
                }
            } else {
                Log.w(TAG, "Location permission not granted")
            }
        } catch (e: Exception) {
            Log.e(TAG, "Location read failed", e)
        }

        // 3. Flush any queued alerts that could not be sent while offline.
        AlertReporter.getInstance(applicationContext).flush()

        // 4. Check-in heartbeat
        repository.checkIn().onFailure {
            Log.e(TAG, "Check-in failed", it)
        }

        // We return success even on partial failures so WorkManager does not
        // treat a transient backend outage as a permanent failure.
        Result.success()
    }

    companion object {
        private const val TAG = "SproutWorker"
        private const val WORK_NAME = "sproutshield_periodic_sync"

        /** Schedule the periodic sync if it is not already scheduled. */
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
        }
    }
}
