package com.sproutshield.child.data.model

import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.PolicyRuleDto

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
    val webFiltering: WebFilteringSettings = WebFilteringSettings()
) {
    /** All package names that should be blocked right now. */
    fun blockedPackages(): Set<String> = appRules
        .filter { it.action.equals("block", ignoreCase = true) }
        .map { it.packageName }
        .toSet()

    /** All normalized domains that should be blocked right now. */
    fun blockedDomains(): Set<String> = webRules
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

    /** All normalized domains explicitly allowed by parent overrides. */
    fun allowedDomains(): Set<String> = webRules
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
    val action: String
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
    val showScamWarningBanner: Boolean = false,
    val llmAnalysisEnabled: Boolean = false,
    val llmMode: String = "escalate",
    val llmPreThreshold: Float = 0.5f,
    val llmIncludeScreenshot: Boolean = false,
    val llmSuppressFalsePositives: Boolean = true,
    val llmCooldownSeconds: Int = 30,
    val autoUpdateMode: String = "all",
    val mlModel: String = "keeper_v1"
)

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
            parsedLocationRules.add(
                LocationRule(
                    name = map["name"]?.toString() ?: "Unnamed",
                    latitude = lat,
                    longitude = lon,
                    radiusMeters = radius,
                    action = map["action"]?.toString() ?: "alert"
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

    return Policy(
        version = version,
        appRules = parsedAppRules,
        webRules = parsedWebRules,
        timeRules = parsedTimeRules,
        locationRules = parsedLocationRules,
        mlSettings = parsedMlSettings,
        webFiltering = parsedWebFiltering
    )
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
