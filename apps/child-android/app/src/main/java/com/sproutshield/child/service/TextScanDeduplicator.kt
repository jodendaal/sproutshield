package com.sproutshield.child.service

import java.security.MessageDigest

/**
 * Thread-safe bounded cache of recently scanned text fingerprints shared between
 * [ScreenTextAnalyzer] and [SproutNotificationListenerService] so an incoming
 * notification scanned in the background is not re-alerted moments later when opened.
 */
object TextScanDeduplicator {
    private const val MAX_ENTRIES = 512
    const val DEFAULT_TTL_MS = 10 * 60 * 1000L

    private val lock = Any()
    private val seenAtMs = LinkedHashMap<String, Long>(64, 0.75f, true)

    fun fingerprint(text: String): String {
        val normalized = text.lowercase().replace(Regex("\\s+"), " ").trim()
        return MessageDigest.getInstance("SHA-256")
            .digest(normalized.toByteArray())
            .take(8)
            .joinToString("") { "%02x".format(it) }
    }

    fun wasRecentlyScanned(
        packageName: String,
        fingerprint: String,
        nowMs: Long = System.currentTimeMillis(),
        ttlMs: Long = DEFAULT_TTL_MS
    ): Boolean {
        val key = "$packageName|$fingerprint"
        synchronized(lock) {
            pruneExpiredLocked(nowMs, ttlMs)
            val ts = seenAtMs[key] ?: return false
            return (nowMs - ts) < ttlMs
        }
    }

    fun shouldScanAndRecord(
        packageName: String,
        fingerprint: String,
        nowMs: Long = System.currentTimeMillis(),
        ttlMs: Long = DEFAULT_TTL_MS
    ): Boolean {
        val key = "$packageName|$fingerprint"
        synchronized(lock) {
            pruneExpiredLocked(nowMs, ttlMs)
            val prev = seenAtMs[key]
            if (prev != null && (nowMs - prev) < ttlMs) {
                return false
            }
            seenAtMs[key] = nowMs
            trimSizeLocked()
            return true
        }
    }

    fun record(
        packageName: String,
        fingerprint: String,
        nowMs: Long = System.currentTimeMillis(),
        ttlMs: Long = DEFAULT_TTL_MS
    ) {
        val key = "$packageName|$fingerprint"
        synchronized(lock) {
            pruneExpiredLocked(nowMs, ttlMs)
            seenAtMs[key] = nowMs
            trimSizeLocked()
        }
    }

    fun clear() {
        synchronized(lock) {
            seenAtMs.clear()
        }
    }

    private fun pruneExpiredLocked(nowMs: Long, ttlMs: Long) {
        val it = seenAtMs.entries.iterator()
        while (it.hasNext()) {
            val entry = it.next()
            if ((nowMs - entry.value) >= ttlMs) {
                it.remove()
            }
        }
    }

    private fun trimSizeLocked() {
        while (seenAtMs.size > MAX_ENTRIES) {
            val eldest = seenAtMs.entries.iterator()
            if (eldest.hasNext()) {
                eldest.next()
                eldest.remove()
            } else {
                break
            }
        }
    }
}
