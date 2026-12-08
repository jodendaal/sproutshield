package com.sproutshield.child.service

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.PowerManager
import android.view.accessibility.AccessibilityNodeInfo
import androidx.core.app.NotificationCompat
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.repository.ChildRepository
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
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Reads on-screen text via the AccessibilityService and runs the on-device
 * Lighthouse Keeper classifier against it.
 *
 * Behaviour is controlled by [PolicyCache.current().mlSettings] so parents can
 * choose scan mode, interval, and power-saving options from the dashboard.
 *
 * Raw text never leaves the device. Only the category, severity, and a content
 * fingerprint are included in parent alerts.
 */
class ScreenTextAnalyzer(service: AccessibilityService) {

    private val context = service.applicationContext
    private val analyzer = SelectableTextRiskAnalyzer.getShared(service)
    private val rollingWindow = RollingTextWindow()
    private val lastFingerprints = mutableMapOf<String, String>()
    private val triageGate = LlmTriageGate()
    private val alertReporter = AlertReporter.getInstance(service)
    private val repository = ChildRepository.getInstance(service)
    private val powerManager = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    private val keyguardManager = context.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val scanInFlight = AtomicBoolean(false)

    @Volatile
    private var lastAnalyzedAt = 0L
    @Volatile
    private var lastScreenOnSyncAt = 0L
    private var lastScamWarningAt = 0L
    private var lastScamWarningFingerprint: String? = null
    @Volatile
    private var screenOn = true
    @Volatile
    private var lowBattery = false

