package com.sproutshield.child.service.dns

import android.content.Context
import android.content.SharedPreferences
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.Executors

data class BlockedSiteEntry(
    val key: String,
    val displayDomain: String,
    val reason: String,
    val hitCount: Int,
    val firstBlockedAtMs: Long,
    val lastBlockedAtMs: Long
)

internal interface BlockedSiteStore {
    fun load(): List<BlockedSiteEntry>
    fun save(entries: List<BlockedSiteEntry>)
}

private class SharedPrefsBlockedSiteStore(
    private val prefs: SharedPreferences
) : BlockedSiteStore {
    private val gson = Gson()
    private val executor = Executors.newSingleThreadExecutor()

    override fun load(): List<BlockedSiteEntry> {
        val raw = prefs.getString(KEY_ENTRIES, null) ?: return emptyList()
        return try {
            val type = object : TypeToken<List<BlockedSiteEntry>>() {}.type
            gson.fromJson<List<BlockedSiteEntry>>(raw, type) ?: emptyList()
        } catch (_: Exception) {
            emptyList()
        }
    }

    override fun save(entries: List<BlockedSiteEntry>) {
        val snapshot = entries.toList()
        executor.execute {
            prefs.edit().putString(KEY_ENTRIES, gson.toJson(snapshot)).apply()
        }
    }

    companion object {
        private const val KEY_ENTRIES = "blocked_site_entries"
    }
}

/**
 * Tracks recently blocked websites in a clean, subdomain-grouped feed for the child's
 * My Activity screen while deduplicating noisy CDN/background app DNS retries.
 */
