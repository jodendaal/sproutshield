package com.sproutshield.child.data.local

import com.google.gson.Gson
import com.sproutshield.child.ml.LighthouseConfig
import java.util.UUID
import java.security.MessageDigest

// PascalCase fields are the Windows feedback.jsonl interchange contract.
internal data class AlertFeedback(
    val Id: String = UUID.randomUUID().toString(),
    val Timestamp: String = java.time.Instant.now().toString(),
    val Category: String,
    val Severity: String,
    val TextPreview: String,
    val AlertId: String? = null,
    val FeedbackTag: String? = null,
    val ExpectedCategory: String? = null,
    val textDigest: String? = null
) {
    fun rate(tag: String, expected: String?): AlertFeedback? {
        val category = when (tag) {
            "false_positive", "ui_noise" -> "none"
            "true_positive" -> expected ?: Category
            "missed_threat", "wrong_category" -> expected
            else -> return null
        }
        if (tag == "wrong_category" && category == Category) return null
        if (tag != "false_positive" && tag != "ui_noise" && category !in LighthouseConfig.CATEGORIES) {
            // Policy/tamper alerts have no classifier input and are not training examples.
            if (TextPreview.isNotEmpty() || tag != "true_positive" || category != Category) return null
        }
        return copy(FeedbackTag = tag, ExpectedCategory = category)
    }

    companion object {
        val tags = listOf("true_positive", "false_positive", "ui_noise", "wrong_category", "missed_threat")
        val gson = Gson()
        private val whitespace = Regex("\\s+")
        fun digest(text: String): String? {
            if (text.isBlank()) return null
            val normalized = text.trim().replace(whitespace, " ").uppercase()
            return java.util.Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-256")
                .digest(normalized.toByteArray(Charsets.UTF_8)))
        }

        fun alreadyCaptured(entries: List<AlertFeedback>, key: String?): Boolean = key != null &&
            entries.any { (it.textDigest ?: if (it.TextPreview.length < 512) digest(it.TextPreview) else null) == key }

        /** Separate quotas so a burst of unrated alerts cannot evict saved ratings. */
        fun upsert(entries: List<AlertFeedback>, entry: AlertFeedback, limit: Int = 100): List<AlertFeedback> {
            val (pending, rated) = (entries.filterNot { it.Id == entry.Id } + entry)
                .partition { it.FeedbackTag == null }
            return pending.takeLast(limit) + rated.takeLast(limit)
        }

        fun jsonLines(entries: List<AlertFeedback>): String =
            entries.filter { it.FeedbackTag != null }.joinToString("") { gson.toJson(it.copy(textDigest = null)) + "\n" }
    }
}
