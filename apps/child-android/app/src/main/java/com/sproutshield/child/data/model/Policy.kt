package com.sproutshield.child.data.model

import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.PolicyRuleDto
import com.sproutshield.child.service.ScreenTimeEvaluator
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset

/**
 * Normalised on-device policy cache.
 *
 * The backend can express rules either as a flat [rules] list with type/action/target/details,
 * or as typed arrays ([app_rules], [web_rules], etc). This model merges both representations so
 * enforcement code only has to look at one place.
 */
data class Policy(
    val version: Int,
    val appRules: List<AppRule> = emptyList(),
    val webRules: List<WebRule> = emptyList(),
    val timeRules: List<TimeRule> = emptyList(),
    val locationRules: List<LocationRule> = emptyList(),
    val mlSettings: MlSettings = MlSettings(),
    val webFiltering: WebFilteringSettings = WebFilteringSettings(),
    val screenTime: ScreenTimeSettings = ScreenTimeSettings(),
    val locationSettings: LocationSettings = LocationSettings()
) {
    private val _blockedPackages: Set<String> by lazy {
        appRules
            .filter { it.action.equals("block", ignoreCase = true) }
            .map { it.packageName }
            .toSet()
    }

    private val _blockedDomains: Set<String> by lazy {
        webRules
            .filter { it.action.equals("block", ignoreCase = true) }
            .map {
                it.category
                    .trim()
                    .lowercase()
                    .removePrefix("http://")
                    .removePrefix("https://")
                    .substringBefore("/")
                    .removePrefix("www.")
            }
            .filter { it.contains(".") }
            .toSet()
    }

    private val _allowedDomains: Set<String> by lazy {
        webRules
            .filter { it.action.equals("allow", ignoreCase = true) }
            .map {
                it.category
                    .trim()
                    .lowercase()
                    .removePrefix("http://")
                    .removePrefix("https://")
                    .substringBefore("/")
                    .removePrefix("www.")
            }
            .filter { it.contains(".") }
            .toSet()
    }

    fun shouldRunWebShield(nowEpochMs: Long = System.currentTimeMillis()): Boolean =
        webFiltering.enabled || ScreenTimeEvaluator.hasDnsEnforcement(screenTime, nowEpochMs)

    fun hasDailyOrAppTimeLimits(): Boolean =
        (screenTime.dailyLimitMinutes != null && screenTime.dailyLimitMinutes > 0) ||
            screenTime.appLimits.any { it.dailyMinutes > 0 }

    fun hasAnyAppEnforcement(): Boolean =
        appRules.isNotEmpty() ||
            hasDailyOrAppTimeLimits() ||
            screenTime.schedules.any { it.enabled }

    /** All package names that should be blocked right now. */
    fun blockedPackages(): Set<String> = _blockedPackages

    /** All normalized domains that should be blocked right now. */
    fun blockedDomains(): Set<String> = _blockedDomains

    /** All normalized domains explicitly allowed by parent overrides. */
    fun allowedDomains(): Set<String> = _allowedDomains

    /** True if [domain] matches a blocked domain (and not an explicit allow override). */
    fun isDomainBlocked(domain: String): Boolean {
        val normalized = domain.trim().lowercase().removePrefix("www.")
        if (normalized.isEmpty()) return false
        if (allowedDomains().any { allowed -> normalized == allowed || normalized.endsWith(".$allowed") }) {
            return false
        }
        return blockedDomains().any { blocked ->
            normalized == blocked || normalized.endsWith(".$blocked")
        }
    }

    /** True if screen-text analysis is enabled for the given package. */
    fun shouldScanPackage(packageName: String): Boolean {
        if (!mlSettings.screenTextAnalysisEnabled) return false
        return when (mlSettings.scanMode) {
            "selected" -> packageName in mlSettings.scanPackages
            else -> true
        }
    }
}

data class AppRule(
    val packageName: String,
    val action: String, // block, allow, alert
    val dailyLimitMinutes: Int? = null,
    val schedule: String? = null
)

data class WebRule(
    val category: String,
    val action: String // block, allow, alert
)

