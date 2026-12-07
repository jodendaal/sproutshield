package com.sproutshield.child.ml

import android.content.Context
import com.sproutshield.child.data.model.CategoryRiskSetting

/**
 * Runtime-switchable analyzer that lets devices opt into experimental models
 * (such as SproutShield Keeper v1.0) via policy without restarting the app,
 * while keeping the standard ensemble as the default and fallback.
 */
class SelectableTextRiskAnalyzer(
    private val standardAnalyzer: ITextRiskAnalyzer,
    private val optionalFactories: Map<String, () -> ITextRiskAnalyzer?> = emptyMap()
) : ITextRiskAnalyzer {

    private val loaded = mutableMapOf<String, ITextRiskAnalyzer?>(STANDARD_PROFILE to standardAnalyzer)
    private var currentProfile: String = STANDARD_PROFILE
    private var currentAnalyzer: ITextRiskAnalyzer = standardAnalyzer
    private var currentMinRisk: Float = LighthouseConfig.DEFAULT_MIN_RISK
    private var currentAlertThreshold: Float? = null
    private var currentCategorySettings: Map<String, CategoryRiskSetting> = emptyMap()

    val activeProfile: String
        @Synchronized get() = currentProfile

    override val name: String
        @Synchronized get() = currentAnalyzer.name

    override var minRisk: Float
        @Synchronized get() = currentMinRisk
        @Synchronized set(value) {
            val clamped = value.coerceIn(0f, 1f)
            currentMinRisk = clamped
            currentAnalyzer.minRisk = clamped
        }

    var alertThreshold: Float?
        @Synchronized get() = currentAlertThreshold
        @Synchronized set(value) {
            val clamped = value?.coerceIn(0f, 1f)
            currentAlertThreshold = clamped
            (currentAnalyzer as? CompositeTextRiskAnalyzer)?.alertThreshold = clamped
            (currentAnalyzer as? TextRiskAnalyzer)?.defaultThreshold = clamped
        }

    var categorySettings: Map<String, CategoryRiskSetting>
        @Synchronized get() = currentCategorySettings
        @Synchronized set(value) {
            currentCategorySettings = value
            (currentAnalyzer as? CompositeTextRiskAnalyzer)?.categorySettings = value
            (currentAnalyzer as? TextRiskAnalyzer)?.categorySettings = value
        }

    @Synchronized
    fun selectProfile(profileId: String?): Boolean {
        val normalized = profileId?.trim()?.lowercase().orEmpty().ifEmpty { STANDARD_PROFILE }
        if (normalized == currentProfile) return true

        if (normalized == STANDARD_PROFILE) {
            currentProfile = STANDARD_PROFILE
            currentAnalyzer = standardAnalyzer
            currentAnalyzer.minRisk = currentMinRisk
            (currentAnalyzer as? CompositeTextRiskAnalyzer)?.let {
                it.alertThreshold = currentAlertThreshold
                it.categorySettings = currentCategorySettings
            }
            return true
        }

        val candidate = if (loaded.containsKey(normalized)) {
            loaded[normalized]
        } else {
            val created = optionalFactories[normalized]?.invoke()
            loaded[normalized] = created
            created
        }

        if (candidate == null) {
            currentProfile = STANDARD_PROFILE
            currentAnalyzer = standardAnalyzer
            currentAnalyzer.minRisk = currentMinRisk
            (currentAnalyzer as? CompositeTextRiskAnalyzer)?.let {
                it.alertThreshold = currentAlertThreshold
                it.categorySettings = currentCategorySettings
            }
            return false
        }

        currentProfile = normalized
        currentAnalyzer = candidate
        currentAnalyzer.minRisk = currentMinRisk
        (currentAnalyzer as? CompositeTextRiskAnalyzer)?.let {
            it.alertThreshold = currentAlertThreshold
            it.categorySettings = currentCategorySettings
        }
        return true
    }

    override fun analyze(text: String): RiskResult? {
        val analyzer = synchronized(this) { currentAnalyzer }
        return analyzer.analyze(text)
    }

    companion object {
        const val STANDARD_PROFILE = "standard"
        const val KEEPER_V1_PROFILE = "keeper_v1"

        fun create(context: Context): SelectableTextRiskAnalyzer {
            val appContext = context.applicationContext
            val standard = CompositeTextRiskAnalyzer.create(appContext)
            val factories = mapOf<String, () -> ITextRiskAnalyzer?>(
                KEEPER_V1_PROFILE to {
                    val v1 = TextRiskAnalyzer.create(
                        context = appContext,
                        onnxAssetName = "keeper-v1.onnx",
                        metaAssetName = "keeper-v1.json",
                        analyzerName = "sproutshield-keeper-v1"
                    )
                    v1?.let { CompositeTextRiskAnalyzer(listOf(it, SafetyPatternAnalyzer())) }
                }
            )
            return SelectableTextRiskAnalyzer(standard, factories).apply {
                selectProfile(KEEPER_V1_PROFILE)
            }
        }
    }
}
