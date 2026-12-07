package com.sproutshield.child.service.dns

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class BlockedSiteTrackerTest {

    private class MemoryStore : BlockedSiteStore {
        var saved: List<BlockedSiteEntry> = emptyList()
        override fun load(): List<BlockedSiteEntry> = saved
        override fun save(entries: List<BlockedSiteEntry>) {
            saved = entries
        }
    }

    @Test
    fun `collapses noisy subdomains and companion CDNs into a single entry`() {
        var now = 1_000_000L
        val store = MemoryStore()
        val tracker = BlockedSiteTracker(store = store, clock = { now })

        val a = tracker.record("facebook.com", "category:social_media")
        now += 1_000L
        val b = tracker.record("web.facebook.com", "category:social_media")
        now += 1_000L
        val c = tracker.record("chat-e2ee-mini.facebook.com", "category:social_media")
        now += 1_000L
        val d = tracker.record("sonar6.xy.fbcdn.net", "category:social_media")
        now += 1_000L
        val e = tracker.record("scontent-lhr8-1.cdninstagram.com", "category:social_media")

        assertNotNull(a)
        assertNotNull(b)
        assertNotNull(c)
        assertNotNull(d)
        assertNotNull(e)

        assertEquals(2, tracker.entries.value.size)
        val ig = tracker.entries.value[0]
        val fb = tracker.entries.value[1]

        assertEquals("instagram.com", ig.displayDomain)
        assertEquals(1, ig.hitCount)

        assertEquals("facebook.com", fb.displayDomain)
        assertEquals(4, fb.hitCount)
        assertEquals(1_003_000L, fb.lastBlockedAtMs)
        assertEquals(2, store.saved.size)
    }

    @Test
    fun `groups subdomains under custom blocked_domain rule and ignores doh_bypass_guard`() {
        var now = 5_000_000L
        val tracker = BlockedSiteTracker(store = MemoryStore(), clock = { now })

        assertNull(tracker.record("use-application-dns.net", "doh_bypass_guard"))
        assertTrue(tracker.entries.value.isEmpty())

        tracker.record("edge.news.example.co.uk", "blocked_domain:news.example.co.uk")
        now += 500L
        tracker.record("api.news.example.co.uk", "blocked_domain:news.example.co.uk")

        assertEquals(1, tracker.entries.value.size)
        val entry = tracker.entries.value.single()
        assertEquals("news.example.co.uk", entry.displayDomain)
        assertEquals(2, entry.hitCount)
        assertEquals("Blocked site rule", BlockedSiteTracker.formatReasonLabel(entry.reason))
    }

    @Test
    fun `prunes entries older than 24 hours and supports clear`() {
        var now = 100_000L
        val store = MemoryStore()
        val tracker = BlockedSiteTracker(store = store, clock = { now })

        tracker.record("oldsite.com", "blocked_domain:oldsite.com")
        now += BlockedSiteTracker.MAX_AGE_MS + 1_000L
        tracker.record("newsite.com", "blocked_domain:newsite.com")

        assertEquals(1, tracker.entries.value.size)
        assertEquals("newsite.com", tracker.entries.value.single().displayDomain)

        tracker.clear()
        assertTrue(tracker.entries.value.isEmpty())
        assertTrue(store.saved.isEmpty())
    }
}
