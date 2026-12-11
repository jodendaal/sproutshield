package com.sproutshield.child.service

import com.sproutshield.child.data.model.AppDailyLimit
import com.sproutshield.child.data.model.Policy
import com.sproutshield.child.data.model.ScheduleRoutine
import com.sproutshield.child.data.model.ScreenTimeSettings
import com.sproutshield.child.data.model.TimeGrant
import com.sproutshield.child.data.model.WebFilteringSettings
import com.sproutshield.child.data.model.toPolicy
import com.sproutshield.child.data.remote.model.AppDailyLimitDto
import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.ScheduleRoutineDto
import com.sproutshield.child.data.remote.model.ScreenTimeSettingsDto
import com.sproutshield.child.service.dns.DnsDecisionKind
import com.sproutshield.child.service.dns.DnsPolicyEvaluator
import com.sproutshield.child.service.dns.DnsWireCodec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDateTime

class ScreenTimeEvaluatorTest {

    @Test
    fun `parses screen_time DTO fields into domain Policy`() {
        val futureIso = Instant.ofEpochMilli(2_000_000_000_000L).toString()
        val response = PolicyResponse(
            version = 7,
            screenTime = ScreenTimeSettingsDto(
                internetPaused = true,
                pauseUntil = futureIso,
                dailyLimitMinutes = 90,
                appLimits = listOf(AppDailyLimitDto(target = "youtube", dailyMinutes = 30)),
                schedules = listOf(
                    ScheduleRoutineDto(
                        id = "bedtime",
                        name = "Bedtime",
                        enabled = true,
                        daysOfWeek = listOf(7, 1, 2, 3, 4),
                        startTime = "21:00",
                        endTime = "07:00",
                        mode = "pause_internet"
                    )
                )
            )
        )

        val policy = response.toPolicy()
        assertTrue(policy.screenTime.internetPaused)
        assertEquals(2_000_000_000_000L, policy.screenTime.pauseUntilEpochMs)
        assertEquals(90, policy.screenTime.dailyLimitMinutes)
        assertEquals(1, policy.screenTime.appLimits.size)
        assertEquals(1, policy.screenTime.schedules.size)
        assertEquals(setOf(7, 1, 2, 3, 4), policy.screenTime.schedules.first().daysOfWeek)
    }

    @Test
    fun `overnight schedule respects evening start weekday`() {
        val bedtime = ScheduleRoutine(
            id = "bedtime",
            name = "School Night Bedtime",
            enabled = true,
            daysOfWeek = setOf(7, 1, 2, 3, 4),
            startTime = "21:00",
            endTime = "07:00",
            mode = "pause_internet"
        )

        // Thu 22:00 -> active
        assertTrue(ScreenTimeEvaluator.isScheduleActive(bedtime, LocalDateTime.of(2026, 12, 10, 22, 0)))
        // Fri 06:30 (spillover from Thu) -> active
        assertTrue(ScreenTimeEvaluator.isScheduleActive(bedtime, LocalDateTime.of(2026, 12, 11, 6, 30)))
        // Fri 22:00 -> inactive
        assertFalse(ScreenTimeEvaluator.isScheduleActive(bedtime, LocalDateTime.of(2026, 12, 11, 22, 0)))
        // Mon 07:00 -> inactive
        assertFalse(ScreenTimeEvaluator.isScheduleActive(bedtime, LocalDateTime.of(2026, 12, 14, 7, 0)))
    }

    @Test
    fun `evaluateApp exempts dialer and systemui while enforcing aliases and daily limits`() {
        val policy = Policy(
            version = 1,
            screenTime = ScreenTimeSettings(
                dailyLimitMinutes = 120,
                appLimits = listOf(com.sproutshield.child.data.model.AppDailyLimit("youtube", 30)),
                schedules = listOf(
                    ScheduleRoutine(
                        id = "school",
                        name = "School",
                        enabled = true,
                        daysOfWeek = setOf(1, 2, 3, 4, 5),
                        startTime = "08:30",
                        endTime = "15:30",
                        mode = "block_selected",
                        blockedApps = setOf("roblox")
                    )
                )
            )
        )

        val schoolTime = LocalDateTime.of(2026, 12, 7, 10, 0)
        // Dialer & self always exempt
        assertFalse(
            ScreenTimeEvaluator.evaluateApp(
                policy,
                "com.google.android.dialer",
                "com.sproutshield.child",
                localNow = schoolTime
            ).shouldBlock
        )
        // Alias roblox -> com.roblox.client blocked during school
        val roblox = ScreenTimeEvaluator.evaluateApp(
            policy,
            "com.roblox.client",
            "com.sproutshield.child",
            localNow = schoolTime
        )
        assertTrue(roblox.shouldBlock)
        assertEquals("schedule:School", roblox.reasonCode)

        // Daily YouTube limit (30m = 1800s) enforced in evening
        val evening = LocalDateTime.of(2026, 12, 7, 19, 0)
        val yt = ScreenTimeEvaluator.evaluateApp(
            policy,
            "com.google.android.youtube",
            "com.sproutshield.child",
            todayUsageSecondsByPackage = mapOf("com.google.android.youtube" to 1800),
            localNow = evening
        )
        assertTrue(yt.shouldBlock)
        assertEquals("daily_app_limit:youtube", yt.reasonCode)
    }

