package com.sproutshield.child.service

import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.pm.PackageManager
import android.util.Log
import com.sproutshield.child.data.remote.model.AppInventoryItemDto

/**
 * Collects the set of apps that should appear in the parent dashboard's app inventory.
 *
 * Sources:
 * 1. Apps the child has actually run in the last 7 days (UsageStatsManager).
 * 2. Installed apps that PackageManager is willing to expose (Android 11+ visibility limits
 *    mean we may not see every app unless the launcher role is held).
 *
 * Results are deduplicated by package name. The installed-app source is preferred because it
 * yields a real Play Store / system label; usage-only apps fall back to a prettified package
 * segment and source="usage".
 */
class AppInventoryCollector(context: Context) {

    private val appContext = context.applicationContext
    private val usageStatsManager = appContext.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
    private val packageManager = appContext.packageManager

    /**
     * Returns the combined inventory list. Never throws; returns an empty list if the required
     * usage-stats permission is missing or both queries fail.
     */
    fun collect(): List<AppInventoryItemDto> {
        if (!hasUsageStatsPermission()) {
            Log.d(TAG, "Usage stats permission not granted; cannot build app inventory")
            return emptyList()
        }

        val itemsByPackage = mutableMapOf<String, AppInventoryItemDto>()

        // 1. Installed apps (preferred source + real label)
        try {
            val apps = packageManager.getInstalledApplications(PackageManager.GET_META_DATA)
            for (info in apps) {
                val pkg = info.packageName ?: continue
                if (shouldIgnorePackage(pkg)) continue
                val label = packageManager.getApplicationLabel(info).toString()
                    .takeIf { it.isNotBlank() && it != pkg }
                    ?: resolveFallbackDisplayName(pkg)
                itemsByPackage[pkg] = AppInventoryItemDto(
                    identifier = pkg,
                    displayName = label,
                    platform = "android",
                    source = "installed",
                    category = categorizeApp(pkg, label)
                )
            }
        } catch (e: Exception) {
            Log.w(TAG, "Installed apps query failed", e)
        }

        // 2. Apps run in the last 7 days (fill gaps left by package visibility limits)
        val nowMs = System.currentTimeMillis()
        val startMs = nowMs - INVENTORY_LOOKBACK_DAYS * DAY_MS
        try {
            val stats = usageStatsManager.queryAndAggregateUsageStats(startMs, nowMs)
            for ((pkg, stat) in stats) {
                if (shouldIgnorePackage(pkg)) continue
                if (itemsByPackage.containsKey(pkg)) continue
                if (stat.totalTimeInForeground <= 0L && stat.lastTimeUsed <= 0L) continue
                val label = resolveFallbackDisplayName(pkg)
                itemsByPackage[pkg] = AppInventoryItemDto(
                    identifier = pkg,
                    displayName = label,
                    platform = "android",
                    source = "usage",
                    category = categorizeApp(pkg, label)
                )
            }
        } catch (e: Exception) {
            Log.w(TAG, "Usage stats inventory query failed", e)
        }

        return itemsByPackage.values.sortedBy { it.displayName.lowercase() }
    }

    private fun hasUsageStatsPermission(): Boolean {
        return ScreenTimeTracker(appContext).hasUsageStatsPermission()
    }

    private fun shouldIgnorePackage(pkg: String): Boolean {
        if (pkg == appContext.packageName || pkg == "com.android.systemui" || pkg == "android") return true
        val lower = pkg.lowercase()
        return lower.contains("launcher") || lower.contains("permissioncontroller")
    }

    private fun resolveFallbackDisplayName(pkg: String): String {
        KNOWN_APP_NAMES[pkg.lowercase()]?.let { return it }
        try {
            val info = packageManager.getApplicationInfo(pkg, 0)
            val label = packageManager.getApplicationLabel(info).toString()
            if (label.isNotBlank() && label != pkg) return label
        } catch (_: Exception) {
            // Package visibility restricted or app uninstalled.
        }
        val parts = pkg.split(".")
            .filter { it.lowercase() !in IGNORED_PKG_SEGMENTS }
        if (parts.isNotEmpty()) {
            return parts.takeLast(2).joinToString(" ") { seg ->
                seg.replaceFirstChar { it.uppercase() }
            }
        }
        return pkg.substringAfterLast('.').replaceFirstChar { it.uppercase() }
    }

    private fun categorizeApp(pkg: String, label: String): String? {
        val combined = "${pkg.lowercase()} ${label.lowercase()}"
        for ((category, keywords) in CATEGORY_RULES) {
            if (keywords.any { it in combined }) return category
        }
        return null
    }

    companion object {
        private const val TAG = "AppInventoryCollector"
        private const val DAY_MS = 24L * 60L * 60L * 1000L
        private const val INVENTORY_LOOKBACK_DAYS = 7

        private val IGNORED_PKG_SEGMENTS = setOf(
            "com", "org", "net", "io", "uk", "de", "fr", "android", "app", "apps", "client", "mobile", "google"
        )

        private val KNOWN_APP_NAMES = mapOf(
            "com.android.chrome" to "Chrome",
            "com.brave.browser" to "Brave",
            "org.mozilla.firefox" to "Firefox",
            "com.microsoft.emmx" to "Microsoft Edge",
            "com.opera.browser" to "Opera",
            "com.sec.android.app.sbrowser" to "Samsung Internet",
            "com.google.android.youtube" to "YouTube",
            "com.google.android.gm" to "Gmail",
            "com.google.android.apps.maps" to "Google Maps",
            "com.google.android.apps.photos" to "Google Photos",
            "com.google.android.apps.messaging" to "Google Messages",
            "com.google.android.googlequicksearchbox" to "Google",
            "com.instagram.android" to "Instagram",
            "com.facebook.katana" to "Facebook",
            "com.facebook.orca" to "Messenger",
            "com.whatsapp" to "WhatsApp",
            "org.telegram.messenger" to "Telegram",
            "org.thoughtcrime.securesms" to "Signal",
            "com.zhiliaoapp.musically" to "TikTok",
            "com.snapchat.android" to "Snapchat",
            "com.discord" to "Discord",
            "com.roblox.client" to "Roblox",
            "com.spotify.music" to "Spotify",
            "com.netflix.mediaclient" to "Netflix",
            "com.amazon.avod.thirdpartyclient" to "Prime Video",
            "com.twitch.android.app" to "Twitch",
            "com.reddit.frontpage" to "Reddit",
            "com.twitter.android" to "X / Twitter",
            "com.deliveroo.orderapp" to "Deliveroo",
            "com.ubercab.eats" to "Uber Eats",
            "com.android.settings" to "Settings"
        )

        private val CATEGORY_RULES = listOf(
            "Social & Chat" to listOf(
                "discord", "slack", "teams", "whatsapp", "instagram", "snapchat",
                "tiktok", "musically", "facebook", "messenger", "twitter", "reddit",
                "telegram", "signal", "messaging"
            ),
            "Games" to listOf(
                "roblox", "minecraft", "fortnite", "steam", "supercell", "clash",
                "brawl", "candycrush", "game"
            ),
            "Video & Music" to listOf(
                "youtube", "spotify", "netflix", "twitch", "prime video", "avod",
                "vlc", "disney", "music", "podcast"
            ),
            "Browsing" to listOf(
                "chrome", "msedge", "emmx", "firefox", "safari", "brave", "opera",
                "sbrowser", "quicksearchbox"
            ),
            "Productivity" to listOf(
                "gmail", "outlook", "docs", "sheets", "slides", "calendar", "notes",
                "calculator", "maps", "settings"
            )
        )
    }
}
