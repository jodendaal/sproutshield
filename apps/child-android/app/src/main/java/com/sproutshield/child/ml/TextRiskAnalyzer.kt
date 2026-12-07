package com.sproutshield.child.ml

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import android.util.Log
import com.sproutshield.child.data.model.CategoryRiskSetting
import com.sproutshield.child.data.model.MlSettings
import org.json.JSONObject
import java.nio.LongBuffer

/**
 * On-device text risk analyser powered by Lighthouse Keeper.
 *
 * Loads `keeper.onnx` and `keeper.spm` from assets (downloaded by
 * `scripts/fetch-keeper.sh`) and runs inference entirely on the device.
 *
 * Based on Lighthouse Keeper by Prosperity Technologies, licensed under Apache 2.0.
 */
class TextRiskAnalyzer private constructor(
    private val session: OrtSession,
    private val tokenizer: KeeperTokenizer,
    override var minRisk: Float,
    override val name: String = LighthouseConfig.NAME
) : ITextRiskAnalyzer {

    @Volatile
    var categorySettings: Map<String, CategoryRiskSetting> = emptyMap()

    @Volatile
    var defaultThreshold: Float? = null

    override fun close() {
        runCatching { session.close() }
    }

    override fun analyze(text: String): RiskResult? {
        if (text.isBlank()) return null
        val t0 = System.nanoTime()
        val probs = run(text)
        val ms = (System.nanoTime() - t0) / 1_000_000

        return evaluateProbs(probs, minRisk, ms, categorySettings, defaultThreshold)
    }

    private fun run(text: String): Array<FloatArray>? {
        val ids = tokenizer.encode(text)
        if (ids.size < 2) return null
        val env = OrtEnvironment.getEnvironment()
        return OnnxTensor.createTensor(env, LongBuffer.wrap(ids), longArrayOf(1, ids.size.toLong())).use { input ->
            session.run(mapOf(session.inputNames.first() to input)).use { outputs ->
                @Suppress("UNCHECKED_CAST")
                (outputs[0].value as Array<Array<FloatArray>>)[0]
            }
        }
    }

    companion object {
        private const val TAG = "TextRiskAnalyzer"

        internal fun evaluateProbs(probs: Array<FloatArray>?, minRisk: Float, elapsedMs: Long = 0L): RiskResult? =
            evaluateProbs(probs, minRisk, elapsedMs, emptyMap(), null)

        internal fun evaluateProbs(
            probs: Array<FloatArray>?,
            minRisk: Float,
            elapsedMs: Long,
            categorySettings: Map<String, CategoryRiskSetting>,
            defaultThreshold: Float?
        ): RiskResult? {
            if (probs == null) return null

            var bestCategory = -1
            var bestLevel = 0
            var bestConfidence = 0f
            var bestScore = 0f

            for (c in probs.indices) {
                val catName = LighthouseConfig.CATEGORIES[c]
                val key = MlSettings.normalizeCategoryKey(catName)
                val catSetting = categorySettings[key]
                if (catSetting != null && !catSetting.enabled) continue

                val p = probs[c]
                var level = 0
                for (k in 1..3) {
                    if (p[k] > p[level]) level = k
                }
                if (level == 0) continue

                val catThreshold = (catSetting?.threshold ?: defaultThreshold ?: minRisk).coerceIn(0f, 1f)
                val gate = minOf(minRisk, catThreshold)
                if (1f - p[0] < gate) continue

                val bonus = 0.06f * (1f - LighthouseConfig.TIE_BREAK_ORDER.indexOf(catName).toFloat() / LighthouseConfig.CATEGORIES.size)
                val score = p[level] + bonus
                if (level > bestLevel || (level == bestLevel && score > bestScore)) {
                    bestCategory = c
                    bestLevel = level
                    bestConfidence = p[level]
                    bestScore = score
                }
            }

            if (bestCategory < 0 || bestLevel == 0) return null

            return RiskResult(
                category = LighthouseConfig.CATEGORIES[bestCategory],
                severity = LighthouseConfig.LEVELS[bestLevel],
                confidence = bestConfidence,
                risk = 1f - probs[bestCategory][0],
                ms = elapsedMs
            )
        }

        /**
         * Initialise the analyser from bundled assets.
         *
         * Returns null if the model files are missing or incompatible. This lets
         * the app start normally even when the model has not been downloaded yet.
         */
        fun create(
            context: Context,
            onnxAssetName: String = "keeper.onnx",
            metaAssetName: String = "keeper.json",
            analyzerName: String = LighthouseConfig.NAME
        ): TextRiskAnalyzer? {
            return try {
                val spm = context.assets.open("keeper.spm").use { it.readBytes() }
                val meta = loadMeta(context, metaAssetName)
                val minRisk = meta.optDouble("minRisk", LighthouseConfig.DEFAULT_MIN_RISK.toDouble()).toFloat()

                val opts = OrtSession.SessionOptions().apply {
                    setIntraOpNumThreads(1)
                    setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
                }
                val env = OrtEnvironment.getEnvironment()
                val modelFile = ModelAssetExtractor.materializeAsset(context, onnxAssetName)
                val session = if (modelFile != null) {
                    env.createSession(modelFile.absolutePath, opts)
                } else {
                    val onnx = context.assets.open(onnxAssetName).use { it.readBytes() }
                    env.createSession(onnx, opts)
                }
                val tokenizer = KeeperTokenizer(spm)
                // Smoke test: verify the tokenizer can encode without crashing.
                if (tokenizer.encode("hello").isEmpty()) {
                    runCatching { session.close() }
                    return null
                }
                TextRiskAnalyzer(session, tokenizer, minRisk, analyzerName)
            } catch (e: Throwable) {
                Log.w(TAG, "Failed to load $onnxAssetName: ${e.message}")
                null
            }
        }

        private fun loadMeta(context: Context, metaAssetName: String): JSONObject {
            return try {
                JSONObject(context.assets.open(metaAssetName).bufferedReader().use { it.readText() })
            } catch (_: Throwable) {
                JSONObject()
            }
        }
    }
}
