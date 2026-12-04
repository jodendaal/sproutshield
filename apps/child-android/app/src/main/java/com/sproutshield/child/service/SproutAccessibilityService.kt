package com.sproutshield.child.service

import android.accessibilityservice.AccessibilityService
import android.content.ActivityNotFoundException
import android.content.Intent
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.sproutshield.child.MainActivity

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
    private var lastBlockedDomain: String? = null
    private var lastBlockedDomainAt: Long = 0L
    private lateinit var screenTextAnalyzer: ScreenTextAnalyzer

    override fun onServiceConnected() {
        super.onServiceConnected()
        screenTextAnalyzer = ScreenTextAnalyzer(this)
        getSharedPreferences(TAMPER_PREFS, MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_ACCESSIBILITY_WAS_ENABLED, true)
            .putBoolean(KEY_ACCESSIBILITY_DISABLED_ALERTED, false)
            .apply()
        AlertReporter.getInstance(this).report(
            category = "accessibility",
            severity = "low",
            summary = "SproutShield accessibility service connected"
        )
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
        if (packageName == selfPackageName || packageName == "com.android.systemui") return

        val policy = PolicyCache.current()
        if (packageName in policy.blockedPackages()) {
            blockApp(packageName)
            return
        }

        if (packageName in ScreenTextAnalyzer.BROWSER_PACKAGES) {
            val root = rootInActiveWindow ?: return
            checkBlockedWebsite(root, packageName)
        }
    }

    private fun handleWindowContentChanged(event: AccessibilityEvent) {
        val packageName = event.packageName?.toString() ?: return
        if (packageName == selfPackageName || packageName == "com.android.systemui") return

        val root = rootInActiveWindow ?: return
        if (packageName in ScreenTextAnalyzer.BROWSER_PACKAGES && checkBlockedWebsite(root, packageName)) {
            return
        }

        // Analyse the currently active window content for risky text.
        screenTextAnalyzer.analyze(root, packageName)
    }

    private fun checkBlockedWebsite(root: AccessibilityNodeInfo, packageName: String): Boolean {
        val policy = PolicyCache.current()
        if (policy.blockedDomains().isEmpty()) return false

        val domain = ScreenTextAnalyzer.extractBrowserDomain(root) ?: return false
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

    private fun blockApp(packageName: String) {
        // Avoid spamming alerts if the user keeps trying to open the same app.
        if (lastBlockedPackage == packageName) return
        lastBlockedPackage = packageName

        AlertReporter.getInstance(this).report(
            category = "app_blocked",
            severity = "medium",
            summary = "Blocked app launch: $packageName",
            details = "Action taken by SproutShield accessibility service"
        )

        // Return the user to the SproutShield launcher so the blocked app cannot be used.
        val launcherIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_BLOCKED_PACKAGE, packageName)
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

        // Best-effort attempt to close the blocked activity via the global back action.
        performGlobalAction(GLOBAL_ACTION_BACK)
    }

    private val selfPackageName: String
        get() = packageName

    companion object {
        const val EXTRA_BLOCKED_PACKAGE = "blocked_package"
        const val TAMPER_PREFS = "sproutshield_tamper_prefs"
        const val KEY_ACCESSIBILITY_WAS_ENABLED = "accessibility_was_enabled"
        const val KEY_ACCESSIBILITY_DISABLED_ALERTED = "accessibility_disabled_alerted"

        /** Navigate the user to the accessibility settings page for this service. */
        fun settingsIntent(): Intent = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
    }
}
