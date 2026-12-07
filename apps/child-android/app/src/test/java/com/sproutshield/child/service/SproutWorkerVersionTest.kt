package com.sproutshield.child.service

import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.repository.ApiException
import com.sproutshield.child.data.repository.ChildRepository
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class SproutWorkerVersionTest {

    @Test
    fun `version stamp includes both version name and version code`() {
        assertEquals("0.1.82#182", ChildRepository.currentVersionStamp("0.1.82", 182))
        assertTrue(BuildConfig.VERSION_NAME.isNotBlank())
        assertTrue(BuildConfig.VERSION_CODE > 0)
    }

    @Test
    fun `shouldEnqueueVersionCheckIn triggers only when paired and version changed`() {
        val current = "0.1.82#182"

        assertFalse(SproutWorker.shouldEnqueueVersionCheckIn(isPaired = false, lastCheckedInVersion = null, currentVersionStamp = current))
        assertFalse(SproutWorker.shouldEnqueueVersionCheckIn(isPaired = false, lastCheckedInVersion = "0.1.78#178", currentVersionStamp = current))
        assertTrue(SproutWorker.shouldEnqueueVersionCheckIn(isPaired = true, lastCheckedInVersion = null, currentVersionStamp = current))
        assertTrue(SproutWorker.shouldEnqueueVersionCheckIn(isPaired = true, lastCheckedInVersion = "0.1.78#178", currentVersionStamp = current))
        assertFalse(SproutWorker.shouldEnqueueVersionCheckIn(isPaired = true, lastCheckedInVersion = current, currentVersionStamp = current))
    }

    @Test
    fun `shouldRetryVersionCheckIn retries transient errors up to attempt limit`() {
        assertTrue(SproutWorker.shouldRetryVersionCheckIn(IOException("timeout"), attemptCount = 0))
        assertTrue(SproutWorker.shouldRetryVersionCheckIn(ApiException(502, "bad gateway"), attemptCount = 2))
        assertTrue(SproutWorker.shouldRetryVersionCheckIn(ApiException(429, "rate limited"), attemptCount = 1))
        assertFalse(SproutWorker.shouldRetryVersionCheckIn(ApiException(401, "unauthorized"), attemptCount = 0))
        assertFalse(SproutWorker.shouldRetryVersionCheckIn(ApiException(404, "not found"), attemptCount = 0))
        assertFalse(SproutWorker.shouldRetryVersionCheckIn(IOException("timeout"), attemptCount = 5))
    }
}
