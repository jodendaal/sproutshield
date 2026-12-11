package com.sproutshield.child.service

import android.content.Context
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

/**
 * Lightweight local store of recently submitted pending time requests so the block screen
 * and HomeScreen remember pending requests across app switches (zero network/battery cost)
 * and prevent duplicate request spam.
 */
data class LocalPendingTimeRequest(
    val scope: String,
    val target: String?,
    val requestedMinutes: Int,
    val createdAtEpochMs: Long
)

object PendingTimeRequestStore {
    private const val PREFS_NAME = "sproutshield_pending_time_requests"
    private const val KEY_ENTRIES = "entries_json"
    private const val TTL_MS = 6L * 60L * 60L * 1000L // Matches server 6-hour dedupe window
    private val gson = Gson()
    private val listType = object : TypeToken<List<LocalPendingTimeRequest>>() {}.type

    private fun normalizeKey(scope: String, target: String?): Pair<String, String?> =
        scope.trim().lowercase() to target?.trim()?.lowercase()?.ifEmpty { null }

    fun savePending(
        context: Context,
        scope: String,
        target: String?,
        requestedMinutes: Int,
        nowMs: Long = System.currentTimeMillis()
    ) {
        val (normScope, normTarget) = normalizeKey(scope, target)
        val active = loadAll(context, nowMs)
            .filterNot { normalizeKey(it.scope, it.target) == (normScope to normTarget) }
            .toMutableList()
        active.add(
            LocalPendingTimeRequest(
                scope = normScope,
                target = normTarget,
                requestedMinutes = requestedMinutes,
                createdAtEpochMs = nowMs
            )
        )
        persist(context, active)
    }

    fun findPending(
        context: Context,
        scope: String,
        target: String?,
        nowMs: Long = System.currentTimeMillis()
    ): LocalPendingTimeRequest? {
        val (normScope, normTarget) = normalizeKey(scope, target)
        return loadAll(context, nowMs).firstOrNull {
            normalizeKey(it.scope, it.target) == (normScope to normTarget)
        }
    }

    fun clearPending(
        context: Context,
        scope: String,
        target: String?,
        nowMs: Long = System.currentTimeMillis()
    ) {
        val (normScope, normTarget) = normalizeKey(scope, target)
        val remaining = loadAll(context, nowMs)
            .filterNot { normalizeKey(it.scope, it.target) == (normScope to normTarget) }
        persist(context, remaining)
    }

    fun clearAll(context: Context) {
        context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .remove(KEY_ENTRIES)
            .apply()
    }

    private fun loadAll(context: Context, nowMs: Long): List<LocalPendingTimeRequest> {
        val raw = context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .getString(KEY_ENTRIES, null)
            ?: return emptyList()
        val parsed: List<LocalPendingTimeRequest> = runCatching {
            gson.fromJson<List<LocalPendingTimeRequest>>(raw, listType) ?: emptyList()
        }.getOrDefault(emptyList())
        return parsed.filter { nowMs - it.createdAtEpochMs in 0..TTL_MS }
    }

    private fun persist(context: Context, entries: List<LocalPendingTimeRequest>) {
        context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_ENTRIES, gson.toJson(entries))
            .apply()
    }
}
