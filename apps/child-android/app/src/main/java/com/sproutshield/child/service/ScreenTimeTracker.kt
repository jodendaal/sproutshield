package com.sproutshield.child.service

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Process
import android.provider.Settings
import com.sproutshield.child.data.remote.model.AppUsageEntryDto
import java.time.Instant
import java.time.format.DateTimeFormatter
import java.util.Calendar

/**
 * Tracks app usage via Android's UsageStatsManager and produces session entries
 * matching the SproutShield backend `/devices/{id}/usage` contract.
 */
class ScreenTimeTracker(context: Context) {

    private val appContext = context.applicationContext
    private val usageStatsManager = appContext.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
    private val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    data class UsageBatch(
        val entries: List<AppUsageEntryDto>,
        val windowEndMs: Long
    )

    data class AppUsageSummary(
        val packageName: String,
        val displayName: String,
        val category: String,
        val totalSeconds: Int
    )

    data class AppDailyUsage(
        val packageName: String,
        val displayName: String,
        val category: String,
        val totalSeconds: Int
    )

    data class DailyUsageSummary(
        val dayStartMs: Long,
        val totalSeconds: Int,
        val apps: List<AppDailyUsage>
    )

    /**
     * Lightweight per-package foreground usage seconds since midnight today, without
     * resolving PackageManager labels or categories.
     */
    fun getTodayUsageSecondsByPackage(): Map<String, Int> {
        if (!hasUsageStatsPermission()) return emptyMap()
        val nowMs = System.currentTimeMillis()
        return queryTodayUsageSeconds(startOfDayMs(nowMs), nowMs)
    }

    private fun queryTodayUsageSeconds(startMs: Long, nowMs: Long): Map<String, Int> {
        val totals = mutableMapOf<String, Int>()
        val events = usageStatsManager.queryEvents(startMs, nowMs)
        val event = UsageEvents.Event()
        val activeStarts = mutableMapOf<String, Long>()

        while (events.hasNextEvent()) {
            events.getNextEvent(event)
            val pkg = event.packageName ?: continue
            if (shouldIgnorePackage(pkg)) continue

            when (event.eventType) {
                UsageEvents.Event.ACTIVITY_RESUMED -> activeStarts[pkg] = event.timeStamp
                UsageEvents.Event.ACTIVITY_PAUSED,
                UsageEvents.Event.ACTIVITY_STOPPED -> {
                    val startedMs = activeStarts.remove(pkg) ?: continue
                    val durationSec = ((event.timeStamp - startedMs) / 1000L).toInt()
                    if (durationSec >= 1) {
                        totals[pkg] = (totals[pkg] ?: 0) + durationSec
                    }
                }
            }
        }

        for ((pkg, startedMs) in activeStarts) {
            val durationSec = ((nowMs - startedMs) / 1000L).toInt()
            if (durationSec >= 1) {
                totals[pkg] = (totals[pkg] ?: 0) + durationSec
            }
        }
        return totals
    }

    /**
     * Collect aggregated foreground screen time for the last [days] days
     * (1 = today since midnight, 7 = last 7 days) for display in the on-device
     * "My Activity" view.
     */
    fun getUsageSummary(days: Int = 1, limit: Int = 12): List<AppUsageSummary> {
        if (!hasUsageStatsPermission()) return emptyList()

        val nowMs = System.currentTimeMillis()
        val totals = if (days <= 1) {
            queryTodayUsageSeconds(startOfDayMs(nowMs), nowMs)
        } else {
            val cal = Calendar.getInstance()
            cal.set(Calendar.HOUR_OF_DAY, 0)
            cal.set(Calendar.MINUTE, 0)
            cal.set(Calendar.SECOND, 0)
            cal.set(Calendar.MILLISECOND, 0)
            cal.add(Calendar.DAY_OF_YEAR, -(days - 1))
            val startMs = cal.timeInMillis
            val map = mutableMapOf<String, Int>()
            val stats = usageStatsManager.queryAndAggregateUsageStats(startMs, nowMs)
            for ((pkg, stat) in stats) {
                if (shouldIgnorePackage(pkg)) continue
                val sec = (stat.totalTimeInForeground / 1000L).toInt()
                if (sec >= 1) {
                    map[pkg] = (map[pkg] ?: 0) + sec
                }
            }
            map
        }

        val pm = appContext.packageManager
        return totals.entries
            .filter { it.value > 0 }
            .sortedByDescending { it.value }
            .take(limit)
            .map { (pkg, seconds) ->
                val label = resolveAppDisplayName(pm, pkg)
                val category = categorizeApp(pkg, label)
                AppUsageSummary(pkg, label, category, seconds)
            }
    }

