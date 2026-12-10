package com.sproutshield.child.service

import android.content.Context
import android.util.Log
import com.google.gson.Gson
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.model.Policy
import com.sproutshield.child.data.model.toPolicy
import com.sproutshield.child.data.remote.model.PolicyResponse
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Thread-safe in-memory cache of the most recently synced policy, backed by
 * persistent encrypted storage so reboots and offline startups never fail open.
 */
object PolicyCache {

    private const val TAG = "PolicyCache"
    private val gson = Gson()
    private val _policy = MutableStateFlow(Policy(version = 0))

    /** Emits the latest known policy. Observers load persisted policy when available. */
    val policy: StateFlow<Policy> = _policy.asStateFlow()

    /** Replace the cached policy in memory. */
    fun update(policy: Policy) {
        _policy.value = policy
    }

    /** Load persisted policy from encrypted storage if memory still holds version 0. */
    fun ensureLoaded(context: Context): Policy {
        val currentPolicy = _policy.value
        if (currentPolicy.version > 0) return currentPolicy

        val json = SecureStorage.getInstance(context).cachedPolicyJson ?: return currentPolicy
        return try {
            val dto = gson.fromJson(json, PolicyResponse::class.java)
            val restored = dto?.toPolicy() ?: return currentPolicy
            _policy.value = restored
            restored
        } catch (e: Exception) {
            Log.w(TAG, "Failed to restore persisted policy", e)
            currentPolicy
        }
    }

    /** Persist a freshly synced policy JSON snapshot and update listeners. */
    fun persistAndUpdate(context: Context, response: PolicyResponse): Policy {
        val policy = response.toPolicy()
        if (policy == _policy.value) {
            return _policy.value
        }
        try {
            SecureStorage.getInstance(context).cachedPolicyJson = gson.toJson(response)
        } catch (e: Exception) {
            Log.w(TAG, "Failed to persist policy snapshot", e)
        }
        _policy.value = policy
        runCatching { GeofenceManager.syncGeofences(context, policy.locationRules) }
        runCatching { BackgroundLocationManager.syncRegistration(context, policy.locationSettings.highDetailTrail) }
        return policy
    }

    /** Clear in-memory cached policy (e.g. on sign out). */
    fun reset() {
        _policy.value = Policy(version = 0)
    }

    /** Convenience accessor for code that does not need a Flow. */
    fun current(): Policy = _policy.value
}
