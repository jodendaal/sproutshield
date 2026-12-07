package com.sproutshield.child.ml

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import android.util.Log
import java.nio.LongBuffer
import kotlin.math.exp
import kotlin.math.max

/**
 * Secondary on-device English toxicity/harassment classifier backed by
 * `minuva/MiniLMv2-toxic-jigsaw-onnx` (Apache 2.0, ~21.8 MB quantized ONNX).
 *
 * Complements Lighthouse Keeper by catching overt and obfuscated English bullying,
 * insults, threats, and identity hate.
 */
class ToxicityRiskAnalyzer private constructor(
    private val session: OrtSession,
    private val tokenizer: BertWordPieceTokenizer,
    override var minRisk: Float = 0.85f
) : ITextRiskAnalyzer {

    override val name: String = "minilm-toxic-jigsaw"
    private val hasTokenTypeIds: Boolean = session.inputNames.contains("token_type_ids")

    override fun close() {
        runCatching { session.close() }
    }

    override fun analyze(text: String): RiskResult? {
        if (text.isBlank()) return null

        val t0 = System.nanoTime()
        val probs = run(text) ?: return null
        val ms = (System.nanoTime() - t0) / 1_000_000

        val toxic = probs.getOrElse(0) { 0f }
        val severeToxic = probs.getOrElse(1) { 0f }
        val obscene = probs.getOrElse(2) { 0f }
        val threat = probs.getOrElse(3) { 0f }
        val insult = probs.getOrElse(4) { 0f }
        val identityHate = probs.getOrElse(5) { 0f }

        val highThreshold = max(minRisk, 0.85f)
        val reviewThreshold = minRisk.coerceIn(0.78f, 0.90f)

        if (identityHate >= reviewThreshold) {
            val sev = if (identityHate >= highThreshold) "high" else "review"
            return RiskResult("hate-speech", sev, identityHate, identityHate, ms)
        }

        if (threat >= reviewThreshold) {
            val sev = if (threat >= highThreshold) "high" else "review"
            return RiskResult("violence", sev, threat, threat, ms)
        }

        val bullyingConf = max(max(insult, severeToxic), max(obscene, toxic))
        val hasSpecificHarassment = insult >= 0.35f || severeToxic >= 0.30f || obscene >= 0.65f

        if (bullyingConf >= highThreshold && (hasSpecificHarassment || toxic >= 0.90f)) {
            return RiskResult("bullying", "high", bullyingConf, bullyingConf, ms)
        }

        if (bullyingConf >= reviewThreshold && hasSpecificHarassment) {
            return RiskResult("bullying", "review", bullyingConf, bullyingConf, ms)
        }

        return null
    }

    private fun run(text: String): FloatArray? {
        val ids = tokenizer.encode(text, MAX_TOKENS)
        if (ids.size < 2) return null

        val env = OrtEnvironment.getEnvironment()
        val shape = longArrayOf(1, ids.size.toLong())
        val mask = LongArray(ids.size) { 1L }
        val typeIds = LongArray(ids.size) { 0L }

        return OnnxTensor.createTensor(env, LongBuffer.wrap(ids), shape).use { inputTensor ->
            OnnxTensor.createTensor(env, LongBuffer.wrap(mask), shape).use { maskTensor ->
                val inputs = mutableMapOf(
                    "input_ids" to inputTensor,
                    "attention_mask" to maskTensor
                )
                val typeTensor = if (hasTokenTypeIds) {
                    OnnxTensor.createTensor(env, LongBuffer.wrap(typeIds), shape).also {
                        inputs["token_type_ids"] = it
                    }
                } else {
                    null
                }
                try {
                    session.run(inputs).use { outputs ->
                        @Suppress("UNCHECKED_CAST")
                        val logits = (outputs[0].value as Array<FloatArray>)[0]
                        FloatArray(logits.size) { i ->
                            (1.0 / (1.0 + exp(-logits[i].toDouble()))).toFloat()
                        }
                    }
                } finally {
                    typeTensor?.close()
                }
            }
        }
    }

    companion object {
        private const val TAG = "ToxicityRiskAnalyzer"
        private const val MODEL_ASSET = "toxic.onnx"
        private const val VOCAB_ASSET = "toxic-vocab.txt"
        private const val MAX_TOKENS = 256

        fun create(context: Context): ToxicityRiskAnalyzer? {
            return try {
                val tokenizer = context.assets.open(VOCAB_ASSET).use { BertWordPieceTokenizer.fromStream(it) }
                val opts = OrtSession.SessionOptions().apply {
                    setIntraOpNumThreads(1)
                    setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
                }
                val env = OrtEnvironment.getEnvironment()
                val modelFile = ModelAssetExtractor.materializeAsset(context, MODEL_ASSET)
                val session = if (modelFile != null) {
                    env.createSession(modelFile.absolutePath, opts)
                } else {
                    val onnx = context.assets.open(MODEL_ASSET).use { it.readBytes() }
                    env.createSession(onnx, opts)
                }
                ToxicityRiskAnalyzer(session, tokenizer)
            } catch (e: Throwable) {
                Log.d(TAG, "Optional toxicity model not loaded: ${e.message}")
                null
            }
        }
    }
}
