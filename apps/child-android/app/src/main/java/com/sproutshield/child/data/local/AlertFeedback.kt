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
        fun upsert(
            entries: List<AlertFeedback>,
            entry: AlertFeedback,
            limit: Int = 100,
            ratedLimit: Int = limit
        ): List<AlertFeedback> {
            val (pending, rated) = (entries.filterNot { it.Id == entry.Id } + entry)
                .partition { it.FeedbackTag == null }
            return pending.takeLast(limit) + rated.takeLast(ratedLimit)
        }

        fun mapLlmCategoryToKeeper(llmCategory: String?, localCategory: String): String? {
            val localNorm = localCategory.trim().lowercase()
            val raw = llmCategory?.trim()?.lowercase()?.replace(' ', '_')
            val mapped = when (raw) {
                "grooming" -> "grooming"
                "sextortion" -> "sextortion"
                "self_harm", "self-harm" -> "self-harm"
                "violence" -> "violence"
                "sexual", "sexual_content", "sexual-content" -> "sexual-content"
                "scams" -> "scams"
                "cyberbullying", "bullying" -> "bullying"
                "drugs", "substance_use", "substance-use" -> "substance-use"
                "hate", "hate_speech", "hate-speech" -> "hate-speech"
                "eating_disorders", "eating-disorders" -> "eating-disorders"
                "gambling" -> "gambling"
                "graphic_content", "graphic-content" -> "graphic-content"
                "privacy_threats", "privacy-threats" -> "privacy-threats"
                "extremism" -> if (localNorm == "violence" || localNorm == "hate-speech") localNorm else "hate-speech"
                "other", null, "" -> localNorm.takeIf { it in LighthouseConfig.CATEGORIES }
                else -> raw.replace('_', '-').takeIf { it in LighthouseConfig.CATEGORIES }
                    ?: localNorm.takeIf { it in LighthouseConfig.CATEGORIES }
            }
            return mapped?.takeIf { it in LighthouseConfig.CATEGORIES }
        }

        fun fromLlmVerdict(
            localCategory: String,
            localSeverity: String,
            text: String,
            alertCreated: Boolean,
            llmCategory: String?,
            llmSeverity: String?,
            alertId: String? = null
        ): AlertFeedback? {
            if (text.isBlank()) return null
            val localCat = localCategory.trim().lowercase()
            val key = digest(text)
            if (!alertCreated) {
                return AlertFeedback(
                    Category = localCat,
                    Severity = localSeverity.trim().lowercase().ifEmpty { "review" },
                    TextPreview = text.take(512),
                    AlertId = alertId,
                    textDigest = key
                ).rate("false_positive", null)
            }
            val mapped = mapLlmCategoryToKeeper(llmCategory, localCat) ?: return null
            val normSev = llmSeverity?.trim()?.lowercase()?.takeIf { it == "high" || it == "review" }
                ?: localSeverity.trim().lowercase().takeIf { it == "high" || it == "review" }
                ?: "review"
            val tag = if (mapped == localCat) "true_positive" else "wrong_category"
            val expected = if (tag == "true_positive" && localCat in LighthouseConfig.CATEGORIES) null else mapped
            return AlertFeedback(
                Category = localCat,
                Severity = normSev,
                TextPreview = text.take(512),
                AlertId = alertId,
                textDigest = key
            ).rate(tag, expected)
        }

        fun jsonLines(entries: List<AlertFeedback>): String =
            entries.filter { it.FeedbackTag != null }.joinToString("") { gson.toJson(it.copy(textDigest = null)) + "\n" }
    }
}
