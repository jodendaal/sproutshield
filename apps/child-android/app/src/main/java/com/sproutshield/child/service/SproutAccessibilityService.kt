package com.sproutshield.child.service

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import com.sproutshield.child.MainActivity
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.concurrent.ConcurrentHashMap

/**
 * Detects foreground apps for app blocking and scans on-screen text for safety alerts.
 * Website blocking is enforced at the DNS layer by [SproutVpnService].
 * Does NOT collect message content, keystrokes, or passwords.
 *
 * When the currently focused window belongs to a package that is blocked or paused
 * by the active policy, the user is shown the SproutShield block screen and an alert
 * is reported to parents.
 */
class SproutAccessibilityService : AccessibilityService() {

    private var lastBlockedPackage: String? = null
    private var lastBlockedAt: Long = 0L
    private val recentAppBlockReports = ConcurrentHashMap<String, Long>()
    private lateinit var screenTextAnalyzer: ScreenTextAnalyzer
    private lateinit var screenTimeTracker: ScreenTimeTracker
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    @Volatile
    private var cachedTodayUsage: Map<String, Int> = emptyMap()
    @Volatile
    private var lastUsageRefreshAt: Long = 0L
    @Volatile
    private var lastPolicySyncAt: Long = 0L
    @Volatile
    private var lastLocationSyncAttemptAt: Long = 0L
    @Volatile
    private var cachedExemptPackages: Set<String> = emptySet()
    @Volatile
    private var lastExemptRefreshAt: Long = 0L

    override fun onServiceConnected() {
        super.onServiceConnected()
        PolicyCache.ensureLoaded(this)
        SproutVpnService.startIfEnabledAndPrepared(this)
        screenTextAnalyzer = ScreenTextAnalyzer(this)
        screenTimeTracker = ScreenTimeTracker(this)
        getSharedPreferences(TAMPER_PREFS, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_ACCESSIBILITY_WAS_ENABLED, true)
            .putBoolean(KEY_ACCESSIBILITY_DISABLED_ALERTED, false)
            .apply()

        startEnforcementTicker()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        val prefs = getSharedPreferences(TAMPER_PREFS, MODE_PRIVATE)
        if (!prefs.getBoolean(KEY_ACCESSIBILITY_DISABLED_ALERTED, false)) {
            prefs.edit().putBoolean(KEY_ACCESSIBILITY_DISABLED_ALERTED, true).apply()
            AlertReporter.getInstance(this).report(
                category = "tamper",
                severity = "high",
                summary = "SproutShield accessibility service was disabled",
                details = "App blocking and screen-text protection are no longer active."
            )
        }
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        serviceScope.cancel()
        if (::screenTextAnalyzer.isInitialized) {
            screenTextAnalyzer.destroy()
        }
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        when (event?.eventType) {
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> handleWindowStateChange(event)
            AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED -> handleWindowContentChanged(event)
        }
    }

    private fun handleWindowStateChange(event: AccessibilityEvent) {
        val packageName = event.packageName?.toString() ?: return
        evaluateAndBlockIfNeeded(packageName)
    }

