package com.sproutshield.child.ml

enum class TriageGateDecision {
    PROCEED,
    SKIP_CACHED_SUPPRESSED,
    SKIP_CACHED_ALERTED,
    COOLDOWN_FALLBACK,
}

/**
 * Controls LLM triage deduplication and rate limiting per package source and content
 * fingerprint so low-risk benign pre-screens cannot starve high-risk alerts across views.
 */
class LlmTriageGate {

    private data class CachedTriage(val triagedAtMs: Long, val alertCreated: Boolean)

    private val triagedFingerprints = mutableMapOf<String, CachedTriage>()
    private val lastLowRiskTriageAt = mutableMapOf<String, Long>()

    @Synchronized
    fun evaluate(
        source: String,
        fingerprint: String,
        risk: Float,
        actionableThreshold: Float,
        cooldownMs: Long,
        nowMs: Long
    ): TriageGateDecision {
        val fpKey = "${source.lowercase()}|$fingerprint"
        val fpTtlMs = (cooldownMs * 4L).coerceIn(120_000L, 600_000L)

        val cached = triagedFingerprints[fpKey]
        if (cached != null) {
            if (nowMs - cached.triagedAtMs < fpTtlMs) {
                return if (cached.alertCreated) {
                    TriageGateDecision.SKIP_CACHED_ALERTED
                } else {
                    TriageGateDecision.SKIP_CACHED_SUPPRESSED
                }
            } else {
                triagedFingerprints.remove(fpKey)
            }
        }

        val lastAt = lastLowRiskTriageAt[source]
        if (risk < actionableThreshold && lastAt != null && nowMs - lastAt < cooldownMs) {
            return TriageGateDecision.COOLDOWN_FALLBACK
        }

        return TriageGateDecision.PROCEED
    }

    @Synchronized
    fun record(source: String, fingerprint: String, alertCreated: Boolean, nowMs: Long) {
        val fpKey = "${source.lowercase()}|$fingerprint"
        triagedFingerprints[fpKey] = CachedTriage(nowMs, alertCreated)
        lastLowRiskTriageAt[source] = nowMs

        if (triagedFingerprints.size > MAX_CACHED_FINGERPRINTS) {
            val oldestKey = triagedFingerprints.minByOrNull { it.value.triagedAtMs }?.key
            if (oldestKey != null) triagedFingerprints.remove(oldestKey)
        }
    }

    companion object {
        private const val MAX_CACHED_FINGERPRINTS = 256
    }
}
