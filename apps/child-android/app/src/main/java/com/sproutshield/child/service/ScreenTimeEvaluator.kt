package com.sproutshield.child.service

import com.sproutshield.child.data.model.Policy
import com.sproutshield.child.data.model.ScheduleRoutine
import com.sproutshield.child.data.model.ScreenTimeSettings
import java.time.LocalDateTime

data class AppBlockDecision(
    val shouldBlock: Boolean,
    val reasonCode: String? = null,
    val userMessage: String? = null
)

/**
 * Pure-Kotlin evaluator for instant pause, recurring schedules, and daily time limits.
 */
object ScreenTimeEvaluator {

    fun isInternetPaused(
        settings: ScreenTimeSettings?,
        nowEpochMs: Long = System.currentTimeMillis()
    ): Boolean {
        if (settings == null || !settings.internetPaused) return false
        val pauseUntil = settings.pauseUntilEpochMs ?: return true
        return pauseUntil > nowEpochMs
    }

    fun hasDnsEnforcement(
        settings: ScreenTimeSettings?,
        nowEpochMs: Long = System.currentTimeMillis()
    ): Boolean {
        if (settings == null) return false
        if (isInternetPaused(settings, nowEpochMs)) return true
        return settings.schedules.any { s ->
            s.enabled && (
                s.mode.equals("pause_internet", ignoreCase = true) ||
                    s.blockedCategories.isNotEmpty() ||
                    s.blockedDomains.isNotEmpty()
                )
        }
    }

    fun isScheduleActive(
        routine: ScheduleRoutine?,
        localNow: LocalDateTime = LocalDateTime.now()
    ): Boolean {
        if (routine == null || !routine.enabled || routine.daysOfWeek.isEmpty()) return false
        val startMin = parseMinutes(routine.startTime) ?: return false
        val endMin = parseMinutes(routine.endTime) ?: return false

        val todayIso = localNow.dayOfWeek.value // 1=Mon .. 7=Sun
        val yesterdayIso = if (todayIso == 1) 7 else todayIso - 1
        val currentMin = localNow.hour * 60 + localNow.minute

        return when {
            startMin < endMin -> todayIso in routine.daysOfWeek && currentMin in startMin until endMin
            startMin > endMin -> (todayIso in routine.daysOfWeek && currentMin >= startMin) ||
                (yesterdayIso in routine.daysOfWeek && currentMin < endMin)
            else -> todayIso in routine.daysOfWeek
        }
    }

    fun evaluateApp(
        policy: Policy,
        packageName: String,
        selfPackageName: String,
        todayUsageSecondsByPackage: Map<String, Int> = emptyMap(),
        dynamicExemptPackages: Set<String> = emptySet(),
        localNow: LocalDateTime = LocalDateTime.now()
    ): AppBlockDecision {
        if (AppTargetMatcher.isAlwaysExemptPackage(packageName, selfPackageName, dynamicExemptPackages)) {
            return AppBlockDecision(false)
        }

        // 1. Always-on app blocks.
        for (rule in policy.appRules) {
            if (rule.action.equals("block", ignoreCase = true) &&
                AppTargetMatcher.matches(rule.packageName, packageName)
            ) {
                return AppBlockDecision(
                    shouldBlock = true,
                    reasonCode = "blocked_app",
                    userMessage = "$packageName is blocked by your family policy."
                )
            }
        }

        val st = policy.screenTime

        // 2. Active recurring schedules.
        for (schedule in st.schedules) {
            if (!isScheduleActive(schedule, localNow)) continue

            if (schedule.mode.equals("allow_only", ignoreCase = true)) {
                val allowed = schedule.allowedApps.any { AppTargetMatcher.matches(it, packageName) }
                if (!allowed) {
                    return AppBlockDecision(
                        shouldBlock = true,
                        reasonCode = "schedule:${schedule.name}",
                        userMessage = "Paused during \"${schedule.name}\" (${schedule.startTime}–${schedule.endTime})."
                    )
                }
            } else {
                val blocked = schedule.blockedApps.any { AppTargetMatcher.matches(it, packageName) }
                if (blocked) {
                    return AppBlockDecision(
                        shouldBlock = true,
                        reasonCode = "schedule:${schedule.name}",
                        userMessage = "Paused during \"${schedule.name}\" (${schedule.startTime}–${schedule.endTime})."
                    )
                }
            }
        }

        // 3. Per-app daily time limits.
        for (limit in st.appLimits) {
            if (limit.dailyMinutes <= 0 || !AppTargetMatcher.matches(limit.target, packageName)) continue
            val usedSec = todayUsageSecondsByPackage.entries
                .filter { (pkg, _) -> AppTargetMatcher.matches(limit.target, pkg) }
                .sumOf { it.value }
            if (usedSec >= limit.dailyMinutes * 60) {
                return AppBlockDecision(
                    shouldBlock = true,
                    reasonCode = "daily_app_limit:${limit.target}",
                    userMessage = "Daily ${limit.dailyMinutes}-minute limit reached for ${limit.target}."
                )
            }
        }

        // 4. Total daily device screen-time limit.
        val dailyCap = st.dailyLimitMinutes
        if (dailyCap != null && dailyCap > 0) {
            val totalTodaySec = todayUsageSecondsByPackage.values.sum()
            if (totalTodaySec >= dailyCap * 60) {
                return AppBlockDecision(
                    shouldBlock = true,
                    reasonCode = "daily_device_limit",
                    userMessage = "Daily screen-time limit ($dailyCap min) reached for today."
                )
            }
        }

        return AppBlockDecision(false)
    }

    private fun parseMinutes(hhmm: String): Int? {
        val parts = hhmm.trim().split(":")
        if (parts.size != 2) return null
        val hour = parts[0].toIntOrNull() ?: return null
        val minute = parts[1].toIntOrNull() ?: return null
        if (hour !in 0..23 || minute !in 0..59) return null
        return hour * 60 + minute
    }
}