data class TimeRule(
    val bedtimeStart: String,
    val bedtimeEnd: String,
    val schoolDaysOnly: Boolean = false
)

data class LocationRule(
    val name: String,
    val latitude: Double,
    val longitude: Double,
    val radiusMeters: Double,
    val action: String,
    val id: String = ""
)

data class WebFilteringSettings(
    val enabled: Boolean = true,
    val dnsProfile: String = "family", // "off" | "malware" | "family" | "clean"
    val blockedCategories: Set<String> = setOf("adult", "malware_phishing", "gambling"),
    val safesearchEnabled: Boolean = true,
    val youtubeRestrictedMode: String = "off", // "off" | "moderate" | "strict"
    val blockDohBypass: Boolean = true,
    val friendlyBlockAlerts: Boolean = true,
    val localDnsServer: String? = null
)

data class ScheduleRoutine(
    val id: String,
    val name: String,
    val enabled: Boolean = true,
    val daysOfWeek: Set<Int> = setOf(1, 2, 3, 4, 5),
    val startTime: String = "21:00",
    val endTime: String = "07:00",
    val mode: String = "block_selected",
    val blockedApps: Set<String> = emptySet(),
    val allowedApps: Set<String> = emptySet(),
    val blockedCategories: Set<String> = emptySet(),
    val blockedDomains: Set<String> = emptySet()
)

data class LocationSettings(
    val highDetailTrail: Boolean = false
)

data class AppDailyLimit(
    val target: String,
    val dailyMinutes: Int
)

data class TimeGrant(
    val id: String,
    val scope: String = "device", // "device" | "app" | "schedule"
    val target: String? = null,
    val bonusMinutes: Int,
    val grantedAtEpochMs: Long,
    val expiresAtEpochMs: Long,
    val note: String? = null
)

data class ScreenTimeSettings(
    val internetPaused: Boolean = false,
    val pauseUntilEpochMs: Long? = null,
    val dailyLimitMinutes: Int? = null,
    val appLimits: List<AppDailyLimit> = emptyList(),
    val schedules: List<ScheduleRoutine> = emptyList(),
    val allowTimeRequests: Boolean = true,
    val timeGrants: List<TimeGrant> = emptyList()
)

data class CategoryRiskSetting(
    val enabled: Boolean = true,
    val threshold: Float? = null
)

/**
 * On-device ML / screen-text analysis settings.
 *
 * These defaults are conservative to protect battery. Parents can override them
 * via a policy rule of type "ml" sent from the dashboard.
 */
data class MlSettings(
    val screenTextAnalysisEnabled: Boolean = true,
    val scanMode: String = "all", // "all" or "selected"
    val scanPackages: Set<String> = emptySet(),
    val scanIntervalSeconds: Int = 5,
    val maxTextLength: Int = 2000,
    val pauseOnLowBattery: Boolean = true,
    val pauseWhenScreenOff: Boolean = true,
    val riskThreshold: Float = 0.8f,
    val categorySettings: Map<String, CategoryRiskSetting> = emptyMap(),
    val showScamWarningBanner: Boolean = false,
    val llmAnalysisEnabled: Boolean = false,
    val llmMode: String = "escalate",
    val llmPreThreshold: Float = 0.5f,
    val llmIncludeScreenshot: Boolean = false,
    val llmSuppressFalsePositives: Boolean = true,
    val llmCooldownSeconds: Int = 30,
    val autoUpdateMode: String = "all",
    val mlModel: String = "keeper_v1"
) {
    fun isCategoryEnabled(category: String?): Boolean {
        val key = normalizeCategoryKey(category)
        if (key.isEmpty()) return true
        return categorySettings[key]?.enabled ?: true
    }

    fun effectiveThreshold(category: String?): Float {
        val key = normalizeCategoryKey(category)
        if (key.isNotEmpty()) {
            categorySettings[key]?.threshold?.let { return it.coerceIn(0f, 1f) }
        }
        return riskThreshold.coerceIn(0f, 1f)
    }

    fun minPreScreenThreshold(): Float {
        var min = riskThreshold.coerceIn(0f, 1f)
        if (llmAnalysisEnabled) {
            min = minOf(min, llmPreThreshold.coerceIn(0f, 1f))
        }
        for (setting in categorySettings.values) {
            if (setting.enabled && setting.threshold != null) {
                min = minOf(min, setting.threshold.coerceIn(0f, 1f))
            }
        }
        return min
    }

    companion object {
        fun normalizeCategoryKey(category: String?): String =
            category?.trim()?.lowercase()?.replace('_', '-') ?: ""
    }
}

