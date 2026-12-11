package com.sproutshield.child.ui.home

import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.ui.components.StatusTone
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AppBlockedScreenTest {

    @Test
    fun `builds family policy copy for blocked app`() {
        val copy = buildBlockScreenCopy(
            targetName = "TikTok",
            reasonCode = "blocked_app",
            reasonMessage = null,
            isWeb = false
        )
        assertEquals("Family Policy", copy.badgeLabel)
        assertEquals(StatusTone.Danger, copy.tone)
        assertEquals("TikTok was closed", copy.headline)
        assertTrue(copy.message.contains("TikTok"))
        assertTrue(copy.message.contains("family"))
    }

    @Test
    fun `builds active schedule copy`() {
        val copy = buildBlockScreenCopy(
            targetName = "Roblox",
            reasonCode = "schedule:Bedtime",
            reasonMessage = null,
            isWeb = false
        )
        assertEquals("Active Schedule", copy.badgeLabel)
        assertEquals(StatusTone.Warning, copy.tone)
        assertEquals("Roblox was closed", copy.headline)
        assertTrue(copy.message.contains("Bedtime"))
    }

    @Test
    fun `builds daily app limit copy`() {
        val copy = buildBlockScreenCopy(
            targetName = "YouTube",
            reasonCode = "daily_app_limit:youtube",
            reasonMessage = "Daily 30-minute limit reached for youtube.",
            isWeb = false
        )
        assertEquals("Daily App Limit", copy.badgeLabel)
        assertEquals(StatusTone.Warning, copy.tone)
        assertEquals("Time's up for YouTube", copy.headline)
        assertEquals("Daily 30-minute limit reached for youtube.", copy.message)
    }

    @Test
    fun `builds daily device limit copy`() {
        val copy = buildBlockScreenCopy(
            targetName = "Minecraft",
            reasonCode = "daily_device_limit",
            reasonMessage = null,
            isWeb = false
        )
        assertEquals("Daily Limit Reached", copy.badgeLabel)
        assertEquals(StatusTone.Warning, copy.tone)
        assertEquals("Daily screen-time limit reached", copy.headline)
        assertTrue(copy.message.contains("daily screen-time limit"))
    }

    @Test
    fun `builds website blocked copy`() {
        val copy = buildBlockScreenCopy(
            targetName = "example.com",
            reasonCode = "web_blocked",
            reasonMessage = null,
            isWeb = true
        )
        assertEquals("Website Blocked", copy.badgeLabel)
        assertEquals(StatusTone.Danger, copy.tone)
        assertEquals("example.com is blocked", copy.headline)
    }

    @Test
    fun `formats VPN blocked site notification copy`() {
        assertEquals(
            "youtube.com is blocked by your family policy.",
            SproutVpnService.formatBlockedSiteMessage("youtube.com", "blocked_domain:youtube.com")
        )
        assertEquals(
            "youtube.com is blocked (Video streaming).",
            SproutVpnService.formatBlockedSiteMessage("youtube.com", "category:video_streaming")
        )
        assertEquals(
            "youtube.com is paused during \"Homework\".",
            SproutVpnService.formatBlockedSiteMessage("youtube.com", "schedule:Homework")
        )
        assertEquals(
            "Internet is currently paused by your family policy.",
            SproutVpnService.formatBlockedSiteMessage("youtube.com", "internet_paused")
        )
    }
}
