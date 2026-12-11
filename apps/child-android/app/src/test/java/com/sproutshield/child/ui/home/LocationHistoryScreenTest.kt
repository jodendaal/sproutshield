package com.sproutshield.child.ui.home

import android.view.MotionEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LocationHistoryScreenTest {

    @Test
    fun `returns null when points list is empty`() {
        assertNull(computeInitialHistoryCameraPlan(emptyList()))
    }

    @Test
    fun `centers at default zoom for a single point`() {
        val plan = computeInitialHistoryCameraPlan(listOf(51.5074 to -0.1278))
        assertEquals(
            InitialMapCameraPlan.CenterAt(
                latitude = 51.5074,
                longitude = -0.1278,
                zoom = DEFAULT_HISTORY_MAP_ZOOM
            ),
            plan
        )
    }

    @Test
    fun `centers at midpoint with default zoom for tightly clustered points`() {
        val points = listOf(
            51.50740 to -0.12780,
            51.50744 to -0.12786,
            51.50742 to -0.12783
        )
        val plan = computeInitialHistoryCameraPlan(points)
        assertTrue(plan is InitialMapCameraPlan.CenterAt)
        val center = plan as InitialMapCameraPlan.CenterAt
        assertEquals(51.50742, center.latitude, 1e-6)
        assertEquals(-0.12783, center.longitude, 1e-6)
        assertEquals(DEFAULT_HISTORY_MAP_ZOOM, center.zoom, 1e-6)
    }

    @Test
    fun `fits bounds with max zoom cap for spread-out points`() {
        val points = listOf(
            51.5074 to -0.1278,
            51.5200 to -0.1000
        )
        val plan = computeInitialHistoryCameraPlan(points)
        assertEquals(
            InitialMapCameraPlan.FitBounds(maxZoom = MAX_INITIAL_HISTORY_FIT_ZOOM),
            plan
        )
    }

    @Test
    fun `disallows parent intercept during touch down pointer down and move`() {
        assertTrue(shouldDisallowParentIntercept(MotionEvent.ACTION_DOWN) == true)
        assertTrue(shouldDisallowParentIntercept(MotionEvent.ACTION_POINTER_DOWN) == true)
        assertTrue(shouldDisallowParentIntercept(MotionEvent.ACTION_MOVE) == true)
    }

    @Test
    fun `allows parent intercept again on touch up and cancel`() {
        assertFalse(shouldDisallowParentIntercept(MotionEvent.ACTION_UP) == true)
        assertEquals(false, shouldDisallowParentIntercept(MotionEvent.ACTION_UP))
        assertEquals(false, shouldDisallowParentIntercept(MotionEvent.ACTION_CANCEL))
    }

    @Test
    fun `returns null for unrelated motion events`() {
        assertNull(shouldDisallowParentIntercept(MotionEvent.ACTION_HOVER_MOVE))
    }

    @Test
    fun `playback advances at even pace regardless of timestamp gaps`() {
        // 6-hour gap between point 0 and 1, 1-minute gap between point 1 and 2
        val timestamps = listOf(0L, 6 * 3600_000L, 6 * 3600_000L + 60_000L)
        val ticksPerSegment = (1000L / PLAYBACK_TICK_MS).toInt()
        var progress = 0.0
        for (i in 0 until ticksPerSegment) {
            val (next, finished) = advancePlaybackProgress(progress, timestamps.size - 1, speed = 1.0)
            assertFalse(finished)
            progress = next
        }
        assertEquals(1.0, progress, 1e-6)
        assertEquals(timestamps[1], timestampAtPlaybackProgress(timestamps, progress))

        var finishedAtEnd = false
        for (i in 0 until ticksPerSegment) {
            val (next, finished) = advancePlaybackProgress(progress, timestamps.size - 1, speed = 1.0)
            progress = next
            finishedAtEnd = finished
        }
        assertTrue(finishedAtEnd)
        assertEquals(2.0, progress, 1e-6)
        assertEquals(timestamps[2], timestampAtPlaybackProgress(timestamps, progress))
    }

    @Test
    fun `timestampAtPlaybackProgress and playbackProgressFromTimestamp round-trip`() {
        val timestamps = listOf(1000L, 11000L, 12000L)
        assertEquals(1000L, timestampAtPlaybackProgress(timestamps, -1.0))
        assertEquals(6000L, timestampAtPlaybackProgress(timestamps, 0.5))
        assertEquals(11500L, timestampAtPlaybackProgress(timestamps, 1.5))
        assertEquals(12000L, timestampAtPlaybackProgress(timestamps, 5.0))

        assertEquals(0.0, playbackProgressFromTimestamp(timestamps, 500L), 1e-6)
        assertEquals(0.5, playbackProgressFromTimestamp(timestamps, 6000L), 1e-6)
        assertEquals(1.5, playbackProgressFromTimestamp(timestamps, 11500L), 1e-6)
        assertEquals(2.0, playbackProgressFromTimestamp(timestamps, 20000L), 1e-6)
    }

    @Test
    fun `advancePlaybackProgress scales with speed and clamps at maxIndex`() {
        val (pHalf, finHalf) = advancePlaybackProgress(0.0, maxIndex = 3, speed = 0.5)
        assertFalse(finHalf)
        assertEquals(0.025, pHalf, 1e-6)

        val (p2x, fin2x) = advancePlaybackProgress(0.0, maxIndex = 3, speed = 2.0)
        assertFalse(fin2x)
        assertEquals(0.10, p2x, 1e-6)

        val (p10x, fin10x) = advancePlaybackProgress(2.8, maxIndex = 3, speed = 10.0)
        assertTrue(fin10x)
        assertEquals(3.0, p10x, 1e-6)
    }

    @Test
    fun `getAdjacentPlaybackIndices handles integer and fractional progress`() {
        assertEquals(null to 1, getAdjacentPlaybackIndices(0.0, 3))
        assertEquals(0 to 1, getAdjacentPlaybackIndices(0.4, 3))
        assertEquals(0 to 2, getAdjacentPlaybackIndices(1.0, 3))
        assertEquals(2 to null, getAdjacentPlaybackIndices(3.0, 3))
    }
}
