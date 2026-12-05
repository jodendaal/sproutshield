package com.sproutshield.child.ml

import android.content.Context

/**
 * Ensemble analyzer that cleans captured screen text once, runs all enabled local
 * analyzers (Lighthouse Keeper, optional MiniLMv2 toxicity specialist, and deterministic
 * safety patterns), and returns the highest-severity / highest-priority risk result.
 */
class CompositeTextRiskAnalyzer(
    private val analyzers: List<ITextRiskAnalyzer>
) : ITextRiskAnalyzer {

    override val name: String = "composite(${analyzers.joinToString("+") { it.name }})"

    override var minRisk: Float = LighthouseConfig.DEFAULT_MIN_RISK
        set(value) {
            val clamped = value.coerceIn(0f, 1f)
            field = clamped
            analyzers.forEach { it.minRisk = clamped }
        }

    override fun analyze(text: String): RiskResult? {
        if (analyzers.isEmpty() || text.isBlank()) return null

        val cleaned = ScreenTextSanitizer.clean(text)
        if (cleaned.isBlank()) return null

        val chunks = buildCandidateChunks(cleaned)

        var best: RiskResult? = null
        var totalMs = 0L

        for (chunk in chunks) {
            for (analyzer in analyzers) {
                val result = analyzer.analyze(chunk) ?: continue
                totalMs += result.ms
                if (best == null || isHigherPriority(result, best)) {
                    best = result
                }
            }
        }

        return best?.copy(ms = totalMs)
    }

    private fun buildCandidateChunks(cleaned: String): List<String> {
        val chunks = mutableListOf(cleaned)
        val lines = cleaned.split('\n').filter { it.isNotBlank() }
        if (lines.size <= 1) return chunks

        var added = 0
        for (i in lines.lastIndex downTo 0) {
            if (added >= MAX_INDIVIDUAL_LINES) break
            val line = lines[i].trim()
            if (line.length < MIN_LINE_CHARS) continue
            if (line.split(' ').count { it.isNotBlank() } < MIN_LINE_WORDS) continue
            chunks.add(line)
            added++
        }
        return chunks
    }

    private fun isHigherPriority(candidate: RiskResult, current: RiskResult): Boolean {
        val candLevel = severityRank(candidate.severity)
        val currLevel = severityRank(current.severity)
        if (candLevel != currLevel) return candLevel > currLevel

        val candPriority = categoryPriority(candidate.category)
        val currPriority = categoryPriority(current.category)
        if (candPriority != currPriority) return candPriority < currPriority

        return candidate.confidence > current.confidence
    }

    private fun severityRank(severity: String): Int = when (severity.lowercase()) {
        "high" -> 3
        "review" -> 2
        "low" -> 1
        else -> 0
    }

    private fun categoryPriority(category: String): Int {
        val idx = LighthouseConfig.TIE_BREAK_ORDER.indexOfFirst { it.equals(category, ignoreCase = true) }
        return if (idx >= 0) idx else LighthouseConfig.TIE_BREAK_ORDER.size
    }

    companion object {
        private const val MAX_INDIVIDUAL_LINES = 10
        private const val MIN_LINE_CHARS = 20
        private const val MIN_LINE_WORDS = 4

        fun create(context: Context): CompositeTextRiskAnalyzer {
            val list = mutableListOf<ITextRiskAnalyzer>()
            TextRiskAnalyzer.create(context)?.let { list.add(it) }
            ToxicityRiskAnalyzer.create(context)?.let { list.add(it) }
            list.add(SafetyPatternAnalyzer())
            return CompositeTextRiskAnalyzer(list)
        }
    }
}
