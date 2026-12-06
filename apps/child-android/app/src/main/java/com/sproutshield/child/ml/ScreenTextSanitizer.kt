package com.sproutshield.child.ml

/**
 * Filters out browser/OS UI chrome, URLs, timestamps, and benign boilerplate lines
 * before on-device risk classification to reduce false positives.
 */
object ScreenTextSanitizer {
    private const val MIN_MEANINGFUL_CHARS = 8

    private val urlRegex = Regex("https?://\\S+|www\\.\\S+", RegexOption.IGNORE_CASE)
    private val timestampRegex = Regex("\\b\\d{1,2}:\\d{2}(?::\\d{2})?(?:\\s?[ap]m)?\\b", RegexOption.IGNORE_CASE)
    private val multiSpaceRegex = Regex("\\s+")
    private val wordRegex = Regex("[a-zA-Z0-9]{2,}")

    private val benignUiPhrases = listOf(
        "verify your email",
        "accept all cookies",
        "manage preferences",
        "cookie settings",
        "cookie policy",
        "privacy policy",
        "terms of service",
        "sign in to your",
        "forgot your password",
        "reset your password",
        "subscribe to our newsletter",
        "free shipping on orders",
        "file edit selection view",
        "file edit view help",
        "object reference not set to an instance",
        "search settings downloads history bookmarks",
        "upgrade your friends! gift them awesome chat perks with nitro",
    )

    private val exactUiLines = setOf(
        "add reaction",
        "edit",
        "forward",
        "more",
        "reply",
        "send gif",
        "send a message",
        "pinned messages",
    )

    fun clean(rawText: String): String {
        if (rawText.isBlank()) return ""

        val keptLines = mutableListOf<String>()
        for (rawLine in rawText.split('\r', '\n')) {
            if (rawLine.isBlank()) continue
            var line = rawLine.replace('\uFEFF', ' ')
            line = urlRegex.replace(line, " ")
            line = timestampRegex.replace(line, " ")
            line = multiSpaceRegex.replace(line, " ").trim()

            if (line.length < 3) continue
            if (line.lowercase() in exactUiLines || isBenignUiLine(line)) continue

            keptLines.add(line)
        }

        if (keptLines.isEmpty()) return ""

        val combined = keptLines.joinToString("\n")
        if (combined.length < MIN_MEANINGFUL_CHARS) return ""
        if (wordRegex.findAll(combined).count() < 2) return ""

        return combined
    }

    private fun isBenignUiLine(line: String): Boolean {
        val lower = line.lowercase()
        return benignUiPhrases.any { lower.contains(it) }
    }
}
