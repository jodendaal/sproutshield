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
}
