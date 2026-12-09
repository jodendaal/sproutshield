package com.sproutshield.child.service

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import com.sproutshield.child.data.local.AppDatabase
import com.sproutshield.child.data.local.PendingAlert
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.service.InteractiveFeedback
import com.sproutshield.child.service.PolicyCache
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
     * If the network is available and a raw [feedbackText] is provided, the server
     * LLM triage endpoint is used first so offline/local alerts can still be
     * verified by the model. Otherwise the alert is queued and retried later.
     */
    fun report(
        category: String,
        severity: String,
        summary: String,
        details: String? = null,
        confidence: Float? = null,
        source: String? = null,
        domain: String? = null,
        fingerprint: String? = null,
        feedbackText: String? = null,
        triageAlreadyAttempted: Boolean = false
    ) {
        scope.launch {
            if (shouldTriageFeedback(feedbackText)) {
                if (isOnline() && !triageAlreadyAttempted) {
                    val triage = postTriage(
                        text = feedbackText!!,
                        source = source ?: "unknown",
                        domain = domain,
                        localCategory = category,
                        localSeverity = severity,
                        localConfidence = confidence,
                        fingerprint = fingerprint
                    )
                    if (triage != null && triage.triaged) {
                        if (triage.alertCreated) {
                            InteractiveFeedback.capture(appContext, category, severity, feedbackText, triage.alertId)
                        }
                        // If the server suppressed the alert, respect that and do not queue.
                        return@launch
                    }
                }

                // Triage failed transiently, was rate-limited/cooldown, or device is offline:
                // queue locally for /triage retry instead of immediately posting an un-triaged local alert.
                queueAlert(category, severity, summary, details, confidence, source, domain, fingerprint, feedbackText)
                return@launch
            }

            val sent = if (isOnline()) repository.sendAlert(
                AlertRequest(category, severity, summary, details, confidence)
            ).getOrNull() else null
            if (sent != null || queueAlert(category, severity, summary, details, confidence, source, domain, fingerprint, feedbackText)) {
                InteractiveFeedback.capture(appContext, category, severity, feedbackText, sent?.id)
            }
        }
    }

    /**
     * Flush any queued alerts to the server. Call this when connectivity is
     * restored or during periodic sync.
     *
     * Queued items that include the original screen text are sent to the server
     * LLM triage endpoint first so they can still be AI-reviewed even though
     * they were captured while offline.
     */
    fun flush() {
        scope.launch {
            if (!isOnline()) return@launch

            val dao = database.pendingAlertDao()
            // Prune alerts older than 7 days to keep the queue bounded.
            dao.deleteOlderThan(System.currentTimeMillis() - ALERT_TTL_MS)

            var alert = dao.oldest(1).firstOrNull() ?: return@launch
            while (true) {
                val needsTriage = shouldTriageFeedback(alert.feedbackText)
                val triaged = if (needsTriage) {
                    postTriage(
                        text = alert.feedbackText!!,
                        source = alert.source ?: "unknown",
                        domain = alert.domain,
                        localCategory = alert.category,
                        localSeverity = alert.severity,
                        localConfidence = alert.confidence,
                        fingerprint = alert.fingerprint
                    )
                } else null

                if (triaged != null && triaged.triaged) {
                    if (triaged.alertCreated && triaged.alertId != null) {
                        InteractiveFeedback.capture(appContext, alert.category, alert.severity, alert.feedbackText, triaged.alertId)
                    }
                    dao.delete(alert.id)
                } else if (needsTriage && (System.currentTimeMillis() - alert.createdAt) < TRIAGE_FALLBACK_TTL_MS) {
                    // Leave in queue for LLM triage retry until safety-valve TTL expires.
                    Log.i(TAG, "Queued alert still awaiting LLM triage; deferring retry: ${alert.summary}")
                    break
                } else {
                    val result = repository.sendAlert(
                        AlertRequest(alert.category, alert.severity, alert.summary, alert.details, alert.confidence)
                    )
                    if (result.isSuccess) {
                        val alertId = result.getOrNull()?.id
                        InteractiveFeedback.capture(appContext, alert.category, alert.severity, alert.feedbackText, alertId)
                        dao.delete(alert.id)
                    } else {
                        // Stop flushing if the server is unreachable; retry next time.
                        break
                    }
                }
                alert = dao.oldest(1).firstOrNull() ?: break
            }
        }
    }

    private fun shouldTriageFeedback(feedbackText: String?): Boolean {
        if (feedbackText.isNullOrBlank()) return false
        val ml = runCatching { PolicyCache.current().mlSettings }.getOrNull() ?: return false
        return ml.llmAnalysisEnabled && ml.mlModel.isNotBlank()
    }

    private suspend fun postTriage(
        text: String,
        source: String,
        domain: String?,
        localCategory: String,
        localSeverity: String,
        localConfidence: Float?,
        fingerprint: String?
    ) = repository.postTriage(
        DeviceTriageRequest(
            text = text,
            source = source,
            domain = domain,
            localCategory = localCategory,
            localSeverity = localSeverity,
            localConfidence = localConfidence,
            fingerprint = fingerprint
        )
    ).getOrNull()

    private suspend fun queueAlert(
        category: String,
        severity: String,
        summary: String,
        details: String?,
        confidence: Float?,
        source: String?,
        domain: String?,
        fingerprint: String?,
        feedbackText: String?
    ): Boolean =
        try {
            val dao = database.pendingAlertDao()
            if (!fingerprint.isNullOrBlank() && dao.countByFingerprint(fingerprint) > 0) {
                Log.d(TAG, "Skipping duplicate queued alert for fingerprint $fingerprint")
                true
            } else {
                dao.insert(
                    PendingAlert(
                        category = category,
                        severity = severity,
                        summary = summary,
                        details = details,
                        confidence = confidence,
                        source = source,
                        domain = domain,
                        fingerprint = fingerprint,
                        feedbackText = feedbackText
                    )
                )
                Log.i(TAG, "Alert queued for later delivery: $summary")
                true
            }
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
        private const val TRIAGE_FALLBACK_TTL_MS = 20L * 60 * 1000

        @Volatile
        private var instance: AlertReporter? = null

        fun getInstance(context: Context): AlertReporter {
            return instance ?: synchronized(this) {
                instance ?: AlertReporter(context.applicationContext).also { instance = it }
            }
        }
    }
}