/**
 * Convert the backend policy DTO into the normalised local model.
 */
fun PolicyResponse.toPolicy(): Policy {
    val parsedAppRules = mutableListOf<AppRule>()
    val parsedWebRules = mutableListOf<WebRule>()
    val parsedTimeRules = mutableListOf<TimeRule>()
    val parsedLocationRules = mutableListOf<LocationRule>()

    // Flat rules list (MVP: only app blocking is enforced).
    rules?.forEach { rule ->
        when (rule.type?.lowercase()) {
            "app" -> {
                val pkg = rule.target ?: rule.details?.get("package")?.toString() ?: return@forEach
                parsedAppRules.add(
                    AppRule(
                        packageName = pkg,
                        action = rule.action ?: "block",
                        dailyLimitMinutes = rule.details?.get("daily_limit_minutes")?.toString()?.toIntOrNull(),
                        schedule = rule.details?.get("schedule")?.toString()
                    )
                )
            }
            "web" -> {
                parsedWebRules.add(
                    WebRule(
                        category = rule.target ?: rule.details?.get("category")?.toString() ?: "unknown",
                        action = rule.action ?: "block"
                    )
                )
            }
        }
    }

    // Typed arrays take precedence for MVP app blocking.
    appRules?.forEach { map ->
        map["target"]?.toString()?.let { target ->
            parsedAppRules.add(
                AppRule(
                    packageName = target,
                    action = map["action"]?.toString() ?: "block",
                    dailyLimitMinutes = map["daily_limit_minutes"]?.toString()?.toIntOrNull(),
                    schedule = map["schedule"]?.toString()
                )
            )
        }
    }

    webRules?.forEach { map ->
        val host = map["host"]?.toString()
            ?: map["target"]?.toString()
            ?: map["category"]?.toString()
            ?: return@forEach
        parsedWebRules.add(
            WebRule(
                category = host,
                action = map["action"]?.toString() ?: "block"
            )
        )
    }

    timeRules?.forEach { map ->
        val start = map["bedtime_start"]?.toString() ?: map["start"]?.toString()
        val end = map["bedtime_end"]?.toString() ?: map["end"]?.toString()
        if (start != null && end != null) {
            parsedTimeRules.add(
                TimeRule(
                    bedtimeStart = start,
                    bedtimeEnd = end,
                    schoolDaysOnly = map["school_days_only"] as? Boolean ?: false
                )
            )
        }
    }

    locationRules?.forEach { map ->
        val lat = map["latitude"]?.toString()?.toDoubleOrNull()
        val lon = map["longitude"]?.toString()?.toDoubleOrNull()
        val radius = map["radius_meters"]?.toString()?.toDoubleOrNull()
            ?: map["radius"]?.toString()?.toDoubleOrNull()
            ?: 100.0
        if (lat != null && lon != null) {
            val id = map["id"]?.toString()?.trim()?.takeIf { it.isNotEmpty() }
                ?: "${lat}_${lon}_${radius}"
            parsedLocationRules.add(
                LocationRule(
                    name = map["name"]?.toString() ?: "Unnamed",
                    latitude = lat,
                    longitude = lon,
                    radiusMeters = radius,
                    action = map["action"]?.toString() ?: "alert",
                    id = id
                )
            )
        }
    }

    val parsedMlSettings = mlSettings?.let { dto ->
        MlSettings(
            screenTextAnalysisEnabled = dto.screenTextAnalysisEnabled ?: true,
            scanMode = dto.scanMode?.lowercase() ?: "all",
            scanPackages = dto.scanPackages?.toSet() ?: emptySet(),
            scanIntervalSeconds = (dto.scanIntervalSeconds ?: 5).coerceAtLeast(1),
            maxTextLength = (dto.maxTextLength ?: 2000).coerceAtLeast(100),
            pauseOnLowBattery = dto.pauseOnLowBattery ?: true,
            pauseWhenScreenOff = dto.pauseWhenScreenOff ?: true,
            riskThreshold = (dto.riskThreshold ?: 0.8f).coerceIn(0f, 1f),
            categorySettings = dto.categorySettings.orEmpty().entries.associate { (k, v) ->
                MlSettings.normalizeCategoryKey(k) to CategoryRiskSetting(
                    enabled = v.enabled ?: true,
                    threshold = v.threshold?.coerceIn(0f, 1f)
                )
            }.filterKeys { it.isNotEmpty() },
            showScamWarningBanner = dto.showScamWarningBanner ?: false,
            llmAnalysisEnabled = dto.llmAnalysisEnabled ?: false,
            llmMode = dto.llmMode?.lowercase() ?: "escalate",
            llmPreThreshold = (dto.llmPreThreshold ?: 0.5f).coerceIn(0f, 1f),
            llmIncludeScreenshot = dto.llmIncludeScreenshot ?: false,
            llmSuppressFalsePositives = dto.llmSuppressFalsePositives ?: true,
            llmCooldownSeconds = (dto.llmCooldownSeconds ?: 30).coerceIn(5, 300),
            autoUpdateMode = dto.autoUpdateMode?.lowercase() ?: "all",
            mlModel = dto.mlModel?.lowercase() ?: "keeper_v1"
        )
    } ?: parseMlSettings(rules)

    val parsedWebFiltering = webFiltering?.let { dto ->
        WebFilteringSettings(
            enabled = dto.enabled ?: true,
            dnsProfile = dto.dnsProfile?.lowercase() ?: "family",
            blockedCategories = dto.blockedCategories?.map { it.lowercase() }?.toSet()
                ?: setOf("adult", "malware_phishing", "gambling"),
            safesearchEnabled = dto.safesearchEnabled ?: true,
            youtubeRestrictedMode = dto.youtubeRestrictedMode?.lowercase() ?: "off",
            blockDohBypass = dto.blockDohBypass ?: true,
            friendlyBlockAlerts = dto.friendlyBlockAlerts ?: true,
            localDnsServer = dto.localDnsServer?.trim()?.takeIf { it.isNotEmpty() }
        )
    } ?: WebFilteringSettings()

    val parsedScreenTime = screenTime?.let { dto ->
        ScreenTimeSettings(
            internetPaused = dto.internetPaused ?: false,
            pauseUntilEpochMs = parseIsoToEpochMs(dto.pauseUntil),
            dailyLimitMinutes = dto.dailyLimitMinutes?.takeIf { it > 0 },
            appLimits = dto.appLimits.orEmpty().mapNotNull { lim ->
                val target = lim.target?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                val mins = lim.dailyMinutes?.takeIf { it > 0 } ?: return@mapNotNull null
                AppDailyLimit(target = target, dailyMinutes = mins)
            },
            schedules = dto.schedules.orEmpty().mapNotNull { s ->
                val name = s.name?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                val start = s.startTime?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                val end = s.endTime?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                ScheduleRoutine(
                    id = s.id?.trim()?.takeIf { it.isNotEmpty() } ?: name,
                    name = name,
                    enabled = s.enabled ?: true,
                    daysOfWeek = s.daysOfWeek?.filter { it in 1..7 }?.toSet()?.ifEmpty { setOf(1, 2, 3, 4, 5) }
                        ?: setOf(1, 2, 3, 4, 5),
                    startTime = start,
                    endTime = end,
                    mode = s.mode?.lowercase() ?: "block_selected",
                    blockedApps = s.blockedApps.orEmpty().map { it.trim() }.filter { it.isNotEmpty() }.toSet(),
                    allowedApps = s.allowedApps.orEmpty().map { it.trim() }.filter { it.isNotEmpty() }.toSet(),
                    blockedCategories = s.blockedCategories.orEmpty().map { it.trim().lowercase() }.filter { it.isNotEmpty() }.toSet(),
                    blockedDomains = s.blockedDomains.orEmpty().map { it.trim().lowercase() }.filter { it.isNotEmpty() }.toSet()
                )
            },
            allowTimeRequests = dto.allowTimeRequests ?: true,
            timeGrants = dto.timeGrants.orEmpty().mapNotNull { g ->
                val id = g.id?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                val mins = g.bonusMinutes?.takeIf { it > 0 } ?: return@mapNotNull null
                val grantedAt = parseIsoToEpochMs(g.grantedAt) ?: return@mapNotNull null
                val expiresAt = parseIsoToEpochMs(g.expiresAt) ?: return@mapNotNull null
                TimeGrant(
                    id = id,
                    scope = g.scope?.trim()?.lowercase() ?: "device",
                    target = g.target?.trim()?.takeIf { it.isNotEmpty() },
                    bonusMinutes = mins,
                    grantedAtEpochMs = grantedAt,
                    expiresAtEpochMs = expiresAt,
                    note = g.note?.trim()?.takeIf { it.isNotEmpty() }
                )
            }
        )
    } ?: ScreenTimeSettings()

    val parsedLocationSettings = locationSettings?.let { dto ->
        LocationSettings(highDetailTrail = dto.highDetailTrail ?: false)
    } ?: LocationSettings()

    return Policy(
        version = version,
        appRules = parsedAppRules,
        webRules = parsedWebRules,
        timeRules = parsedTimeRules,
        locationRules = parsedLocationRules,
        mlSettings = parsedMlSettings,
        webFiltering = parsedWebFiltering,
        screenTime = parsedScreenTime,
        locationSettings = parsedLocationSettings
    )
}

