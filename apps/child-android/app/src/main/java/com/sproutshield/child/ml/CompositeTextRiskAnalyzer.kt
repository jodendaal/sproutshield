package com.sproutshield.child.ml

import android.content.Context
import com.sproutshield.child.data.model.CategoryRiskSetting
import com.sproutshield.child.data.model.MlSettings

/**
 * Ensemble analyzer that cleans captured screen text once, runs all enabled local
 * analyzers (Lighthouse Keeper, optional MiniLMv2 toxicity specialist, and deterministic
 * safety patterns), and returns the highest-severity / highest-priority risk result.
 */
class CompositeTextRiskAnalyzer(
    private val analyzers: List<ITextRiskAnalyzer>
) : ITextRiskAnalyzer {

    private data class ChunkCacheKey(
        val chunk: String,
        val minRiskBits: Int,
        val alertThresholdBits: Int,
        val categorySettings: Map<String, CategoryRiskSetting>
    )

    private val cacheLock = Any()
    private val chunkCache = object : LinkedHashMap<ChunkCacheKey, List<RiskResult>>(64, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<ChunkCacheKey, List<RiskResult>>?): Boolean {
            return size > MAX_CACHED_CHUNKS
        }
    }

    override val name: String = "composite(${analyzers.joinToString("+") { it.name }})"

    override var minRisk: Float = LighthouseConfig.DEFAULT_MIN_RISK
        set(value) {
            val clamped = value.coerceIn(0f, 1f)
            field = clamped
            analyzers.forEach { it.minRisk = clamped }
        }

    /**
     * Optional local alert threshold (e.g. 0.80) used when [minRisk] is lowered
     * for LLM pre-screening so sub-threshold hints cannot shadow actionable threats.
     */
    var alertThreshold: Float? = null
        set(value) {
            field = value?.coerceIn(0f, 1f)
            analyzers.filterIsInstance<TextRiskAnalyzer>().forEach { it.defaultThreshold = field }
        }

    var categorySettings: Map<String, CategoryRiskSetting> = emptyMap()
        set(value) {
            field = value
            analyzers.filterIsInstance<TextRiskAnalyzer>().forEach { it.categorySettings = value }
        }

    override fun close() {
        analyzers.forEach { it.close() }
        synchronized(cacheLock) {
            chunkCache.clear()
        }
    }

    override fun analyze(text: String): RiskResult? {
        if (analyzers.isEmpty() || text.isBlank()) return null

        val cleaned = ScreenTextSanitizer.clean(text)
        if (cleaned.isBlank()) return null

        val chunks = buildCandidateChunks(cleaned)
        val minRiskBits = minRisk.toBits()
        val alertThresholdBits = alertThreshold?.toBits() ?: Int.MIN_VALUE
        val currentCategorySettings = categorySettings

        var best: RiskResult? = null
        var totalMs = 0L

        for (chunk in chunks) {
            val cacheKey = ChunkCacheKey(chunk, minRiskBits, alertThresholdBits, currentCategorySettings)
            val cachedResults = synchronized(cacheLock) { chunkCache[cacheKey] }
            if (cachedResults != null) {
                for (result in cachedResults) {
                    val key = MlSettings.normalizeCategoryKey(result.category)
                    if (currentCategorySettings[key]?.enabled == false) continue
                    if (best == null || isHigherPriority(result, best)) {
                        best = result
                    }
                }
                continue
            }

            val evaluated = mutableListOf<RiskResult>()
            for (analyzer in analyzers) {
                val result = analyzer.analyze(chunk) ?: continue
                evaluated.add(result)
                totalMs += result.ms
                val key = MlSettings.normalizeCategoryKey(result.category)
                if (currentCategorySettings[key]?.enabled == false) continue
                if (best == null || isHigherPriority(result, best)) {
                    best = result
                }
            }
            synchronized(cacheLock) {
                chunkCache[cacheKey] = evaluated
            }
        }

        return best?.copy(ms = totalMs)
    }

    internal fun buildCandidateChunks(cleaned: String): List<String> {
        val chunks = mutableListOf(cleaned)
        val seen = linkedSetOf(cleaned)
        val lines = cleaned.split('\n').map { it.trim() }.filter { it.isNotEmpty() }
        if (lines.size <= 1) return chunks

        // Preserve recent conversation turns if the full buffer exceeds the 256-token window.
        if (cleaned.length > TAIL_CONTEXT_CHARS) {
            val tailChunk = buildTailChunk(lines, TAIL_CONTEXT_CHARS)
            if (tailChunk.isNotEmpty() && seen.add(tailChunk)) {
                chunks.add(tailChunk)
            }
        }

        var added = 0
        for (i in lines.lastIndex downTo 0) {
            if (added >= MAX_INDIVIDUAL_LINES) break
            val line = lines[i]
            if (line.length < MIN_LINE_CHARS) continue
            if (countWords(line) < MIN_LINE_WORDS) continue
            if (seen.add(line)) chunks.add(line)
            added++
        }

        // Score consecutive 2-line turn pairs from newest to oldest so short threats
        // (e.g. "send nudes", "kys", "wttp s2r") are covered without scoring bare UI labels.
        var addedPairs = 0
        for (i in lines.lastIndex downTo 1) {
            if (addedPairs >= MAX_SLIDING_PAIRS) break
            val pair = "${lines[i - 1]}\n${lines[i]}"
            if (pair.length < MIN_LINE_CHARS || countWords(pair) < MIN_LINE_WORDS) continue
            if (seen.add(pair)) {
                chunks.add(pair)
                addedPairs++
            }
        }

        return chunks
    }

    private fun buildTailChunk(lines: List<String>, maxChars: Int): String {
        val selected = mutableListOf<String>()
        var total = 0
        for (i in lines.lastIndex downTo 0) {
            val line = lines[i]
            val addedLen = if (selected.isEmpty()) line.length else line.length + 1
            if (selected.isNotEmpty() && total + addedLen > maxChars) break
            selected.add(line)
            total += addedLen
            if (total >= maxChars) break
        }
        selected.reverse()
        val combined = selected.joinToString("\n")
        return if (combined.length > maxChars) combined.takeLast(maxChars) else combined
    }

    private fun countWords(text: String): Int =
        text.split(Regex("\\s+")).count { it.isNotBlank() }

    private fun actionableThresholdFor(category: String): Float {
        val key = MlSettings.normalizeCategoryKey(category)
        categorySettings[key]?.threshold?.let { return it.coerceIn(0f, 1f) }
        return maxOf(minRisk, alertThreshold ?: minRisk)
    }

    private fun isHigherPriority(candidate: RiskResult, current: RiskResult): Boolean {
        val candActionable = candidate.risk >= actionableThresholdFor(candidate.category)
        val currActionable = current.risk >= actionableThresholdFor(current.category)
        if (candActionable != currActionable) return candActionable

        val candLevel = severityRank(candidate.severity)
        val currLevel = severityRank(current.severity)
        if (candLevel != currLevel) return candLevel > currLevel

        if (kotlin.math.abs(candidate.risk - current.risk) > RISK_DOMINANCE_MARGIN) {
            return candidate.risk > current.risk
        }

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
        private const val RISK_DOMINANCE_MARGIN = 0.12f
        private const val MAX_INDIVIDUAL_LINES = 6
        private const val MAX_SLIDING_PAIRS = 4
        private const val MAX_CACHED_CHUNKS = 256
        private const val TAIL_CONTEXT_CHARS = 900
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
