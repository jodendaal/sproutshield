package com.sproutshield.child.service

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class TextScanDeduplicatorTest {

    @Before
    fun setUp() {
        TextScanDeduplicator.clear()
    }

    @Test
    fun fingerprintNormalizesWhitespaceAndCase() {
        val fp1 = TextScanDeduplicator.fingerprint("Hello   WORLD\nfrom chat")
        val fp2 = TextScanDeduplicator.fingerprint("  hello world from   chat ")
        val fp3 = TextScanDeduplicator.fingerprint("Different message")

        assertEquals(fp1, fp2)
        assertEquals(16, fp1.length)
        assertNotEquals(fp1, fp3)
    }

    @Test
    fun deduplicatesAcrossNotificationAndScreenWithinTtl() {
        val fp = TextScanDeduplicator.fingerprint("Send me gift card codes now")
        assertTrue(TextScanDeduplicator.shouldScanAndRecord("com.whatsapp", fp, nowMs = 1_000L))
        assertTrue(TextScanDeduplicator.wasRecentlyScanned("com.whatsapp", fp, nowMs = 5_000L))
        assertFalse(TextScanDeduplicator.shouldScanAndRecord("com.whatsapp", fp, nowMs = 5_000L))

        // Different package should still scan independently
        assertTrue(TextScanDeduplicator.shouldScanAndRecord("com.discord", fp, nowMs = 5_000L))

        // After TTL expires, same package can scan again
        val afterTtl = 1_000L + TextScanDeduplicator.DEFAULT_TTL_MS + 1L
        assertFalse(TextScanDeduplicator.wasRecentlyScanned("com.whatsapp", fp, nowMs = afterTtl))
        assertTrue(TextScanDeduplicator.shouldScanAndRecord("com.whatsapp", fp, nowMs = afterTtl))
    }
}
