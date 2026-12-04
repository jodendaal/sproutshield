package com.sproutshield.child.data.remote.model

import com.google.gson.annotations.SerializedName

/**
 * API request/response payloads matching the SproutShield backend contract.
 *
 * The backend uses snake_case in some fields; Gson maps them to Kotlin camelCase.
 */

data class PairRequest(
    @SerializedName("pairing_code") val pairingCode: String,
    @SerializedName("device_name") val deviceName: String
)

data class PairResponse(
    @SerializedName("device_id") val deviceId: String,
    @SerializedName("access_token") val accessToken: String,
    @SerializedName("family_id") val familyId: String
)

data class PolicyResponse(
    val version: Int,
    val rules: List<PolicyRuleDto>? = null,
    @SerializedName("app_rules") val appRules: List<Map<String, Any>>? = null,
    @SerializedName("web_rules") val webRules: List<Map<String, Any>>? = null,
    @SerializedName("time_rules") val timeRules: List<Map<String, Any>>? = null,
    @SerializedName("location_rules") val locationRules: List<Map<String, Any>>? = null,
    @SerializedName("ml_settings") val mlSettings: MlSettingsDto? = null
)

data class MlSettingsDto(
    @SerializedName("screen_text_analysis_enabled") val screenTextAnalysisEnabled: Boolean? = null,
    @SerializedName("scan_mode") val scanMode: String? = null,
    @SerializedName("scan_packages") val scanPackages: List<String>? = null,
    @SerializedName("scan_interval_seconds") val scanIntervalSeconds: Int? = null,
    @SerializedName("max_text_length") val maxTextLength: Int? = null,
    @SerializedName("pause_on_low_battery") val pauseOnLowBattery: Boolean? = null,
    @SerializedName("pause_when_screen_off") val pauseWhenScreenOff: Boolean? = null,
    @SerializedName("risk_threshold") val riskThreshold: Float? = null,
    @SerializedName("show_scam_warning_banner") val showScamWarningBanner: Boolean? = null
)

data class PolicyRuleDto(
    val type: String? = null,
    val action: String? = null,
    val target: String? = null,
    val details: Map<String, Any>? = null
)

data class AlertRequest(
    val category: String,
    val severity: String = "medium",
    val summary: String,
    val details: String? = null,
    val confidence: Float? = null
)

data class AlertResponse(
    val id: String,
    val received: Boolean
)

data class LocationRequest(
    val latitude: Double,
    val longitude: Double
)

data class CheckInResponse(
    val received: Boolean
)

data class AppUsageEntryDto(
    @SerializedName("process_name") val processName: String,
    @SerializedName("window_title") val windowTitle: String? = null,
    @SerializedName("started_at") val startedAt: String,
    @SerializedName("duration_seconds") val durationSeconds: Int
)

data class AppUsagePayloadDto(
    val entries: List<AppUsageEntryDto>
)

data class UsageIngestResponse(
    val received: Boolean,
    val count: Int = 0
)
