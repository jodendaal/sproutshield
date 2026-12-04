package com.sproutshield.child.service

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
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

    fun hasUsageStatsPermission(): Boolean {
        val appOps = appContext.getSystemService(Context.APP_OPS_SERVICE) as? AppOpsManager ?: return false
        val mode = appOps.unsafeCheckOpNoThrow(
            AppOpsManager.OPSTR_GET_USAGE_STATS,
            Process.myUid(),
            appContext.packageName
        )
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

    private fun startOfTodayMs(): Long {
        val cal = Calendar.getInstance()
        cal.set(Calendar.HOUR_OF_DAY, 0)
        cal.set(Calendar.MINUTE, 0)
        cal.set(Calendar.SECOND, 0)
        cal.set(Calendar.MILLISECOND, 0)
        return cal.timeInMillis
    }

    companion object {
        private const val PREFS_NAME = "sproutshield_usage_prefs"
        private const val KEY_LAST_USAGE_SYNC_AT = "last_usage_sync_at"

        fun usageAccessSettingsIntent(): Intent = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)
    }
}
