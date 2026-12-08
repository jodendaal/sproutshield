package com.sproutshield.child.service

import android.app.Notification
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationCompat
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.ml.ITextRiskAnalyzer
import com.sproutshield.child.ml.LlmTriageGate
import com.sproutshield.child.ml.RollingTextWindow
import com.sproutshield.child.ml.SelectableTextRiskAnalyzer
import com.sproutshield.child.ml.TriageGateDecision
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.atomic.AtomicInteger

/**
 * Scans incoming Android notifications (including MessagingStyle DM/group chat snippets)
 * through the same on-device Lighthouse Keeper classifier and optional ephemeral LLM triage
 * used by [ScreenTextAnalyzer], catching messages even if never opened in full-screen.
 *
 * Raw notification text never leaves the device unless optional ephemeral LLM triage is enabled;
 * only category, severity, confidence, and SHA-256 fingerprint are sent to parents.
 */
class SproutNotificationListenerService : NotificationListenerService() {

    private lateinit var analyzer: ITextRiskAnalyzer
    private lateinit var alertReporter: AlertReporter
    private lateinit var repository: ChildRepository
    private val rollingWindow = RollingTextWindow()
    private val triageGate = LlmTriageGate()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val pendingScans = AtomicInteger(0)

    @Volatile
    private var cachedLowBattery = false
    @Volatile
    private var lastBatteryCheckAt = 0L