    fun getTodayUsageSummary(limit: Int = 10): List<AppUsageSummary> = getUsageSummary(days = 1, limit = limit)

    /**
     * Collect per-day foreground screen time for the last [days] days,
     * including days with no usage. Each day contains the top [limit] apps
     * by screen time for that day.
     */
    fun getDailyUsageSummary(days: Int, limit: Int = 8): List<DailyUsageSummary> {
        if (!hasUsageStatsPermission() || days <= 0) return emptyList()

        val nowMs = System.currentTimeMillis()
        val todayStartMs = startOfDayMs(nowMs)
        val startMs = todayStartMs - (days - 1) * DAY_MS

        val stats = usageStatsManager.queryUsageStats(
            UsageStatsManager.INTERVAL_DAILY,
            startMs,
            nowMs
        ) ?: emptyList()

        val dayMap = mutableMapOf<Long, MutableMap<String, Int>>()
        for (i in 0 until days) {
            dayMap[startMs + i * DAY_MS] = mutableMapOf()
        }

        val pm = appContext.packageManager
        for (stat in stats) {
            val pkg = stat.packageName ?: continue
            if (shouldIgnorePackage(pkg)) continue
            val sec = (stat.totalTimeInForeground / 1000L).toInt()
            if (sec < 1) continue
            val dayStart = startOfDayMs(stat.firstTimeStamp)
            if (dayStart < startMs || dayStart >= startMs + days * DAY_MS) continue
            val bucket = dayMap[dayStart] ?: continue
            bucket[pkg] = (bucket[pkg] ?: 0) + sec
        }

        return dayMap.entries
            .sortedBy { it.key }
            .map { (dayStart, totals) ->
                val appList = totals.entries
                    .sortedByDescending { it.value }
                    .take(limit)
                    .map { (pkg, sec) ->
                        val label = resolveAppDisplayName(pm, pkg)
                        val category = categorizeApp(pkg, label)
                        AppDailyUsage(pkg, label, category, sec)
                    }
                val dayTotal = appList.sumOf { it.totalSeconds }
                DailyUsageSummary(dayStart, dayTotal, appList)
            }
    }

    private fun shouldIgnorePackage(pkg: String): Boolean {
        if (pkg == appContext.packageName || pkg == "com.android.systemui" || pkg == "android") return true
        val lower = pkg.lowercase()
        return lower.contains("launcher") || lower.contains("permissioncontroller")
    }

    private fun resolveAppDisplayName(pm: android.content.pm.PackageManager, pkg: String): String {
        val lower = pkg.lowercase()
        KNOWN_APP_NAMES[lower]?.let { return it }
        try {
            val info = pm.getApplicationInfo(pkg, 0)
            val label = pm.getApplicationLabel(info).toString()
            if (label.isNotBlank() && label != pkg) return label
        } catch (_: Exception) {
            // Package visibility restricted on Android 11+; fall back to smart prettifier.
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

    private fun categorizeApp(pkg: String, label: String): String {
        val combined = "${pkg.lowercase()} ${label.lowercase()}"
        for ((category, keywords) in CATEGORY_RULES) {
            if (keywords.any { it in combined }) return category
        }
        return "Other"
    }

    fun hasUsageStatsPermission(): Boolean {
        val appOps = appContext.getSystemService(Context.APP_OPS_SERVICE) as? AppOpsManager ?: return false
        val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            appOps.unsafeCheckOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                appContext.packageName
            )
        } else {
            @Suppress("DEPRECATION")
            appOps.checkOpNoThrow(
                AppOpsManager.OPSTR_GET_USAGE_STATS,
                Process.myUid(),
                appContext.packageName
            )
        }
        return mode == AppOpsManager.MODE_ALLOWED
    }

