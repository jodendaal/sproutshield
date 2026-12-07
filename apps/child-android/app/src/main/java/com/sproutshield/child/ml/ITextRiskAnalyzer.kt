package com.sproutshield.child.ml

/**
 * Common contract for on-device text risk analyzers (ML models, pattern detectors, or ensembles).
 */
interface ITextRiskAnalyzer {
    val name: String
    var minRisk: Float
    fun analyze(text: String): RiskResult?
    fun close() {}
}
