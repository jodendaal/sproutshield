package com.sproutshield.child.service

import com.sproutshield.child.data.model.LocationRule
import com.sproutshield.child.data.model.toPolicy
import com.sproutshield.child.data.remote.model.PolicyResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SproutWorkerLocationTest {

    @Test
    fun `isLocationFresh accepts recent elapsedRealtime fix and rejects stale fix`() {
        val maxAgeMs = LocationTracker.DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS // 2 minutes
        val nowNanos = 1_000_000_000_000L

        // 45 seconds old -> fresh
        val freshNanos = nowNanos - 45_000L * 1_000_000L
        assertTrue(
            LocationTracker.isLocationFresh(
                fixElapsedRealtimeNanos = freshNanos,
                nowElapsedRealtimeNanos = nowNanos,
                fixWallTimeMs = 0L,
                nowWallTimeMs = 0L,
                maxAgeMs = maxAgeMs
            )
        )

        // 18 minutes old (stale cached fix) -> rejected
        val staleNanos = nowNanos - 18L * 60_000L * 1_000_000L
        assertFalse(
            LocationTracker.isLocationFresh(
                fixElapsedRealtimeNanos = staleNanos,
                nowElapsedRealtimeNanos = nowNanos,
                fixWallTimeMs = 0L,
                nowWallTimeMs = 0L,
                maxAgeMs = maxAgeMs
            )
        )
    }

    @Test
    fun `isLocationFresh falls back to wall time when elapsedRealtime is zero and rejects missing timestamps`() {
        val maxAgeMs = LocationTracker.DEFAULT_BACKGROUND_CACHE_MAX_AGE_MS
        val nowMs = 1_700_000_000_000L

        assertTrue(
            LocationTracker.isLocationFresh(
                fixElapsedRealtimeNanos = 0L,
                nowElapsedRealtimeNanos = 500_000_000L,
                fixWallTimeMs = nowMs - 60_000L,
                nowWallTimeMs = nowMs,
                maxAgeMs = maxAgeMs
            )
        )
        assertFalse(
            LocationTracker.isLocationFresh(
                fixElapsedRealtimeNanos = 0L,
                nowElapsedRealtimeNanos = 500_000_000L,
                fixWallTimeMs = nowMs - 5L * 60_000L,
                nowWallTimeMs = nowMs,
                maxAgeMs = maxAgeMs
            )
        )
        assertFalse(
            LocationTracker.isLocationFresh(
                fixElapsedRealtimeNanos = 0L,
                nowElapsedRealtimeNanos = 500_000_000L,
                fixWallTimeMs = 0L,
                nowWallTimeMs = nowMs,
                maxAgeMs = maxAgeMs
            )
        )
    }

    @Test
    fun `adaptive idle backoff stays fast while moving and ramps down when stationary or blocked`() {
        // Initial / moving while locked -> streak 0 -> 14m interval (runs on every 15m tick)
        assertEquals(SproutWorker.IDLE_ACTIVE_INTERVAL_MS, SproutWorker.computeIdleSyncIntervalMs(0))

        // Stationary or no fix/signal in school bag -> ramps 0 -> 1 (30m) -> 2 (60m) -> 3 (60m)
        val streak1 = SproutWorker.nextStationaryStreak(currentStreak = 0, movedOrFirstFix = false)
        assertEquals(1, streak1)
        assertEquals(SproutWorker.IDLE_WARM_BACKOFF_MS, SproutWorker.computeIdleSyncIntervalMs(streak1))

        val streak2 = SproutWorker.nextStationaryStreak(currentStreak = streak1, movedOrFirstFix = false)
        assertEquals(2, streak2)
        assertEquals(SproutWorker.IDLE_MAX_BACKOFF_MS, SproutWorker.computeIdleSyncIntervalMs(streak2))

        val streak3 = SproutWorker.nextStationaryStreak(currentStreak = streak2, movedOrFirstFix = false)
        assertEquals(3, streak3)
        assertEquals(SproutWorker.IDLE_MAX_BACKOFF_MS, SproutWorker.computeIdleSyncIntervalMs(streak3))

        // Subsequent movement resets streak back to 0 (14m)
        val resetStreak = SproutWorker.nextStationaryStreak(currentStreak = streak3, movedOrFirstFix = true)
        assertEquals(0, resetStreak)
        assertEquals(SproutWorker.IDLE_ACTIVE_INTERVAL_MS, SproutWorker.computeIdleSyncIntervalMs(resetStreak))
    }

    @Test
    fun `shouldTriggerNetworkLocationSync gates unvalidated networks and respects transport cooldowns`() {
        // Unpaired, unvalidated (e.g. signal-blocked pouch edge), or unchanged handle -> never trigger
        assertFalse(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = false,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = true,
                isInteractiveUnlocked = true,
                elapsedSinceLastTriggerMs = Long.MAX_VALUE
            )
        )
        assertFalse(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = false,
                networkChanged = true,
                isWifi = true,
                isInteractiveUnlocked = true,
                elapsedSinceLastTriggerMs = Long.MAX_VALUE
            )
        )
        assertFalse(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = false,
                isWifi = true,
                isInteractiveUnlocked = true,
                elapsedSinceLastTriggerMs = Long.MAX_VALUE
            )
        )

        // Wi-Fi arrival (e.g. walking into home Wi-Fi) triggers after 2m cooldown, debounces <2m
        assertFalse(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = true,
                isInteractiveUnlocked = false,
                elapsedSinceLastTriggerMs = 60_000L
            )
        )
        assertTrue(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = true,
                isInteractiveUnlocked = false,
                elapsedSinceLastTriggerMs = SproutWorker.WIFI_TRANSITION_COOLDOWN_MS
            )
        )

        // Locked cellular transition enforces 15m cooldown (prevents leaky pouch flapping)
        assertFalse(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = false,
                isInteractiveUnlocked = false,
                elapsedSinceLastTriggerMs = 5L * 60_000L
            )
        )
        assertTrue(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = false,
                isInteractiveUnlocked = false,
                elapsedSinceLastTriggerMs = SproutWorker.CELL_LOCKED_TRANSITION_COOLDOWN_MS
            )
        )

        // Unlocked cellular transition allows 3m cooldown
        assertTrue(
            SproutWorker.shouldTriggerNetworkLocationSync(
                isPaired = true,
                isValidatedInternet = true,
                networkChanged = true,
                isWifi = false,
                isInteractiveUnlocked = true,
                elapsedSinceLastTriggerMs = SproutWorker.CELL_INTERACTIVE_TRANSITION_COOLDOWN_MS
            )
        )
    }

    @Test
    fun `classifyPrecision distinguishes precise GPS from coarse network fixes`() {
        assertEquals("precise", LocationTracker.classifyPrecision("gps", 12f))
        assertEquals("precise", LocationTracker.classifyPrecision("fused", 45f))
        assertEquals("approximate", LocationTracker.classifyPrecision("fused", 180f))
        assertEquals("approximate", LocationTracker.classifyPrecision("network", null))
        assertEquals("precise", LocationTracker.classifyPrecision("gps", null))
    }

    @Test
    fun `highDetailTrail tightens displacement and active interval`() {
        assertEquals(30.0, SproutWorker.effectiveDisplacementMeters(false), 0.01)
        assertEquals(15.0, SproutWorker.effectiveDisplacementMeters(true), 0.01)
        assertEquals(5L * 60_000L, SproutWorker.effectiveActiveLocationIntervalMs(false))
        assertEquals(2L * 60_000L, SproutWorker.effectiveActiveLocationIntervalMs(true))
    }

    @Test
    fun `GeofenceManager computePlacesSignature is order-independent and detects changes`() {
        val home = LocationRule("Home", 51.2600, -1.0800, 150.0, "alert", id = "home")
        val school = LocationRule("School", 51.2700, -1.0900, 350.0, "alert", id = "school")

        val sigA = GeofenceManager.computePlacesSignature(listOf(home, school))
        val sigB = GeofenceManager.computePlacesSignature(listOf(school, home))
        assertEquals(sigA, sigB)

        val schoolMoved = school.copy(radiusMeters = 400.0)
        val sigC = GeofenceManager.computePlacesSignature(listOf(home, schoolMoved))
        assertNotEquals(sigA, sigC)
        assertEquals("", GeofenceManager.computePlacesSignature(emptyList()))
    }

    @Test
    fun `PolicyResponse toPolicy preserves LocationRule id`() {
        val dto = PolicyResponse(
            version = 3,
            locationRules = listOf(
                mapOf(
                    "id" to "place-school-1",
                    "name" to "Connor School",
                    "latitude" to 51.2700,
                    "longitude" to -1.0900,
                    "radius_meters" to 350.0,
                    "action" to "alert"
                )
            )
        )
        val policy = dto.toPolicy()
        assertEquals(1, policy.locationRules.size)
        assertEquals("place-school-1", policy.locationRules[0].id)
        assertEquals("Connor School", policy.locationRules[0].name)
        assertEquals(350.0, policy.locationRules[0].radiusMeters, 0.01)
    }
}
