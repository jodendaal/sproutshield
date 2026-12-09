package com.sproutshield.child.service

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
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

/**
 * Detects foreground apps for app blocking and reads browser URLs for web filtering.
 * Does NOT collect message content, keystrokes, or passwords.
 *
 * MVP blocking: when the currently focused window belongs to a package that is
 * listed as blocked in the active policy, the user is sent back to the
 * SproutShield launcher screen and an alert is reported to parents.
 */
class SproutAccessibilityService : AccessibilityService() {

    private var lastBlockedPackage: String? = null
    private var lastBlockedAt: Long = 0L
    private var lastBlockedDomain: String? = null
    private var lastBlockedDomainAt: Long = 0L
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
    private var lastBrowserUrlCheckAt: Long = 0L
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
        if (evaluateAndBlockIfNeeded(packageName)) {
            return
        }

        if (packageName in ScreenTextAnalyzer.BROWSER_PACKAGES && PolicyCache.current().blockedDomains().isNotEmpty()) {
            val root = rootInActiveWindow ?: return
            try {
                checkBlockedWebsite(root, packageName)
            } finally {
                runCatching { root.recycle() }
            }
        }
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

        val now = System.currentTimeMillis()
        val policy = PolicyCache.current()
        val needBrowserCheck = packageName in ScreenTextAnalyzer.BROWSER_PACKAGES &&
            policy.blockedDomains().isNotEmpty() &&
            (now - lastBrowserUrlCheckAt >= BROWSER_URL_CHECK_INTERVAL_MS)
        val needTextScan = ::screenTextAnalyzer.isInitialized && screenTextAnalyzer.canStartScan(packageName, now)

        if (!needBrowserCheck && !needTextScan) return

        val root = rootInActiveWindow ?: return
        if (needBrowserCheck) {
            lastBrowserUrlCheckAt = now
            if (checkBlockedWebsite(root, packageName)) {
                runCatching { root.recycle() }
                return
            }
        }

        if (needTextScan) {
            // Analyse the currently active window content for risky text (takes ownership and recycles root).
            screenTextAnalyzer.analyze(root, packageName)
        } else {
            runCatching { root.recycle() }
        }
    }

    private fun checkBlockedWebsite(root: AccessibilityNodeInfo, packageName: String): Boolean {
        val policy = PolicyCache.current()
        if (policy.blockedDomains().isEmpty()) return false

        val domain = ScreenTextAnalyzer.extractBrowserDomain(root, packageName) ?: return false
        if (!policy.isDomainBlocked(domain)) return false

        val now = System.currentTimeMillis()
        if (lastBlockedDomain == domain && (now - lastBlockedDomainAt) < 3_000L) {
            return true
        }
        lastBlockedDomain = domain
        lastBlockedDomainAt = now

        AlertReporter.getInstance(this).report(
            category = "web_blocked",
            severity = "medium",
            summary = "Blocked website $domain in $packageName",
            details = "Action taken by SproutShield accessibility service"
        )

        performGlobalAction(GLOBAL_ACTION_BACK)
        val launcherIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_BLOCKED_PACKAGE, domain)
            putExtra(EXTRA_BLOCKED_APP_LABEL, domain)
            putExtra(EXTRA_BLOCKED_REASON_CODE, "web_blocked")
            putExtra(EXTRA_BLOCKED_REASON, "$domain is blocked by your family policy.")
            putExtra(EXTRA_BLOCKED_IS_WEB, true)
        }
        try {
            startActivity(launcherIntent)
        } catch (_: ActivityNotFoundException) {
            // Back action already navigated away.
        }
        return true
    }

    override fun onInterrupt() {
        // Accessibility service temporarily interrupted; resume on next event.
    }

    private fun blockApp(packageName: String, reasonCode: String? = null, userMessage: String? = null) {
        // Avoid spamming alerts if the user keeps trying to open the same app.
        val now = System.currentTimeMillis()
        if (lastBlockedPackage == packageName && (now - lastBlockedAt) < 10_000L) return
        lastBlockedPackage = packageName
        lastBlockedAt = now

        val appLabel = resolveAppLabel(packageName)
        val friendlyMessage = when {
            userMessage == null -> "$appLabel is blocked by your family's SproutShield policy."
            userMessage.startsWith(packageName) -> appLabel + userMessage.removePrefix(packageName)
            else -> userMessage
        }

        val category = if (reasonCode?.startsWith("schedule:") == true || reasonCode?.startsWith("daily_") == true) {
            "screen_time"
        } else {
            "app_blocked"
        }
        AlertReporter.getInstance(this).report(
            category = category,
            severity = "medium",
            summary = friendlyMessage,
            details = "Reason: ${reasonCode ?: "policy"} (SproutShield accessibility service)"
        )

        // Best-effort attempt to exit the blocked activity before showing the SproutShield block screen.
        performGlobalAction(GLOBAL_ACTION_BACK)

        // Show the SproutShield block screen so the user clearly sees why the app was closed.
        val launcherIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_BLOCKED_PACKAGE, packageName)
            putExtra(EXTRA_BLOCKED_APP_LABEL, appLabel)
            if (reasonCode != null) putExtra(EXTRA_BLOCKED_REASON_CODE, reasonCode)
            putExtra(EXTRA_BLOCKED_REASON, friendlyMessage)
            putExtra(EXTRA_BLOCKED_IS_WEB, false)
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
        private const val BROWSER_URL_CHECK_INTERVAL_MS = 750L
        const val EXTRA_BLOCKED_PACKAGE = "blocked_package"
        const val EXTRA_BLOCKED_APP_LABEL = "blocked_app_label"
        const val EXTRA_BLOCKED_REASON = "blocked_reason"
        const val EXTRA_BLOCKED_REASON_CODE = "blocked_reason_code"
        const val EXTRA_BLOCKED_IS_WEB = "blocked_is_web"
        const val TAMPER_PREFS = "sproutshield_tamper_prefs"
        const val KEY_ACCESSIBILITY_WAS_ENABLED = "accessibility_was_enabled"
        const val KEY_ACCESSIBILITY_DISABLED_ALERTED = "accessibility_disabled_alerted"

        /** Navigate the user to the accessibility settings page for this service. */
        fun settingsIntent(): Intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
    }
}
