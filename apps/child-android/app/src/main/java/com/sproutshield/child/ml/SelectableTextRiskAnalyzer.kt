package com.sproutshield.child.ml

import android.content.Context
import com.sproutshield.child.data.model.CategoryRiskSetting

/**
 * Runtime-switchable analyzer that lazily loads only the active model profile
 * (such as SproutShield Keeper v1.0) and closes any previously loaded profile
 * before switching, so at most one ONNX model profile resides in RAM at a time.
 */
class SelectableTextRiskAnalyzer(
    private val factories: Map<String, () -> ITextRiskAnalyzer?>,
    initialProfile: String = STANDARD_PROFILE
) : ITextRiskAnalyzer {

    constructor(
        standardAnalyzer: ITextRiskAnalyzer,
        optionalFactories: Map<String, () -> ITextRiskAnalyzer?> = emptyMap()
    ) : this(
        factories = buildMap {
            put(STANDARD_PROFILE) { standardAnalyzer }
            putAll(optionalFactories)
        },
        initialProfile = STANDARD_PROFILE
    )

    private var desiredProfile: String = normalizeProfile(initialProfile)
    private var loadedProfile: String? = null
    private var loadedAnalyzer: ITextRiskAnalyzer? = null
    private val failedProfiles = mutableSetOf<String>()

    private var currentMinRisk: Float = LighthouseConfig.DEFAULT_MIN_RISK
    private var currentAlertThreshold: Float? = null
    private var currentCategorySettings: Map<String, CategoryRiskSetting> = emptyMap()

    val activeProfile: String
        @Synchronized get() = loadedProfile ?: desiredProfile

    override val name: String
        @Synchronized get() = loadedAnalyzer?.name ?: "selectable($desiredProfile)"

    override var minRisk: Float
        @Synchronized get() = currentMinRisk
        @Synchronized set(value) {
            val clamped = value.coerceIn(0f, 1f)
            currentMinRisk = clamped
            loadedAnalyzer?.let { it.minRisk = clamped }
        }

    var alertThreshold: Float?
        @Synchronized get() = currentAlertThreshold
        @Synchronized set(value) {
            val clamped = value?.coerceIn(0f, 1f)
            currentAlertThreshold = clamped
            loadedAnalyzer?.let { applyThresholdSettingsLocked(it) }
        }

    var categorySettings: Map<String, CategoryRiskSetting>
        @Synchronized get() = currentCategorySettings
        @Synchronized set(value) {
            currentCategorySettings = value
            loadedAnalyzer?.let { applyThresholdSettingsLocked(it) }
        }

    @Synchronized
    fun selectProfile(profileId: String?): Boolean {
        val normalized = normalizeProfile(profileId)
        if (normalized !in factories || normalized in failedProfiles) {
            desiredProfile = STANDARD_PROFILE
            return normalized == STANDARD_PROFILE &&
                STANDARD_PROFILE in factories &&
                STANDARD_PROFILE !in failedProfiles
        }
        desiredProfile = normalized
        return true
    }

    @Synchronized
    override fun analyze(text: String): RiskResult? {
        val analyzer = ensureAnalyzerLocked() ?: return null
        return analyzer.analyze(text)
    }

    @Synchronized
    fun analyzeConfigured(
        text: String,
        profileId: String?,
        alertThreshold: Float?,
        categorySettings: Map<String, CategoryRiskSetting>,
        minRisk: Float
    ): RiskResult? {
        selectProfile(profileId)
        this.alertThreshold = alertThreshold
        this.categorySettings = categorySettings
        this.minRisk = minRisk
        val analyzer = ensureAnalyzerLocked() ?: return null
        return analyzer.analyze(text)
    }

    @Synchronized
    override fun close() {
        loadedAnalyzer?.close()
        loadedAnalyzer = null
        loadedProfile = null
    }

    private fun ensureAnalyzerLocked(): ITextRiskAnalyzer? {
        val target = desiredProfile
        val current = loadedAnalyzer
        if (current != null && loadedProfile == target) {
            applyAllSettingsLocked(current)
            return current
        }

        if (current != null && loadedProfile != target) {
            current.close()
            loadedAnalyzer = null
            loadedProfile = null
        }

        val created = if (target !in failedProfiles) factories[target]?.invoke() else null
        if (created != null) {
            loadedAnalyzer = created
            loadedProfile = target
            applyAllSettingsLocked(created)
            return created
        }

        failedProfiles.add(target)
        if (target != STANDARD_PROFILE && STANDARD_PROFILE !in failedProfiles) {
            desiredProfile = STANDARD_PROFILE
            val fallback = factories[STANDARD_PROFILE]?.invoke()
            if (fallback != null) {
                loadedAnalyzer = fallback
                loadedProfile = STANDARD_PROFILE
                applyAllSettingsLocked(fallback)
                return fallback
            }
            failedProfiles.add(STANDARD_PROFILE)
        }
        return null
    }

    private fun applyAllSettingsLocked(analyzer: ITextRiskAnalyzer) {
        analyzer.minRisk = currentMinRisk
        applyThresholdSettingsLocked(analyzer)
    }

    private fun applyThresholdSettingsLocked(analyzer: ITextRiskAnalyzer) {
        (analyzer as? CompositeTextRiskAnalyzer)?.let {
            it.alertThreshold = currentAlertThreshold
            it.categorySettings = currentCategorySettings
        }
        (analyzer as? TextRiskAnalyzer)?.let {
            it.defaultThreshold = currentAlertThreshold
            it.categorySettings = currentCategorySettings
        }
    }

    private fun normalizeProfile(profileId: String?): String =
        profileId?.trim()?.lowercase().orEmpty().ifEmpty { STANDARD_PROFILE }

    companion object {
        const val STANDARD_PROFILE = "standard"
        const val KEEPER_V1_PROFILE = "keeper_v1"

        @Volatile
        private var sharedInstance: SelectableTextRiskAnalyzer? = null

        fun getShared(context: Context): SelectableTextRiskAnalyzer {
            sharedInstance?.let { return it }
            return synchronized(this) {
                sharedInstance ?: buildShared(context.applicationContext).also {
                    sharedInstance = it
                }
            }
        }

        fun create(context: Context): SelectableTextRiskAnalyzer = getShared(context)

        private fun buildShared(appContext: Context): SelectableTextRiskAnalyzer {
            val factories = mapOf<String, () -> ITextRiskAnalyzer?>(
                STANDARD_PROFILE to {
                    CompositeTextRiskAnalyzer.create(appContext)
                },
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
            return SelectableTextRiskAnalyzer(factories, initialProfile = KEEPER_V1_PROFILE)
        }
    }
}
