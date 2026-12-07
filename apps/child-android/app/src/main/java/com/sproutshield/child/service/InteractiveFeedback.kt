package com.sproutshield.child.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import com.sproutshield.child.MainActivity
import com.sproutshield.child.data.local.AlertFeedback
import com.sproutshield.child.data.local.SecureStorage
import kotlinx.coroutines.flow.MutableStateFlow

internal object InteractiveFeedback {
    private const val CHANNEL = "interactive_feedback"
    const val ACTION = "com.sproutshield.child.RATE_ALERT"
    val revision = MutableStateFlow(0L)

    @Synchronized
    fun capture(context: Context, category: String, severity: String, text: String? = null, alertId: String? = null) {
        // Feedback must never interfere with alert delivery (including permission/storage failures).
        try {
            val storage = SecureStorage.getInstance(context)
            if (!storage.feedbackEnabled) return
            val previous = storage.feedbackEntries
            val key = AlertFeedback.digest(text.orEmpty())
            if (AlertFeedback.alreadyCaptured(previous, key)) return
            val entry = AlertFeedback(Category = category, Severity = severity, TextPreview = text.orEmpty().take(512),
                AlertId = alertId, textDigest = key)
            val updated = AlertFeedback.upsert(previous, entry, limit = 100, ratedLimit = 500)
            storage.feedbackEntries = updated
            revision.value++
            val nm = context.getSystemService(NotificationManager::class.java)
            val retained = updated.mapTo(mutableSetOf()) { it.Id }
            previous.filterNot { it.Id in retained }.forEach { nm.cancel(it.Id, 0) }
            if (!nm.areNotificationsEnabled()) return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) return
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Debug alert feedback", NotificationManager.IMPORTANCE_LOW).apply {
                lockscreenVisibility = Notification.VISIBILITY_SECRET
            })
            val intent = Intent(context, MainActivity::class.java).setAction(ACTION)
                .setData(Uri.fromParts("sprout-feedback", entry.Id, null))
            val tap = PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)
            nm.notify(entry.Id, 0, NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Rate an alert")
                .setContentText("Open SproutShield to give feedback.")
                .setVisibility(NotificationCompat.VISIBILITY_SECRET)
                .setLocalOnly(true)
                .setAutoCancel(true)
                .setContentIntent(tap)
                .build())
        } catch (_: Exception) {
            // The parent-settings inbox also works when notifications are unavailable.
        }
    }

    @Synchronized
    fun setEnabled(context: Context, enabled: Boolean) {
        val storage = SecureStorage.getInstance(context)
        storage.feedbackEnabled = enabled
        if (!enabled) {
            storage.feedbackEntries = storage.feedbackEntries.filter { it.FeedbackTag != null }
            dismissPrompts(context)
        }
        revision.value++
    }

    @Synchronized
    fun setLlmAutoLogEnabled(context: Context, enabled: Boolean) {
        val storage = SecureStorage.getInstance(context)
        storage.llmAutoFeedbackEnabled = enabled
        revision.value++
    }

    @Synchronized
    fun captureLlmVerdict(
        context: Context,
        localCategory: String,
        localSeverity: String,
        text: String?,
        alertCreated: Boolean,
        llmCategory: String?,
        llmSeverity: String?,
        alertId: String? = null
    ) {
        try {
            val storage = SecureStorage.getInstance(context)
            if (!storage.llmAutoFeedbackEnabled) return
            val rawText = text.orEmpty()
            if (rawText.isBlank()) return
            val previous = storage.feedbackEntries
            val key = AlertFeedback.digest(rawText)
            if (AlertFeedback.alreadyCaptured(previous, key)) return
            val entry = AlertFeedback.fromLlmVerdict(
                localCategory = localCategory,
                localSeverity = localSeverity,
                text = rawText,
                alertCreated = alertCreated,
                llmCategory = llmCategory,
                llmSeverity = llmSeverity,
                alertId = alertId
            ) ?: return
            storage.feedbackEntries = AlertFeedback.upsert(previous, entry, limit = 100, ratedLimit = 500)
            revision.value++
        } catch (_: Exception) {
            // Never interfere with alert delivery.
        }
    }

    @Synchronized
    fun rate(context: Context, id: String, tag: String, expected: String?): Boolean {
        val storage = SecureStorage.getInstance(context)
        if (!storage.feedbackEnabled && !storage.llmAutoFeedbackEnabled) return false
        val entries = storage.feedbackEntries
        val entry = entries.find { it.Id == id }?.rate(tag, expected) ?: return false
        storage.feedbackEntries = AlertFeedback.upsert(entries, entry, limit = 100, ratedLimit = 500)
        revision.value++
        context.getSystemService(NotificationManager::class.java).cancel(id, 0)
        return true
    }

    @Synchronized
    fun clear(context: Context) {
        val storage = SecureStorage.getInstance(context)
        storage.feedbackEntries = emptyList()
        dismissPrompts(context)
        revision.value++
    }

    private fun dismissPrompts(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.activeNotifications.filter { it.notification.channelId == CHANNEL }.forEach { nm.cancel(it.tag, it.id) }
    }
}
