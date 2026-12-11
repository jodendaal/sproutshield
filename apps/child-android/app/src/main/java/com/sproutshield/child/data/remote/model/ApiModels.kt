package com.sproutshield.child.data.remote.model

import com.google.gson.annotations.SerializedName

/**
 * API request/response payloads matching the SproutShield backend contract.
 *
 * The backend uses snake_case in some fields; Gson maps them to Kotlin camelCase.
 */

data class PairRequest(
    @SerializedName("pairing_code") val pairingCode: String,
    @SerializedName("device_name") val deviceName: String,
    @SerializedName("public_key") val publicKey: String = ""
)

data class PairResponse(
    @SerializedName("device_id") val deviceId: String,
    @SerializedName("access_token") val accessToken: String,
    @SerializedName("refresh_token") val refreshToken: String = "",
    @SerializedName("expires_in") val expiresIn: Int = 3600,
    @SerializedName("family_id") val familyId: String
)

data class RefreshTokenRequest(
    @SerializedName("refresh_token") val refreshToken: String
)

data class RefreshTokenResponse(
    @SerializedName("access_token") val accessToken: String,
    @SerializedName("refresh_token") val refreshToken: String,
    @SerializedName("expires_in") val expiresIn: Int
)

data class PolicyResponse(
    val version: Int,
    val rules: List<PolicyRuleDto>? = null,
    @SerializedName("app_rules") val appRules: List<Map<String, Any>>? = null,
    @SerializedName("web_rules") val webRules: List<Map<String, Any>>? = null,
    @SerializedName("time_rules") val timeRules: List<Map<String, Any>>? = null,
    @SerializedName("location_rules") val locationRules: List<Map<String, Any>>? = null,
    @SerializedName("ml_settings") val mlSettings: MlSettingsDto? = null,
    @SerializedName("web_filtering") val webFiltering: WebFilteringSettingsDto? = null,
    @SerializedName("screen_time") val screenTime: ScreenTimeSettingsDto? = null,
    @SerializedName("location_settings") val locationSettings: LocationSettingsDto? = null
)

data class LocationSettingsDto(
    @SerializedName("high_detail_trail") val highDetailTrail: Boolean? = null
)

data class ScheduleRoutineDto(
    val id: String? = null,
    val name: String? = null,
    val enabled: Boolean? = null,
    @SerializedName("days_of_week") val daysOfWeek: List<Int>? = null,
    @SerializedName("start_time") val startTime: String? = null,
    @SerializedName("end_time") val endTime: String? = null,
    val mode: String? = null,
    @SerializedName("blocked_apps") val blockedApps: List<String>? = null,
    @SerializedName("allowed_apps") val allowedApps: List<String>? = null,
    @SerializedName("blocked_categories") val blockedCategories: List<String>? = null,
    @SerializedName("blocked_domains") val blockedDomains: List<String>? = null
)

data class AppDailyLimitDto(
    val target: String? = null,
    @SerializedName("daily_minutes") val dailyMinutes: Int? = null
)

data class TimeGrantDto(
    val id: String? = null,
    val scope: String? = null,
    val target: String? = null,
    @SerializedName("bonus_minutes") val bonusMinutes: Int? = null,
    @SerializedName("granted_at") val grantedAt: String? = null,
    @SerializedName("expires_at") val expiresAt: String? = null,
    val note: String? = null
)

data class ScreenTimeSettingsDto(
    @SerializedName("internet_paused") val internetPaused: Boolean? = null,
    @SerializedName("pause_until") val pauseUntil: String? = null,
    @SerializedName("daily_limit_minutes") val dailyLimitMinutes: Int? = null,
    @SerializedName("app_limits") val appLimits: List<AppDailyLimitDto>? = null,
    val schedules: List<ScheduleRoutineDto>? = null,
    @SerializedName("allow_time_requests") val allowTimeRequests: Boolean? = null,
    @SerializedName("time_grants") val timeGrants: List<TimeGrantDto>? = null
)

data class TimeRequestCreateDto(
    val scope: String = "device",
    val target: String? = null,
    @SerializedName("requested_minutes") val requestedMinutes: Int = 15,
    val reason: String? = null
)

data class TimeRequestDto(
    val id: String,
    @SerializedName("device_id") val deviceId: String,
    val scope: String,
    val target: String? = null,
    @SerializedName("requested_minutes") val requestedMinutes: Int,
    @SerializedName("granted_minutes") val grantedMinutes: Int? = null,
    val reason: String? = null,
    val status: String,
    @SerializedName("parent_note") val parentNote: String? = null,
    @SerializedName("created_at") val createdAt: String? = null,
    @SerializedName("resolved_at") val resolvedAt: String? = null
)