    private fun startEnforcementTicker() {
        serviceScope.launch {
            while (isActive) {
                delay(ENFORCEMENT_TICK_INTERVAL_MS)
                val powerManager = getSystemService(Context.POWER_SERVICE) as? PowerManager
                val keyguardManager = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
                val isInteractive = powerManager?.isInteractive != false
                val isLocked = keyguardManager?.isKeyguardLocked == true
                if (!isInteractive || isLocked) continue

                val now = System.currentTimeMillis()
                val policy = PolicyCache.current()
                if (policy.hasDailyOrAppTimeLimits()) {
                    if (now - lastUsageRefreshAt >= USAGE_REFRESH_INTERVAL_MS && ::screenTimeTracker.isInitialized) {
                        lastUsageRefreshAt = now
                        cachedTodayUsage = runCatching {
                            screenTimeTracker.getTodayUsageSecondsByPackage()
                        }.getOrDefault(cachedTodayUsage)
                    }
                } else if (cachedTodayUsage.isNotEmpty()) {
                    cachedTodayUsage = emptyMap()
                }

                if (now - lastPolicySyncAt >= POLICY_SYNC_INTERVAL_MS && SecureStorage.getInstance(this@SproutAccessibilityService).isPaired) {
                    lastPolicySyncAt = now
                    launch(Dispatchers.IO) {
                        ChildRepository.getInstance(this@SproutAccessibilityService).syncPolicy().onSuccess { response ->
                            PolicyCache.persistAndUpdate(this@SproutAccessibilityService, response)
                            SproutVpnService.startIfEnabledAndPrepared(this@SproutAccessibilityService)
                        }
                    }
                }

                val lastLocCheck = maxOf(
                    lastLocationSyncAttemptAt,
                    SproutWorker.getLastLocationCheckedAt(this@SproutAccessibilityService)
                )
                val activeLocIntervalMs = SproutWorker.effectiveActiveLocationIntervalMs(
                    policy.locationSettings.highDetailTrail
                )
                if (now - lastLocCheck >= activeLocIntervalMs &&
                    SecureStorage.getInstance(this@SproutAccessibilityService).isPaired
                ) {
                    lastLocationSyncAttemptAt = now
                    launch(Dispatchers.IO) {
                        SproutWorker.resetIdleBackoff(this@SproutAccessibilityService)
                        SproutWorker.syncLocationBestEffort(this@SproutAccessibilityService, preferFresh = true)
                    }
                }

                if (policy.hasAnyAppEnforcement()) {
                    val root = rootInActiveWindow
                    val activePkg = root?.packageName?.toString()
                    if (root != null) {
                        runCatching { root.recycle() }
                    }
                    if (!activePkg.isNullOrBlank()) {
                        evaluateAndBlockIfNeeded(activePkg)
                    }
                }
            }
        }
    }

    private fun evaluateAndBlockIfNeeded(packageName: String): Boolean {
        val policy = PolicyCache.current()
        val decision = ScreenTimeEvaluator.evaluateApp(
            policy = policy,
            packageName = packageName,
            selfPackageName = selfPackageName,
            todayUsageSecondsByPackage = cachedTodayUsage,
            dynamicExemptPackages = resolveDynamicExemptPackages()
        )
        if (decision.shouldBlock) {
            blockApp(packageName, decision.reasonCode, decision.userMessage)
            return true
        }
        return false
    }

    private fun resolveDynamicExemptPackages(): Set<String> {
        val now = System.currentTimeMillis()
        val cached = cachedExemptPackages
        if (cached.isNotEmpty() && (now - lastExemptRefreshAt) < EXEMPT_REFRESH_INTERVAL_MS) {
            return cached
        }
        val exempt = mutableSetOf<String>()
        val homeIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        packageManager.resolveActivity(homeIntent, 0)?.activityInfo?.packageName?.let { exempt.add(it) }
        val ime = Settings.Secure.getString(contentResolver, Settings.Secure.DEFAULT_INPUT_METHOD)
        if (!ime.isNullOrBlank()) {
            exempt.add(ime.substringBefore("/"))
        }
        cachedExemptPackages = exempt
        lastExemptRefreshAt = now
        return exempt
    }

    private fun handleWindowContentChanged(event: AccessibilityEvent) {
        val packageName = event.packageName?.toString() ?: return
        if (packageName == selfPackageName || packageName == "com.android.systemui") return
        if (packageName in resolveDynamicExemptPackages()) return

        // Enforce app/time blocks immediately when a blocked app resumes from PiP or navigates
        // without firing TYPE_WINDOW_STATE_CHANGED (pure in-memory check, negligible CPU/battery).
        val policy = PolicyCache.current()
        if (policy.hasAnyAppEnforcement() && evaluateAndBlockIfNeeded(packageName)) {
            return
        }

        val now = System.currentTimeMillis()
        val needTextScan = ::screenTextAnalyzer.isInitialized && screenTextAnalyzer.canStartScan(packageName, now)
        if (!needTextScan) return

        val root = rootInActiveWindow ?: return
        // Analyse the currently active window content for risky text (takes ownership and recycles root).
        screenTextAnalyzer.analyze(root, packageName)
    }

    override fun onInterrupt() {
        // Accessibility service temporarily interrupted; resume on next event.
    }