    /**
     * Collect foreground app sessions since the last successful upload
     * (defaulting to start of today on first run, capped at 24 hours).
     */
    fun collectPendingUsage(): UsageBatch {
        val nowMs = System.currentTimeMillis()
        if (!hasUsageStatsPermission()) {
            return UsageBatch(emptyList(), nowMs)
        }

        val lastSyncMs = prefs.getLong(KEY_LAST_USAGE_SYNC_AT, 0L)
        val defaultStartMs = startOfTodayMs()
        val maxLookbackMs = nowMs - 24L * 60L * 60L * 1000L
        val startMs = when {
            lastSyncMs <= 0L -> maxOf(defaultStartMs, maxLookbackMs)
            lastSyncMs > nowMs -> maxLookbackMs
            else -> maxOf(lastSyncMs, maxLookbackMs)
        }

        val events = usageStatsManager.queryEvents(startMs, nowMs)
        val event = UsageEvents.Event()
        val activeStarts = mutableMapOf<String, Long>()
        val entries = mutableListOf<AppUsageEntryDto>()
        val pm = appContext.packageManager
        val displayNameCache = mutableMapOf<String, String>()
        fun displayNameFor(pkg: String): String =
            displayNameCache.getOrPut(pkg) { resolveAppDisplayName(pm, pkg) }

        while (events.hasNextEvent()) {
            events.getNextEvent(event)
            val pkg = event.packageName ?: continue
            if (pkg == appContext.packageName || pkg == "com.android.systemui") continue

            when (event.eventType) {
                UsageEvents.Event.ACTIVITY_RESUMED -> {
                    activeStarts[pkg] = event.timeStamp
                }
                UsageEvents.Event.ACTIVITY_PAUSED,
                UsageEvents.Event.ACTIVITY_STOPPED -> {
                    val startedMs = activeStarts.remove(pkg) ?: continue
                    val durationSec = ((event.timeStamp - startedMs) / 1000L).toInt()
                    if (durationSec >= 1) {
                        entries.add(
                            AppUsageEntryDto(
                                processName = pkg,
                                displayName = displayNameFor(pkg),
                                windowTitle = null,
                                startedAt = DateTimeFormatter.ISO_INSTANT.format(Instant.ofEpochMilli(startedMs)),
                                durationSeconds = durationSec
                            )
                        )
                    }
                }
            }
        }

        // Flush any currently active foreground session up to nowMs.
        for ((pkg, startedMs) in activeStarts) {
            val durationSec = ((nowMs - startedMs) / 1000L).toInt()
            if (durationSec >= 1) {
                entries.add(
                    AppUsageEntryDto(
                        processName = pkg,
                        displayName = displayNameFor(pkg),
                        windowTitle = null,
                        startedAt = DateTimeFormatter.ISO_INSTANT.format(Instant.ofEpochMilli(startedMs)),
                        durationSeconds = durationSec
                    )
                )
            }
        }

        return UsageBatch(entries, nowMs)
    }

    fun markSynced(windowEndMs: Long) {
        prefs.edit().putLong(KEY_LAST_USAGE_SYNC_AT, windowEndMs).apply()
    }

    private fun startOfDayMs(timestampMs: Long): Long {
        val cal = Calendar.getInstance()
        cal.timeInMillis = timestampMs
        cal.set(Calendar.HOUR_OF_DAY, 0)
        cal.set(Calendar.MINUTE, 0)
        cal.set(Calendar.SECOND, 0)
        cal.set(Calendar.MILLISECOND, 0)
        return cal.timeInMillis
    }

    private fun startOfTodayMs(): Long = startOfDayMs(System.currentTimeMillis())

    companion object {
        private const val PREFS_NAME = "sproutshield_usage_prefs"
        private const val KEY_LAST_USAGE_SYNC_AT = "last_usage_sync_at"
        private const val DAY_MS = 24L * 60L * 60L * 1000L

        private val IGNORED_PKG_SEGMENTS = setOf("com", "org", "net", "io", "uk", "de", "fr", "android", "app", "apps", "client", "mobile", "google")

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
            "Social & Chat" to listOf("discord", "slack", "teams", "whatsapp", "instagram", "snapchat", "tiktok", "musically", "facebook", "messenger", "twitter", "reddit", "telegram", "signal", "messaging"),
            "Games" to listOf("roblox", "minecraft", "fortnite", "steam", "supercell", "clash", "brawl", "candycrush", "game"),
            "Video & Music" to listOf("youtube", "spotify", "netflix", "twitch", "prime video", "avod", "vlc", "disney", "music", "podcast"),
            "Browsing" to listOf("chrome", "msedge", "emmx", "firefox", "safari", "brave", "opera", "sbrowser", "quicksearchbox"),
            "Productivity" to listOf("gmail", "outlook", "docs", "sheets", "slides", "calendar", "notes", "calculator", "maps", "settings")
        )

        fun usageAccessSettingsIntent(): Intent = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)
    }
}