private fun parseIsoToEpochMs(raw: String?): Long? {
    val trimmed = raw?.trim()?.takeIf { it.isNotEmpty() } ?: return null
    return runCatching { Instant.parse(trimmed).toEpochMilli() }
        .recoverCatching { OffsetDateTime.parse(trimmed).toInstant().toEpochMilli() }
        .recoverCatching { LocalDateTime.parse(trimmed).toInstant(ZoneOffset.UTC).toEpochMilli() }
        .getOrNull()
}

/**
 * Convenience constructor for tests.
 */
fun PolicyResponse.toPolicy(rules: List<PolicyRuleDto>): Policy =
    copy(rules = rules).toPolicy()

private fun parseMlSettings(rules: List<PolicyRuleDto>?): MlSettings {
    val mlRule = rules?.firstOrNull { it.type?.lowercase() == "ml" }
        ?: return MlSettings()
    val details = mlRule.details ?: return MlSettings()

    fun Map<String, Any>.bool(key: String, default: Boolean): Boolean {
        return when (val v = this[key]) {
            is Boolean -> v
            is String -> v.toBooleanStrictOrNull() ?: default
            else -> default
        }
    }

    fun Map<String, Any>.int(key: String, default: Int): Int {
        return when (val v = this[key]) {
            is Int -> v
            is Number -> v.toInt()
            is String -> v.toIntOrNull() ?: default
            else -> default
        }
    }

    fun Map<String, Any>.string(key: String, default: String): String {
        return this[key]?.toString() ?: default
    }

    fun Map<String, Any>.stringSet(key: String): Set<String> {
        val value = this[key] ?: return emptySet()
        return when (value) {
            is List<*> -> value.mapNotNull { it?.toString() }.toSet()
            is String -> value.split(",").map { it.trim() }.filter { it.isNotEmpty() }.toSet()
            else -> emptySet()
        }
    }

    return MlSettings(
        screenTextAnalysisEnabled = details.bool("screen_text_analysis_enabled", true),
        scanMode = details.string("scan_mode", "all").lowercase(),
        scanPackages = details.stringSet("scan_packages"),
        scanIntervalSeconds = details.int("scan_interval_seconds", 5),
        maxTextLength = details.int("max_text_length", 2000),
        pauseOnLowBattery = details.bool("pause_on_low_battery", true),
        pauseWhenScreenOff = details.bool("pause_when_screen_off", true)
    )
}
