package com.sproutshield.child.service

import android.content.Context
import android.util.Log
import com.sproutshield.child.data.local.AppDatabase
import com.sproutshield.child.data.local.PendingLocation
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.model.LocationRequest
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.time.Instant

/**
 * Durable on-device queue for location fixes captured while offline or when upload fails.
 *
 * Flushes chronologically in batches when connectivity returns.
 */
class LocationQueue private constructor(context: Context) {

    private val appContext = context.applicationContext
    private val dao = AppDatabase.getInstance(appContext).pendingLocationDao()
    private val storage = SecureStorage.getInstance(appContext)
    private val mutex = Mutex()

    suspend fun enqueue(fix: LocationFix, recordedAtMs: Long = System.currentTimeMillis()) {
        mutex.withLock {
            val now = System.currentTimeMillis()
            dao.insert(
                PendingLocation(
                    latitude = fix.latitude,
                    longitude = fix.longitude,
                    accuracyMeters = fix.accuracyMeters,
                    source = fix.source,
                    precision = fix.precision,
                    recordedAt = recordedAtMs
                )
            )
            dao.deleteOlderThan(now - MAX_AGE_MS)
            dao.trimToLatest(MAX_QUEUE_SIZE)
        }
    }

    /**
     * Upload queued location points in chronological order.
     * Returns the number of points accepted/uploaded in this run.
     */
    suspend fun flush(): Int = mutex.withLock {
        if (!storage.isPaired || !SproutWorker.hasUsableInternet(appContext)) {
            return@withLock 0
        }

        val repository = ChildRepository.getInstance(appContext)
        var uploaded = 0
        while (true) {
            val batch = dao.oldest(BATCH_SIZE)
            if (batch.isEmpty()) break

            val requests = batch.map { item ->
                LocationRequest(
                    latitude = item.latitude,
                    longitude = item.longitude,
                    accuracyMeters = item.accuracyMeters,
                    source = item.source,
                    precision = item.precision,
                    recordedAt = Instant.ofEpochMilli(item.recordedAt).toString()
                )
            }

            val result = repository.postLocationBatch(requests)
            if (result.isSuccess) {
                dao.deleteByIds(batch.map { it.id })
                uploaded += batch.size
            } else {
                Log.w(TAG, "Location batch flush failed; ${batch.size} points remain queued", result.exceptionOrNull())
                break
            }
        }
        uploaded
    }

    companion object {
        private const val TAG = "LocationQueue"
        internal const val MAX_QUEUE_SIZE = 500
        internal const val BATCH_SIZE = 50
        internal const val MAX_AGE_MS = 7L * 24L * 60L * 60L * 1000L

        @Volatile
        private var instance: LocationQueue? = null

        fun getInstance(context: Context): LocationQueue {
            return instance ?: synchronized(this) {
                instance ?: LocationQueue(context.applicationContext).also { instance = it }
            }
        }
    }
}