data class WebFilteringSettingsDto(
    val enabled: Boolean? = null,
    @SerializedName("dns_profile") val dnsProfile: String? = null,
    @SerializedName("blocked_categories") val blockedCategories: List<String>? = null,
    @SerializedName("safesearch_enabled") val safesearchEnabled: Boolean? = null,
    @SerializedName("youtube_restricted_mode") val youtubeRestrictedMode: String? = null,
    @SerializedName("block_doh_bypass") val blockDohBypass: Boolean? = null,
    @SerializedName("friendly_block_alerts") val friendlyBlockAlerts: Boolean? = null,
    @SerializedName("local_dns_server") val localDnsServer: String? = null
)

data class CategoryRiskSettingDto(
    val enabled: Boolean? = null,
    val threshold: Float? = null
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
    @SerializedName("category_settings") val categorySettings: Map<String, CategoryRiskSettingDto>? = null,
    @SerializedName("show_scam_warning_banner") val showScamWarningBanner: Boolean? = null,
    @SerializedName("llm_analysis_enabled") val llmAnalysisEnabled: Boolean? = null,
    @SerializedName("llm_mode") val llmMode: String? = null,
    @SerializedName("llm_pre_threshold") val llmPreThreshold: Float? = null,
    @SerializedName("llm_include_screenshot") val llmIncludeScreenshot: Boolean? = null,
    @SerializedName("llm_suppress_false_positives") val llmSuppressFalsePositives: Boolean? = null,
    @SerializedName("llm_cooldown_seconds") val llmCooldownSeconds: Int? = null,
    @SerializedName("auto_update_mode") val autoUpdateMode: String? = null,
    @SerializedName("ml_model") val mlModel: String? = null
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

data class DeviceTriageRequest(
    val text: String,
    val source: String,
    val domain: String? = null,
    @SerializedName("local_category") val localCategory: String? = null,
    @SerializedName("local_severity") val localSeverity: String? = null,
    @SerializedName("local_confidence") val localConfidence: Float? = null,
    val fingerprint: String? = null
)

data class DeviceTriageResponse(
    val triaged: Boolean,
    @SerializedName("alert_created") val alertCreated: Boolean,
    val suppressed: Boolean,
    @SerializedName("alert_id") val alertId: String? = null,
    val category: String? = null,
    val severity: String? = null,
    val confidence: Float? = null
)

data class LocationRequest(
    val latitude: Double,
    val longitude: Double,
    @SerializedName("accuracy_meters") val accuracyMeters: Float? = null,
    val source: String? = null,
    val precision: String? = null,
    @SerializedName("recorded_at") val recordedAt: String? = null
)

data class LocationBatchRequest(
    val points: List<LocationRequest>
)

data class LocationBatchResponse(
    val received: Boolean = true,
    val accepted: Int = 0,
    val skipped: Int = 0
)

data class LocationCheckInRequest(
    val latitude: Double? = null,
    val longitude: Double? = null,
    val note: String? = null,
    @SerializedName("accuracy_meters") val accuracyMeters: Float? = null,
    val source: String? = null,
    val precision: String? = null
)

data class LocationCheckInResponse(
    val received: Boolean = true,
    @SerializedName("alert_id") val alertId: String = "",
    @SerializedName("matched_place") val matchedPlace: String? = null,
    val summary: String? = null
)

data class CheckInResponse(
    val received: Boolean,
    @SerializedName("policy_version") val policyVersion: Int? = null,
    @SerializedName("policy_etag") val policyEtag: String? = null
)

data class ProtectionStatusRequest(
    @SerializedName("web_shield") val webShield: String = "unknown",
    val accessibility: String = "unknown",
    @SerializedName("notification_listener") val notificationListener: String = "unknown",
    @SerializedName("private_dns_conflict") val privateDnsConflict: Boolean = false,
    @SerializedName("private_dns_mode") val privateDnsMode: String? = null,
    @SerializedName("always_on_vpn") val alwaysOnVpn: Boolean = false,
    @SerializedName("browser_doh_locked") val browserDohLocked: Boolean = false,
    @SerializedName("nrpt_active") val nrptActive: Boolean = false,
    @SerializedName("parent_pin_set") val parentPinSet: Boolean = false,
    @SerializedName("location_services") val locationServices: String = "unknown"
)

data class CheckInRequest(
    @SerializedName("protection_status") val protectionStatus: ProtectionStatusRequest? = null
)

data class AppUsageEntryDto(
    @SerializedName("process_name") val processName: String,
    @SerializedName("display_name") val displayName: String? = null,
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

data class UpdateManifestDto(
    val platform: String,
    @SerializedName("latest_version") val latestVersion: String,
    @SerializedName("min_supported_version") val minSupportedVersion: String,
    @SerializedName("current_version") val currentVersion: String? = null,
    @SerializedName("update_available") val updateAvailable: Boolean,
    val required: Boolean,
    @SerializedName("download_url") val downloadUrl: String? = null,
    val sha256: String? = null,
    @SerializedName("release_url") val releaseUrl: String? = null,
    @SerializedName("release_notes") val releaseNotes: String? = null
)

data class LocationHistoryPointDto(
    val id: String,
    val latitude: Double,
    val longitude: Double,
    val timestamp: String,
    val source: String = "gps",
    val precision: String = "unknown",
    @SerializedName("accuracy_meters") val accuracyMeters: Float? = null,
    @SerializedName("place_name") val placeName: String? = null,
    val note: String? = null
)

data class LocationHistoryStopDto(
    val id: String,
    @SerializedName("device_id") val deviceId: String,
    val latitude: Double,
    val longitude: Double,
    @SerializedName("place_name") val placeName: String? = null,
    @SerializedName("started_at") val startedAt: String,
    @SerializedName("ended_at") val endedAt: String,
    @SerializedName("duration_seconds") val durationSeconds: Int = 0,
    @SerializedName("point_count") val pointCount: Int = 0,
    @SerializedName("has_check_in") val hasCheckIn: Boolean = false,
    @SerializedName("check_in_notes") val checkInNotes: List<String> = emptyList()
)

data class LocationHistorySummaryDto(
    @SerializedName("total_distance_meters") val totalDistanceMeters: Double = 0.0,
    @SerializedName("stop_count") val stopCount: Int = 0,
    @SerializedName("point_count") val pointCount: Int = 0,
    @SerializedName("moving_seconds") val movingSeconds: Int = 0
)

data class DeviceLocationHistoryDto(
    @SerializedName("device_id") val deviceId: String,
    @SerializedName("device_name") val deviceName: String,
    @SerializedName("person_id") val personId: String? = null,
    @SerializedName("person_name") val personName: String? = null,
    @SerializedName("is_self") val isSelf: Boolean = false,
    val platform: String = "android",
    val points: List<LocationHistoryPointDto> = emptyList(),
    val stops: List<LocationHistoryStopDto> = emptyList(),
    val summary: LocationHistorySummaryDto = LocationHistorySummaryDto()
)

data class SavedPlaceDto(
    val id: String,
    val name: String,
    val latitude: Double,
    val longitude: Double,
    @SerializedName("radius_meters") val radiusMeters: Double = 150.0
)

data class LocationHistoryResponseDto(
    @SerializedName("retention_days") val retentionDays: Int? = null,
    @SerializedName("from_date") val fromDate: String = "",
    @SerializedName("to_date") val toDate: String = "",
    val devices: List<DeviceLocationHistoryDto> = emptyList(),
    val places: List<SavedPlaceDto> = emptyList()
)

data class FamilyMemberLocationDeviceDto(
    @SerializedName("device_id") val deviceId: String,
    @SerializedName("device_name") val deviceName: String,
    val platform: String = "android",
    val latitude: Double,
    val longitude: Double,
    @SerializedName("updated_at") val updatedAt: String,
    val source: String? = null,
    val precision: String = "unknown",
    @SerializedName("accuracy_meters") val accuracyMeters: Double? = null,
    @SerializedName("place_name") val placeName: String? = null
)

data class FamilyMemberLiveLocationDto(
    @SerializedName("member_id") val memberId: String,
    @SerializedName("user_id") val userId: String,
    val name: String,
    val role: String,
    @SerializedName("location_sharing_mode") val locationSharingMode: String = "off",
    @SerializedName("is_self") val isSelf: Boolean = false,
    val devices: List<FamilyMemberLocationDeviceDto> = emptyList()
)

data class FamilyLiveLocationsResponseDto(
    val members: List<FamilyMemberLiveLocationDto> = emptyList(),
    val places: List<SavedPlaceDto> = emptyList()
)