    @Test
    fun `dns evaluator enforces pause_until expiry and schedule blocks`() {
        val nowMs = 1_700_000_000_000L
        val policy = Policy(
            version = 2,
            webFiltering = WebFilteringSettings(enabled = false),
            screenTime = ScreenTimeSettings(
                internetPaused = true,
                pauseUntilEpochMs = nowMs + 60_000L
            )
        )

        val evaluator = DnsPolicyEvaluator.compile(policy)
        assertEquals(
            DnsDecisionKind.BLOCK_NXDOMAIN,
            evaluator.evaluate("www.youtube.com", DnsWireCodec.TYPE_A, nowMs, LocalDateTime.of(2026, 12, 7, 12, 0)).kind
        )
        assertEquals(
            DnsDecisionKind.BYPASS_UPSTREAM,
            evaluator.evaluate("connectivitycheck.gstatic.com", DnsWireCodec.TYPE_A, nowMs, LocalDateTime.of(2026, 12, 7, 12, 0)).kind
        )
        // After expiry, falls through to filtering_disabled
        assertEquals(
            DnsDecisionKind.BYPASS_UPSTREAM,
            evaluator.evaluate("www.youtube.com", DnsWireCodec.TYPE_A, nowMs + 120_000L, LocalDateTime.of(2026, 12, 7, 12, 2)).kind
        )
    }

    @Test
    fun `bonus time grants extend device limit, app limit, and schedule bypass until expiry`() {
        val localNow = LocalDateTime.of(2026, 12, 10, 21, 10)
        val nowMs = localNow.atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()

        val policy = Policy(
            version = 2,
            screenTime = ScreenTimeSettings(
                dailyLimitMinutes = 60,
                appLimits = listOf(AppDailyLimit(target = "roblox", dailyMinutes = 30)),
                schedules = listOf(
                    ScheduleRoutine(
                        id = "bedtime",
                        name = "Bedtime",
                        enabled = true,
                        daysOfWeek = setOf(4), // Thursday 2026-12-10
                        startTime = "21:00",
                        endTime = "07:00",
                        mode = "block_selected",
                        blockedApps = setOf("roblox")
                    )
                ),
                allowTimeRequests = true,
                timeGrants = listOf(
                    TimeGrant(
                        id = "g-dev",
                        scope = "device",
                        bonusMinutes = 15,
                        grantedAtEpochMs = nowMs - 60_000L,
                        expiresAtEpochMs = nowMs + 3_600_000L
                    ),
                    TimeGrant(
                        id = "g-app",
                        scope = "app",
                        target = "roblox",
                        bonusMinutes = 15,
                        grantedAtEpochMs = nowMs - 60_000L,
                        expiresAtEpochMs = nowMs + 3_600_000L
                    ),
                    TimeGrant(
                        id = "g-sched",
                        scope = "schedule",
                        target = "Bedtime",
                        bonusMinutes = 15,
                        grantedAtEpochMs = nowMs - 60_000L,
                        expiresAtEpochMs = nowMs + 15 * 60_000L
                    )
                )
            )
        )

        // 40m Roblox usage + 65m total usage: allowed because app cap is 30+15=45m, device cap is 60+15=75m, and Bedtime is bypassed
        val allowed = ScreenTimeEvaluator.evaluateApp(
            policy = policy,
            packageName = "com.roblox.client",
            selfPackageName = "com.sproutshield.child",
            todayUsageSecondsByPackage = mapOf("com.roblox.client" to 40 * 60, "com.other.app" to 25 * 60),
            localNow = localNow,
            nowEpochMs = nowMs
        )
        assertFalse(allowed.shouldBlock)

        // After schedule grant expires (+20m), Bedtime blocks Roblox again
        val blockedAfterScheduleExpiry = ScreenTimeEvaluator.evaluateApp(
            policy = policy,
            packageName = "com.roblox.client",
            selfPackageName = "com.sproutshield.child",
            todayUsageSecondsByPackage = mapOf("com.roblox.client" to 40 * 60, "com.other.app" to 25 * 60),
            localNow = localNow.plusMinutes(20),
            nowEpochMs = nowMs + 20 * 60_000L
        )
        assertTrue(blockedAfterScheduleExpiry.shouldBlock)
        assertEquals("schedule:Bedtime", blockedAfterScheduleExpiry.reasonCode)

        // When only per-app limits exist (no overall device dailyLimitMinutes), a device bonus grant also extends the app limit
        val appOnlyPolicy = Policy(
            version = 3,
            screenTime = ScreenTimeSettings(
                dailyLimitMinutes = null,
                appLimits = listOf(AppDailyLimit(target = "com.google.android.youtube", dailyMinutes = 5)),
                timeGrants = listOf(
                    TimeGrant(
                        id = "g-dev-only",
                        scope = "device",
                        bonusMinutes = 15,
                        grantedAtEpochMs = nowMs - 60_000L,
                        expiresAtEpochMs = nowMs + 3_600_000L
                    )
                )
            )
        )
        val ytAllowed = ScreenTimeEvaluator.evaluateApp(
            policy = appOnlyPolicy,
            packageName = "com.google.android.youtube",
            selfPackageName = "com.sproutshield.child",
            todayUsageSecondsByPackage = mapOf("com.google.android.youtube" to 10 * 60),
            localNow = localNow,
            nowEpochMs = nowMs
        )
        assertFalse(ytAllowed.shouldBlock)
    }
}
