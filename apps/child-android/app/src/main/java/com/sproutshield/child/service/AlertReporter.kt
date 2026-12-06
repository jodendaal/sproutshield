package com.sproutshield.child.service

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import com.sproutshield.child.data.local.AppDatabase
import com.sproutshield.child.data.local.PendingAlert
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Queues alerts locally and flushes them to the parent dashboard when online.
 *
 * If the device has no network connectivity, alerts are stored in a Room
 * database and retried later. Threats are never lost just because the child
 * device was offline.
 */
class AlertReporter(context: Context) {

    private val appContext = context.applicationContext
    private val repository = ChildRepository.getInstance(appContext)
    private val database = AppDatabase.getInstance(appContext)
    private val connectivityManager = appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /**
     * Report an alert asynchronously.
     *
     * If the network is available, the alert is sent immediately. Otherwise it
     * is queued and flushed later.
     */
    fun report(
        category: String,
        severity: String,
        summary: String,
        details: String? = null,
        confidence: Float? = null,
        feedbackText: String? = null
    ) {
        scope.launch {
            val sent = if (isOnline()) repository.sendAlert(
                AlertRequest(category, severity, summary, details, confidence)
            ).getOrNull() else null
            if (sent != null || queueAlert(category, severity, summary, details, confidence)) {
                InteractiveFeedback.capture(appContext, category, severity, feedbackText, sent?.id)
            }
        }
    }

    /**
     * Flush any queued alerts to the server. Call this when connectivity is
     * restored or during periodic sync.
     */
    fun flush() {
        scope.launch {
            if (!isOnline()) return@launch

            val dao = database.pendingAlertDao()
            // Prune alerts older than 7 days to keep the queue bounded.
            dao.deleteOlderThan(System.currentTimeMillis() - ALERT_TTL_MS)

            var alert = dao.oldest(1).firstOrNull() ?: return@launch
            while (true) {
                val result = repository.sendAlert(
                    AlertRequest(alert.category, alert.severity, alert.summary, alert.details, alert.confidence)
                )
                if (result.isSuccess) {
                    dao.delete(alert.id)
                } else {
                    // Stop flushing if the server is unreachable; retry next time.
                    break
                }
                alert = dao.oldest(1).firstOrNull() ?: break
            }
        }
    }

    private suspend fun queueAlert(
        category: String,
        severity: String,
        summary: String,
        details: String?,
        confidence: Float?
    ): Boolean =
        try {
            database.pendingAlertDao().insert(
                PendingAlert(
                    category = category,
                    severity = severity,
                    summary = summary,
                    details = details,
                    confidence = confidence
                )
            )
            Log.i(TAG, "Alert queued for later delivery: $summary")
            true
        } catch (e: Throwable) {
            Log.e(TAG, "Failed to queue alert: $summary", e)
            false
        }

    private fun isOnline(): Boolean {
        val network = connectivityManager.activeNetwork ?: return false
        val capabilities = connectivityManager.getNetworkCapabilities(network) ?: return false
        return capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) &&
            capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    companion object {
        private const val TAG = "AlertReporter"
        private const val ALERT_TTL_MS = 7L * 24 * 60 * 60 * 1000

        @Volatile
        private var instance: AlertReporter? = null

        fun getInstance(context: Context): AlertReporter {
            return instance ?: synchronized(this) {
                instance ?: AlertReporter(context.applicationContext).also { instance = it }
            }
        }
    }
}