    private fun blockApp(packageName: String, reasonCode: String? = null, userMessage: String? = null) {
        // Short UI debounce so we don't relaunch the block screen multiple times per second,
        // while still catching immediate re-entry / PiP expansion.
        val now = System.currentTimeMillis()
        if (lastBlockedPackage == packageName && (now - lastBlockedAt) < 800L) return
        lastBlockedPackage = packageName
        lastBlockedAt = now

        val appLabel = resolveAppLabel(packageName)
        val friendlyMessage = when {
            userMessage == null -> "$appLabel is blocked by your family's SproutShield policy."
            userMessage.contains(packageName, ignoreCase = true) ->
                userMessage.replace(packageName, appLabel, ignoreCase = true)
            else -> userMessage
        }

        // Request transient audio focus so video apps like YouTube pause playback even if they drop into PiP.
        pauseBlockedMediaPlayback()

        val category = if (reasonCode?.startsWith("schedule:") == true || reasonCode?.startsWith("daily_") == true) {
            "screen_time"
        } else {
            "app_blocked"
        }
        // Throttle parent-portal reports to once per 30 minutes per app (matching VPN web blocks),
        // while still enforcing the block screen immediately on every launch attempt.
        val reportKey = "$packageName|$category"
        val lastReported = recentAppBlockReports[reportKey]
        if (lastReported == null || now - lastReported >= BLOCK_REPORT_COOLDOWN_MS) {
            if (recentAppBlockReports.size > 256) recentAppBlockReports.clear()
            recentAppBlockReports[reportKey] = now
            AlertReporter.getInstance(this).report(
                category = category,
                severity = "low",
                summary = friendlyMessage,
                details = "Reason: ${reasonCode ?: "policy"} (SproutShield accessibility service)"
            )
        }

        // Best-effort attempt to exit the blocked activity before showing the SproutShield block screen.
        performGlobalAction(GLOBAL_ACTION_BACK)

        // Show the SproutShield block screen so the user clearly sees why the app was closed.
        val launcherIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_BLOCKED_PACKAGE, packageName)
            putExtra(EXTRA_BLOCKED_APP_LABEL, appLabel)
            if (reasonCode != null) putExtra(EXTRA_BLOCKED_REASON_CODE, reasonCode)
            putExtra(EXTRA_BLOCKED_REASON, friendlyMessage)
        }
        try {
            startActivity(launcherIntent)
        } catch (e: ActivityNotFoundException) {
            // Fallback: open the home screen.
            val homeIntent = Intent(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME)
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(homeIntent)
        }

        // Follow up briefly with another transient audio focus grab in case the video app entered PiP on leave.
        serviceScope.launch {
            delay(400L)
            pauseBlockedMediaPlayback()
        }
    }

    private fun pauseBlockedMediaPlayback() {
        runCatching {
            val audioManager = getSystemService(Context.AUDIO_SERVICE) as? AudioManager ?: return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_ASSISTANCE_SONIFICATION)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                            .build()
                    )
                    .build()
                audioManager.requestAudioFocus(request)
                serviceScope.launch {
                    delay(1_200L)
                    runCatching { audioManager.abandonAudioFocusRequest(request) }
                }
            } else {
                @Suppress("DEPRECATION")
                audioManager.requestAudioFocus(null, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            }
        }
    }

    private fun resolveAppLabel(packageName: String): String =
        runCatching {
            val appInfo = packageManager.getApplicationInfo(packageName, 0)
            packageManager.getApplicationLabel(appInfo).toString().takeIf { it.isNotBlank() } ?: packageName
        }.getOrDefault(packageName)

    private val selfPackageName: String
        get() = packageName

    companion object {
        private const val ENFORCEMENT_TICK_INTERVAL_MS = 10_000L
        private const val USAGE_REFRESH_INTERVAL_MS = 30_000L
        private const val POLICY_SYNC_INTERVAL_MS = 180_000L
        private const val EXEMPT_REFRESH_INTERVAL_MS = 60_000L
        private const val BLOCK_REPORT_COOLDOWN_MS = 30L * 60L * 1000L
        const val EXTRA_BLOCKED_PACKAGE = "blocked_package"
        const val EXTRA_BLOCKED_APP_LABEL = "blocked_app_label"
        const val EXTRA_BLOCKED_REASON = "blocked_reason"
        const val EXTRA_BLOCKED_REASON_CODE = "blocked_reason_code"
        const val TAMPER_PREFS = "sproutshield_tamper_prefs"
        const val KEY_ACCESSIBILITY_WAS_ENABLED = "accessibility_was_enabled"
        const val KEY_ACCESSIBILITY_DISABLED_ALERTED = "accessibility_disabled_alerted"

        /** Navigate the user to the accessibility settings page for this service. */
        fun settingsIntent(): Intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
    }
}
