package com.sproutshield.child.service

import android.app.Notification
import android.app.NotificationManager
import android.content.Context
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.sproutshield.child.data.local.SecureStorage
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class InteractiveFeedbackTest {
    @Test fun optInCaptureRateAndDisable() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val storage = SecureStorage.getInstance(context)
        assumeTrue("Use a fresh emulator", !storage.isPaired && storage.feedbackEntries.isEmpty() && !storage.feedbackEnabled)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        try {
            InteractiveFeedback.capture(context, "scams", "review", "disabled sample")
            assertTrue(storage.feedbackEntries.isEmpty())
            InteractiveFeedback.setEnabled(context, true)
            InteractiveFeedback.capture(context, "scams", "review", "synthetic ".repeat(100))
            InteractiveFeedback.capture(context, "scams", "review", "second sample")
            val (first, second) = storage.feedbackEntries
            assertEquals(512, first.TextPreview.length)
            assertNotEquals(first.Id, second.Id)
            if (nm.areNotificationsEnabled()) {
                val deadline = SystemClock.elapsedRealtime() + 3_000
                fun prompts() = nm.activeNotifications.filter { it.tag == first.Id || it.tag == second.Id }
                while (prompts().size < 2 && SystemClock.elapsedRealtime() < deadline) SystemClock.sleep(50)
                val notifications = prompts().map { it.notification }
                assertEquals(2, notifications.size)
                assertNotEquals(notifications[0].contentIntent, notifications[1].contentIntent)
                notifications.forEach {
                    assertEquals(Notification.VISIBILITY_SECRET, it.visibility)
                    assertEquals("Open SproutShield to give feedback.", it.extras.getCharSequence(Notification.EXTRA_TEXT))
                }
            }
            assertTrue(InteractiveFeedback.rate(context, second.Id, "wrong_category", "bullying"))
            InteractiveFeedback.setEnabled(context, false)
            val saved = SecureStorage(context).feedbackEntries.single()
            assertEquals(second.Id, saved.Id)
            assertEquals("second sample", saved.TextPreview)
            assertEquals("bullying", saved.ExpectedCategory)
            assertFalse(InteractiveFeedback.rate(context, first.Id, "true_positive", null))
        } finally {
            InteractiveFeedback.setEnabled(context, false)
            InteractiveFeedback.clear(context)
        }
    }
}