    private val powerReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_SCREEN_OFF -> screenOn = false
                Intent.ACTION_SCREEN_ON -> {
                    screenOn = true
                    val now = System.currentTimeMillis()
                    if (com.sproutshield.child.data.local.SecureStorage.getInstance(this@ScreenTextAnalyzer.context).isPaired &&
                        now - lastScreenOnSyncAt >= 30_000L
                    ) {
                        lastScreenOnSyncAt = now
                        scope.launch(Dispatchers.IO) {
                            repository.syncPolicy().onSuccess { response ->
                                PolicyCache.persistAndUpdate(this@ScreenTextAnalyzer.context, response)
                            }
                        }
                    }
                }
                Intent.ACTION_BATTERY_LOW -> lowBattery = true
                Intent.ACTION_BATTERY_OKAY -> lowBattery = false
                Intent.ACTION_BATTERY_CHANGED -> {
                    val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                    val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
                    val pct = if (scale > 0) level * 100 / scale else 100
                    lowBattery = pct <= LOW_BATTERY_PCT
                }
            }
        }
    }

    init {
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_BATTERY_LOW)
            addAction(Intent.ACTION_BATTERY_OKAY)
        }
        context.registerReceiver(powerReceiver, filter)
        lowBattery = isLowBatteryNow()
        screenOn = powerManager.isInteractive
    }

    fun destroy() {
        scope.cancel()
        try {
            context.unregisterReceiver(powerReceiver)
        } catch (_: IllegalArgumentException) {
            // Already unregistered.
        }
    }

    /**
     * Zero-IPC pre-check used by [SproutAccessibilityService] before calling [rootInActiveWindow].
     */
    fun canStartScan(packageName: String, nowMs: Long = System.currentTimeMillis()): Boolean {
        if (scanInFlight.get()) return false
        val policy = PolicyCache.current()
        val settings = policy.mlSettings
        if (!settings.screenTextAnalysisEnabled) return false
        if (!policy.shouldScanPackage(packageName)) return false
        if (settings.pauseWhenScreenOff && (!screenOn || keyguardManager?.isKeyguardLocked == true)) return false
        if (settings.pauseOnLowBattery && lowBattery) return false
        val debounceMs = settings.scanIntervalSeconds * 1000L
        return (nowMs - lastAnalyzedAt) >= debounceMs
    }

    /**
     * Analyse the accessibility node tree for the currently focused window.
     * Takes ownership of [root] and always recycles it.
     */
    fun analyze(root: AccessibilityNodeInfo?, packageName: String) {
        if (root == null) return

        val now = System.currentTimeMillis()
        if (!canStartScan(packageName, now) || !scanInFlight.compareAndSet(false, true)) {
            runCatching { root.recycle() }
            return
        }
        lastAnalyzedAt = now

        val settings = PolicyCache.current().mlSettings

        scope.launch {
            try {
                val domain = if (packageName in BROWSER_PACKAGES) extractBrowserDomain(root, packageName) else null
                val text = extractText(root, settings.maxTextLength)
                if (text.isBlank()) return@launch

                val rawFingerprint = TextScanDeduplicator.fingerprint(text)
                if (TextScanDeduplicator.wasRecentlyScanned(packageName, rawFingerprint)) return@launch

                val windowResult = rollingWindow.append(packageName, text, settings.maxTextLength)
                if (!windowResult.hasNewContent || windowResult.windowText.isBlank()) return@launch

                val fingerprint = hash(windowResult.windowText)
                if (lastFingerprints[packageName] == fingerprint) return@launch
                if (!TextScanDeduplicator.shouldScanAndRecord(packageName, fingerprint)) return@launch
                TextScanDeduplicator.record(packageName, rawFingerprint)
                lastFingerprints[packageName] = fingerprint

                val result = analyzer.analyzeConfigured(
                    text = windowResult.windowText,
                    profileId = settings.mlModel,
                    alertThreshold = settings.riskThreshold,
                    categorySettings = settings.categorySettings,
                    minRisk = settings.minPreScreenThreshold()
                ) ?: return@launch
                if (result.severity !in REPORT_SEVERITIES) return@launch
                if (!settings.isCategoryEnabled(result.category)) return@launch

                if (settings.llmAnalysisEnabled) {
                    val nowMs = System.currentTimeMillis()
                    val cooldownMs = settings.llmCooldownSeconds.coerceIn(5, 300) * 1000L
                    when (triageGate.evaluate(packageName, fingerprint, result.risk, settings.effectiveThreshold(result.category), cooldownMs, nowMs)) {
                        TriageGateDecision.SKIP_CACHED_SUPPRESSED,
                        TriageGateDecision.SKIP_CACHED_ALERTED -> return@launch

                        TriageGateDecision.PROCEED -> {
                            val triage = withContext(Dispatchers.IO) {
                                repository.postTriage(
                                    DeviceTriageRequest(
                                        text = windowResult.windowText,
                                        source = packageName,
                                        domain = domain,
                                        localCategory = result.category,
                                        localSeverity = result.severity,
                                        localConfidence = result.confidence,
                                        fingerprint = fingerprint
                                    )
                                ).getOrNull()
                            }

                            if (triage != null && triage.triaged) {
                                triageGate.record(packageName, fingerprint, triage.alertCreated, nowMs)
                                InteractiveFeedback.captureLlmVerdict(
                                    context = context,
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
                                    maybeShowScamWarningNotification(fingerprint)
                                }
                                if (triage.alertCreated) {
                                    InteractiveFeedback.capture(context, triage.category ?: result.category,
                                        triage.severity ?: result.severity, windowResult.windowText, triage.alertId)
                                }
                                return@launch
                            }
                        }

                        TriageGateDecision.COOLDOWN_FALLBACK -> Unit
                    }
                }

                if (result.risk < settings.effectiveThreshold(result.category)) return@launch

                val domainSuffix = if (domain != null) " on $domain" else ""
                alertReporter.report(
                    category = result.category,
                    severity = result.severity,
                    summary = "${result.category.replaceFirstChar { it.uppercase() }} detected in $packageName$domainSuffix",
                    details = buildString {
                        append("Severity: ${result.severity}")
                        append(", confidence: ${"%.1f".format(result.confidence * 100)}%")
                        append(", inference: ${result.ms}ms")
                        if (domain != null) append(", domain: $domain")
                        append(", fingerprint: $fingerprint")
                    },
                    confidence = result.confidence,
                    source = packageName,
                    domain = domain,
                    fingerprint = fingerprint,
                    feedbackText = windowResult.windowText
                )

                if (settings.showScamWarningBanner &&
                    result.category.equals("scams", ignoreCase = true) &&
                    result.severity.equals("high", ignoreCase = true)
                ) {
                    maybeShowScamWarningNotification(fingerprint)
                }
            } finally {
                runCatching { root.recycle() }
                scanInFlight.set(false)
            }
        }
    }

    private fun maybeShowScamWarningNotification(fingerprint: String) {
        val now = System.currentTimeMillis()
        val cooldownMs = if (lastScamWarningFingerprint == fingerprint) 15 * 60 * 1000L else 2 * 60 * 1000L
        if (now - lastScamWarningAt < cooldownMs) return
        lastScamWarningAt = now
        lastScamWarningFingerprint = fingerprint
        showScamWarningNotification(context)
    }

    private fun extractBrowserDomain(root: AccessibilityNodeInfo): String? =
        Companion.extractBrowserDomain(root)

    private fun extractText(node: AccessibilityNodeInfo?, maxLength: Int): String {
        if (node == null) return ""
        val sb = StringBuilder()
        val seenLines = HashSet<String>()
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(node)
        var visited = 0
        while (queue.isNotEmpty() && sb.length < maxLength && visited < MAX_VISITED_NODES) {
            val n = queue.removeFirst()
            visited++
            val skipSubtree = try {
                n.isPassword || !n.isVisibleToUser
            } catch (_: Throwable) {
                false
            }
            if (!skipSubtree) {
                val className = n.className?.toString()
                val isChromeWidget = className != null && className in IGNORED_WIDGET_CLASSES
                if (!isChromeWidget) {
                    val textVal = n.text?.toString()?.trim().orEmpty()
                    val descVal = n.contentDescription?.toString()?.trim().orEmpty()
                    if (textVal.isNotEmpty()) {
                        appendUniqueLines(textVal, sb, seenLines, maxLength)
                    }
                    if (descVal.isNotEmpty() && descVal != textVal) {
                        appendUniqueLines(descVal, sb, seenLines, maxLength)
                    }
                }
                for (i in 0 until n.childCount) {
                    if (sb.length >= maxLength || visited + queue.size >= MAX_VISITED_NODES) break
                    n.getChild(i)?.let { queue.add(it) }
                }
            }
            if (n !== node) {
                runCatching { n.recycle() }
            }
        }
        while (queue.isNotEmpty()) {
            val queued = queue.removeFirst()
            if (queued !== node) {
                runCatching { queued.recycle() }
            }
        }
        return sb.toString().trim()
    }

    private fun appendUniqueLines(
        text: String,
        sb: StringBuilder,
        seenLines: MutableSet<String>,
        maxLength: Int
    ) {
        for (rawLine in text.split('\r', '\n')) {
            val line = rawLine.trim()
            if (line.isEmpty() || !seenLines.add(line.lowercase())) continue
            val remaining = maxLength - sb.length
            if (remaining <= 0) break
            if (sb.isNotEmpty()) {
                if (remaining <= 1) break
                sb.append('\n')
            }
            val spaceLeft = maxLength - sb.length
            if (line.length <= spaceLeft) {
                sb.append(line)
            } else {
                sb.append(line, 0, spaceLeft)
                break
            }
        }
    }

    private fun hash(text: String): String = TextScanDeduplicator.fingerprint(text)

    private fun isLowBatteryNow(): Boolean {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val pct = if (scale > 0) level * 100 / scale else 100
        return pct <= LOW_BATTERY_PCT
    }

    companion object {
        private const val LOW_BATTERY_PCT = 20
        private const val MAX_VISITED_NODES = 400
        private const val SCAM_CHANNEL_ID = "sproutshield_scam_warnings"
        private const val SCAM_NOTIFICATION_ID = 4201
        private val REPORT_SEVERITIES = setOf("high", "review")

        fun showScamWarningNotification(context: Context) {
            try {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
                val channel = NotificationChannel(
                    SCAM_CHANNEL_ID,
                    "Scam Shield Warnings",
                    NotificationManager.IMPORTANCE_HIGH
                ).apply {
                    description = "On-device warnings when a high-confidence scam is detected"
                }
                nm.createNotificationChannel(channel)

                val notification = NotificationCompat.Builder(context, SCAM_CHANNEL_ID)
                    .setSmallIcon(android.R.drawable.ic_dialog_alert)
                    .setContentTitle("SproutShield · Scam Shield Warning")
                    .setContentText("Do not send money, share bank details, or install remote-access apps. Check with family first.")
                    .setStyle(
                        NotificationCompat.BigTextStyle().bigText(
                            "SproutShield detected a message or page that looks like a common scam. " +
                                "Please do NOT send money, share bank details, or install remote-access apps (like AnyDesk or TeamViewer). " +
                                "Call a trusted family member first."
                        )
                    )
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setOnlyAlertOnce(true)
                    .setAutoCancel(true)
                    .build()

                nm.notify(SCAM_NOTIFICATION_ID, notification)
            } catch (_: Throwable) {
                // Best-effort local warning; POST_NOTIFICATIONS may not be granted.
            }
        }
        private val IGNORED_WIDGET_CLASSES = setOf(
            "android.widget.Button",
            "android.widget.ImageButton",
            "android.widget.CheckBox",
            "android.widget.RadioButton",
            "android.widget.Switch",
            "android.widget.ToggleButton",
            "android.widget.SeekBar",
            "android.widget.TabWidget",
        )

        val BROWSER_PACKAGES = setOf(
            "com.android.chrome",
            "com.brave.browser",
            "org.mozilla.firefox",
            "com.microsoft.emmx",
            "com.opera.browser",
            "com.sec.android.app.sbrowser",
        )

        private val BROWSER_URL_BAR_ID_BY_PACKAGE = mapOf(
            "com.android.chrome" to "com.android.chrome:id/url_bar",
            "com.brave.browser" to "com.brave.browser:id/url_bar",
            "com.microsoft.emmx" to "com.microsoft.emmx:id/url_bar",
            "com.opera.browser" to "com.opera.browser:id/url_field",
            "com.sec.android.app.sbrowser" to "com.sec.android.app.sbrowser:id/location_bar_edit_text",
            "org.mozilla.firefox" to "org.mozilla.firefox:id/mozac_browser_toolbar_url_view",
        )

        private val BROWSER_URL_BAR_IDS = BROWSER_URL_BAR_ID_BY_PACKAGE.values.toList()

        fun extractBrowserDomain(root: AccessibilityNodeInfo, packageName: String? = null): String? {
            val viewIds = packageName?.let { pkg ->
                BROWSER_URL_BAR_ID_BY_PACKAGE[pkg]?.let { listOf(it) }
            } ?: BROWSER_URL_BAR_IDS

            for (viewId in viewIds) {
                val nodes = try {
                    root.findAccessibilityNodeInfosByViewId(viewId)
                } catch (_: Throwable) {
                    emptyList()
                }
                var foundDomain: String? = null
                for (node in nodes) {
                    if (foundDomain == null) {
                        val raw = node.text?.toString()
                        foundDomain = parseDomainOnly(raw)
                    }
                    runCatching { node.recycle() }
                }
                if (foundDomain != null) return foundDomain
            }
            return null
        }

        fun parseDomainOnly(rawUrl: String?): String? {
            if (rawUrl.isNullOrBlank()) return null
            val trimmed = rawUrl.trim()
            if (trimmed.contains(' ') || !trimmed.contains('.')) return null
            val withScheme = if (trimmed.startsWith("http://", ignoreCase = true) || trimmed.startsWith("https://", ignoreCase = true)) {
                trimmed
            } else {
                "https://$trimmed"
            }
            return try {
                val host = java.net.URI(withScheme).host?.lowercase()?.removePrefix("www.") ?: return null
                if (host.contains('.') && host.length in 3..253) host else null
            } catch (_: Throwable) {
                null
            }
        }
    }
}