    override fun onCreate() {
        super.onCreate()
        analyzer = SelectableTextRiskAnalyzer.getShared(applicationContext)
        alertReporter = AlertReporter.getInstance(applicationContext)
        repository = ChildRepository.getInstance(applicationContext)
        PolicyCache.ensureLoaded(applicationContext)
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        val notification = sbn?.notification ?: return
        val packageName = sbn.packageName ?: return

        if (packageName == applicationContext.packageName) return
        if (packageName in IGNORED_SYSTEM_PACKAGES) return
        if (sbn.isOngoing) return
        if ((notification.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return

        val policy = PolicyCache.ensureLoaded(applicationContext)
        val settings = policy.mlSettings
        if (!settings.screenTextAnalysisEnabled) return
        if (!policy.shouldScanPackage(packageName)) return
        if (settings.pauseOnLowBattery && isLowBatteryNow()) return

        val extracted = extractNotificationText(notification, settings.maxTextLength)
        if (extracted.isBlank()) return
        if (pendingScans.get() >= MAX_PENDING_NOTIFICATION_SCANS) return
        pendingScans.incrementAndGet()

        scope.launch {
            try {
                val rawFingerprint = TextScanDeduplicator.fingerprint(extracted)
                if (!TextScanDeduplicator.shouldScanAndRecord(packageName, rawFingerprint)) return@launch

                val windowResult = rollingWindow.append(packageName, extracted, settings.maxTextLength)
                if (!windowResult.hasNewContent || windowResult.windowText.isBlank()) return@launch

                val windowFingerprint = TextScanDeduplicator.fingerprint(windowResult.windowText)
                TextScanDeduplicator.record(packageName, windowFingerprint)

                val selectable = analyzer as? SelectableTextRiskAnalyzer
                val result = if (selectable != null) {
                    selectable.analyzeConfigured(
                        text = windowResult.windowText,
                        profileId = settings.mlModel,
                        alertThreshold = settings.riskThreshold,
                        categorySettings = settings.categorySettings,
                        minRisk = settings.minPreScreenThreshold()
                    )
                } else {
                    analyzer.minRisk = settings.minPreScreenThreshold()
                    analyzer.analyze(windowResult.windowText)
                } ?: return@launch
                if (result.severity !in REPORT_SEVERITIES) return@launch
                if (!settings.isCategoryEnabled(result.category)) return@launch

                if (settings.llmAnalysisEnabled) {
                    val nowMs = System.currentTimeMillis()
                    val cooldownMs = settings.llmCooldownSeconds.coerceIn(5, 300) * 1000L
                    when (
                        triageGate.evaluate(
                            packageName,
                            windowFingerprint,
                            result.risk,
                            settings.effectiveThreshold(result.category),
                            cooldownMs,
                            nowMs
                        )
                    ) {
                        TriageGateDecision.SKIP_CACHED_SUPPRESSED,
                        TriageGateDecision.SKIP_CACHED_ALERTED -> return@launch

                        TriageGateDecision.PROCEED -> {
                            val triage = withContext(Dispatchers.IO) {
                                repository.postTriage(
                                    DeviceTriageRequest(
                                        text = windowResult.windowText,
                                        source = packageName,
                                        domain = null,
                                        localCategory = result.category,
                                        localSeverity = result.severity,
                                        localConfidence = result.confidence,
                                        fingerprint = windowFingerprint
                                    )
                                ).getOrNull()
                            }

                            if (triage != null && triage.triaged) {
                                triageGate.record(packageName, windowFingerprint, triage.alertCreated, nowMs)
                                InteractiveFeedback.captureLlmVerdict(
                                    context = applicationContext,
                                    localCategory = result.category,
                                    localSeverity = result.severity,
                                    text = windowResult.windowText,
                                    alertCreated = triage.alertCreated,
                                    llmCategory = triage.category,
                                    llmSeverity = triage.severity,
                                    alertId = triage.alertId
                                )
                                if (triage.alertCreated &&
                                    settings.showScamWarningBanner &&
                                    triage.category.equals("scams", ignoreCase = true) &&
                                    triage.severity.equals("high", ignoreCase = true)
                                ) {
                                    ScreenTextAnalyzer.showScamWarningNotification(applicationContext)
                                }
                                if (triage.alertCreated) {
                                    InteractiveFeedback.capture(
                                        applicationContext,
                                        triage.category ?: result.category,
                                        triage.severity ?: result.severity,
                                        windowResult.windowText,
                                        triage.alertId
                                    )
                                }
                                return@launch
                            }
                        }

                        TriageGateDecision.COOLDOWN_FALLBACK -> Unit
                    }
                }

                if (result.risk < settings.effectiveThreshold(result.category)) return@launch

                alertReporter.report(
                    category = result.category,
                    severity = result.severity,
                    summary = "${result.category.replaceFirstChar { it.uppercase() }} detected in $packageName notification",
                    details = buildString {
                        append("Source: notification")
                        append(", severity: ${result.severity}")
                        append(", confidence: ${"%.1f".format(result.confidence * 100)}%")
                        append(", inference: ${result.ms}ms")
                        append(", fingerprint: $windowFingerprint")
                    },
                    confidence = result.confidence,
                    source = packageName,
                    domain = null,
                    fingerprint = windowFingerprint,
                    feedbackText = windowResult.windowText
                )

                if (settings.showScamWarningBanner &&
                    result.category.equals("scams", ignoreCase = true) &&
                    result.severity.equals("high", ignoreCase = true)
                ) {
                    ScreenTextAnalyzer.showScamWarningNotification(applicationContext)
                }
            } finally {
                pendingScans.decrementAndGet()
            }
        }
    }

    private fun extractNotificationText(notification: Notification, maxLength: Int): String {
        val extras = notification.extras ?: return ""
        val lines = LinkedHashSet<String>()

        fun addLine(raw: CharSequence?) {
            val text = raw?.toString()?.trim().orEmpty()
            if (text.isNotEmpty()) {
                for (part in text.split('\r', '\n')) {
                    val trimmed = part.trim()
                    if (trimmed.isNotEmpty()) lines.add(trimmed)
                }
            }
        }

        addLine(extras.getCharSequence(Notification.EXTRA_TITLE))
        addLine(extras.getCharSequence(Notification.EXTRA_SUB_TEXT))
        addLine(extras.getCharSequence(Notification.EXTRA_TEXT))
        addLine(extras.getCharSequence(Notification.EXTRA_BIG_TEXT))
        addLine(extras.getCharSequence(Notification.EXTRA_INFO_TEXT))

        val textLines = extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)
        if (textLines != null) {
            for (line in textLines) {
                addLine(line)
            }
        }

        val messagingStyle = NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(notification)
        if (messagingStyle != null) {
            for (msg in messagingStyle.messages) {
                val sender = msg.person?.name?.toString()?.trim().orEmpty()
                val body = msg.text?.toString()?.trim().orEmpty()
                if (body.isNotEmpty()) {
                    if (sender.isNotEmpty()) {
                        addLine("$sender: $body")
                    } else {
                        addLine(body)
                    }
                }
            }
        }

        if (lines.isEmpty()) return ""
        val sb = StringBuilder()
        for (line in lines) {
            if (sb.length >= maxLength) break
            if (sb.isNotEmpty()) sb.append('\n')
            val remaining = maxLength - sb.length
            if (line.length <= remaining) {
                sb.append(line)
            } else {
                sb.append(line, 0, remaining)
                break
            }
        }
        return sb.toString().trim()
    }

    private fun isLowBatteryNow(): Boolean {
        val now = System.currentTimeMillis()
        if (now - lastBatteryCheckAt < BATTERY_CHECK_CACHE_MS) {
            return cachedLowBattery
        }
        val intent = applicationContext.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val pct = if (scale > 0) level * 100 / scale else 100
        cachedLowBattery = pct <= LOW_BATTERY_PCT
        lastBatteryCheckAt = now
        return cachedLowBattery
    }

    companion object {
        private const val LOW_BATTERY_PCT = 20
        private const val BATTERY_CHECK_CACHE_MS = 60_000L
        private const val MAX_PENDING_NOTIFICATION_SCANS = 8
        private val REPORT_SEVERITIES = setOf("high", "review")
        private val IGNORED_SYSTEM_PACKAGES = setOf(
            "android",
            "com.android.systemui",
            "com.google.android.gms",
        )
    }
}