class BlockedSiteTracker internal constructor(
    private val store: BlockedSiteStore? = null,
    private val clock: () -> Long = System::currentTimeMillis
) {
    private val lock = Any()
    private val entriesMap = LinkedHashMap<String, BlockedSiteEntry>()
    private val _entries = MutableStateFlow<List<BlockedSiteEntry>>(emptyList())
    val entries: StateFlow<List<BlockedSiteEntry>> = _entries.asStateFlow()

    init {
        val initial = store?.load().orEmpty()
        val now = clock()
        synchronized(lock) {
            initial
                .filter { now - it.lastBlockedAtMs <= MAX_AGE_MS && it.displayDomain.isNotBlank() }
                .sortedByDescending { it.lastBlockedAtMs }
                .take(MAX_ENTRIES)
                .forEach { entriesMap[it.key] = it }
            _entries.value = entriesMap.values.sortedByDescending { it.lastBlockedAtMs }
        }
    }

    /**
     * Records a blocked DNS query, collapsing subdomains and companion CDNs onto their
     * user-readable service/rule domain and incrementing its hit count.
     *
     * @return the canonical group key (`<displayDomain>|<reason>`) for alert cooldown tracking,
     * or `null` if the domain was empty/ignored.
     */
    fun record(domain: String, reason: String): BlockedSiteEntry? {
        if (reason == "doh_bypass_guard") return null
        val displayDomain = canonicalDisplayDomain(domain, reason)
        if (displayDomain.isEmpty()) return null

        val cleanReason = reason.ifBlank { "blocked" }
        val key = "$displayDomain|$cleanReason"
        val now = clock()

        val resultEntry: BlockedSiteEntry
        val snapshot: List<BlockedSiteEntry>
        synchronized(lock) {
            pruneLocked(now)
            val existing = entriesMap[key]
            resultEntry = if (existing != null) {
                existing.copy(
                    hitCount = existing.hitCount + 1,
                    lastBlockedAtMs = now
                )
            } else {
                BlockedSiteEntry(
                    key = key,
                    displayDomain = displayDomain,
                    reason = cleanReason,
                    hitCount = 1,
                    firstBlockedAtMs = now,
                    lastBlockedAtMs = now
                )
            }
            entriesMap[key] = resultEntry

            if (entriesMap.size > MAX_ENTRIES) {
                val oldestKey = entriesMap.values.minByOrNull { it.lastBlockedAtMs }?.key
                if (oldestKey != null) entriesMap.remove(oldestKey)
            }

            snapshot = entriesMap.values.sortedByDescending { it.lastBlockedAtMs }
            _entries.value = snapshot
        }

        store?.save(snapshot)
        return resultEntry
    }

    fun clear() {
        synchronized(lock) {
            entriesMap.clear()
            _entries.value = emptyList()
        }
        store?.save(emptyList())
    }

    private fun pruneLocked(nowMs: Long) {
        val iter = entriesMap.entries.iterator()
        while (iter.hasNext()) {
            val entry = iter.next().value
            if (nowMs - entry.lastBlockedAtMs > MAX_AGE_MS) {
                iter.remove()
            }
        }
    }

    companion object {
        internal const val MAX_AGE_MS = 24L * 60L * 60_000L
        internal const val MAX_ENTRIES = 25
        private const val PREFS_NAME = "sproutshield_blocked_sites"

        private val companionCdnMap = mapOf(
            "fbcdn.net" to "facebook.com",
            "fbsbx.com" to "facebook.com",
            "cdninstagram.com" to "instagram.com",
            "tiktokcdn.com" to "tiktok.com",
            "tiktokv.com" to "tiktok.com",
            "byteoversea.com" to "tiktok.com",
            "sc-cdn.net" to "snapchat.com",
            "snap-dev.net" to "snapchat.com",
            "redd.it" to "reddit.com",
            "redditmedia.com" to "reddit.com",
            "redditstatic.com" to "reddit.com",
            "twimg.com" to "x.com",
            "rbxcdn.com" to "roblox.com",
            "ytimg.com" to "youtube.com",
            "googlevideo.com" to "youtube.com",
            "nflxvideo.net" to "netflix.com",
            "nflxso.net" to "netflix.com",
            "ttvnw.net" to "twitch.tv"
        )

        private val twoPartPublicSuffixPrefixes = setOf("co", "com", "org", "net", "ac", "gov", "edu")

        @Volatile
        private var instance: BlockedSiteTracker? = null

        fun getInstance(context: Context): BlockedSiteTracker =
            instance ?: synchronized(this) {
                instance ?: BlockedSiteTracker(
                    store = SharedPrefsBlockedSiteStore(
                        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                    )
                ).also { instance = it }
            }

        /**
         * Collapses noisy subdomains and companion CDN domains (e.g., `sonar6.xy.fbcdn.net`,
         * `chat-e2ee-mini.facebook.com`, `web.facebook.com`) into a readable root service domain.
         */
        fun canonicalDisplayDomain(rawDomain: String, reason: String? = null): String {
            if (!reason.isNullOrBlank() && reason.startsWith("blocked_domain:")) {
                val ruleDomain = DomainTrie.normalizeDomain(
                    reason.removePrefix("blocked_domain:"),
                    stripWww = true
                )
                if (ruleDomain.isNotEmpty()) {
                    return companionCdnMap[ruleDomain] ?: ruleDomain
                }
            }

            val host = DomainTrie.normalizeDomain(rawDomain, stripWww = true)
            if (host.isEmpty()) return ""

            val root = extractRegistrableDomain(host)
            return companionCdnMap[root] ?: root
        }

        fun formatReasonLabel(reason: String?): String = when {
            reason.isNullOrBlank() -> "Family policy"
            reason.startsWith("blocked_domain:") -> "Blocked site rule"
            reason == "category:social_media" -> "Social media"
            reason == "category:gaming" -> "Gaming"
            reason == "category:video_streaming" -> "Video streaming"
            reason == "category:gambling" -> "Gambling"
            reason == "category:ai_companions" -> "AI companions"
            reason == "category:adult" -> "Adult content"
            reason == "category:malware_phishing" -> "Security threat"
            reason.startsWith("category:") ->
                reason.removePrefix("category:").replace('_', ' ').replaceFirstChar { it.uppercase() }
            reason == "cloudflare_family" -> "Family safe DNS"
            reason == "cloudflare_malware" -> "Malware protection"
            else -> "Family policy"
        }

        private fun extractRegistrableDomain(host: String): String {
            val parts = host.split('.').filter { it.isNotEmpty() }
            if (parts.size <= 2) return host
            val tld = parts[parts.lastIndex]
            val sld = parts[parts.lastIndex - 1]
            return if (tld.length == 2 && sld in twoPartPublicSuffixPrefixes && parts.size >= 3) {
                parts.takeLast(3).joinToString(".")
            } else {
                parts.takeLast(2).joinToString(".")
            }
        }
    }
}
