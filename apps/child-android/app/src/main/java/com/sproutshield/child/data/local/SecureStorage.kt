package com.sproutshield.child.data.local

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.sproutshield.child.BuildConfig
import java.security.MessageDigest

/**
 * Encrypted key-value storage for device credentials.
 *
 * Persists the pairing response (device id, access token, family id) using
 * AndroidX Security so the token is not recoverable from an unrooted device.
 */
class SecureStorage(context: Context) {

    private val prefs: SharedPreferences = try {
        EncryptedSharedPreferences.create(
            context,
            PREFS_FILE_NAME,
            getMasterKey(context),
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    } catch (e: Exception) {
        // If encryption keys were corrupted (e.g. restore on another device),
        // delete and recreate so the app can be paired again instead of crashing.
        context.getSharedPreferences(PREFS_FILE_NAME, Context.MODE_PRIVATE)
            .edit()
            .clear()
            .apply()
        EncryptedSharedPreferences.create(
            context,
            PREFS_FILE_NAME,
            getMasterKey(context),
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    private fun getMasterKey(context: Context): MasterKey =
        MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()

    /** True if this device has already been paired. */
    val isPaired: Boolean
        get() = deviceId != null && accessToken != null

    var deviceId: String?
        get() = prefs.getString(KEY_DEVICE_ID, null)
        set(value) = prefs.edit().putString(KEY_DEVICE_ID, value).apply()

    var accessToken: String?
        get() = prefs.getString(KEY_ACCESS_TOKEN, null)
        set(value) = prefs.edit().putString(KEY_ACCESS_TOKEN, value).apply()

    var refreshToken: String?
        get() = prefs.getString(KEY_REFRESH_TOKEN, null)
        set(value) = prefs.edit().putString(KEY_REFRESH_TOKEN, value).apply()

    var familyId: String?
        get() = prefs.getString(KEY_FAMILY_ID, null)
        set(value) = prefs.edit().putString(KEY_FAMILY_ID, value).apply()

    var baseUrl: String
        get() = prefs.getString(KEY_BASE_URL, BuildConfig.DEFAULT_BASE_URL) ?: BuildConfig.DEFAULT_BASE_URL
        set(value) = prefs.edit().putString(KEY_BASE_URL, value).apply()

    var useMockBackend: Boolean
        get() = prefs.getBoolean(KEY_USE_MOCK, false)
        set(value) = prefs.edit().putBoolean(KEY_USE_MOCK, value).apply()

    var lastCheckedInVersion: String?
        get() = prefs.getString(KEY_LAST_CHECKED_IN_VERSION, null)
        set(value) {
            prefs.edit().putString(KEY_LAST_CHECKED_IN_VERSION, value).commit()
        }

    var cachedPolicyJson: String?
        get() = prefs.getString(KEY_CACHED_POLICY_JSON, null)
        set(value) = prefs.edit().putString(KEY_CACHED_POLICY_JSON, value).apply()

    var cachedPolicyEtag: String?
        get() = prefs.getString(KEY_CACHED_POLICY_ETAG, null)
        set(value) = prefs.edit().putString(KEY_CACHED_POLICY_ETAG, value).apply()

    val hasParentPin: Boolean
        get() = !prefs.getString(KEY_PARENT_PIN_HASH, null).isNullOrEmpty()

    internal var feedbackEnabled: Boolean
        get() = prefs.getBoolean("interactive_feedback", false)
        set(value) = prefs.edit().putBoolean("interactive_feedback", value).apply()

    internal var llmAutoFeedbackEnabled: Boolean
        get() = prefs.getBoolean("llm_auto_feedback", false)
        set(value) = prefs.edit().putBoolean("llm_auto_feedback", value).apply()

    internal var feedbackEntries: List<AlertFeedback>
        get() = prefs.getString("alert_feedback", null)?.let {
            AlertFeedback.gson.fromJson(it, Array<AlertFeedback>::class.java).toList()
        } ?: emptyList()
        set(value) = prefs.edit().putString("alert_feedback", AlertFeedback.gson.toJson(value)).apply()

    fun setParentPin(pin: String) {
        prefs.edit().putString(KEY_PARENT_PIN_HASH, hashPin(pin)).apply()
    }

    fun verifyParentPin(pin: String): Boolean {
        val stored = prefs.getString(KEY_PARENT_PIN_HASH, null) ?: return true
        return stored == hashPin(pin)
    }

    fun clearParentPin() {
        prefs.edit().remove(KEY_PARENT_PIN_HASH).apply()
    }

    private fun hashPin(pin: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest("sproutshield-pin:$pin".toByteArray())
        return digest.joinToString("") { "%02x".format(it) }
    }

    /** Store the result of a successful /devices/pair call synchronously. */
    fun savePairing(
        deviceId: String,
        accessToken: String,
        familyId: String,
        refreshToken: String? = null
    ) {
        prefs.edit()
            .putString(KEY_DEVICE_ID, deviceId)
            .putString(KEY_ACCESS_TOKEN, accessToken)
            .putString(KEY_FAMILY_ID, familyId)
            .apply {
                if (refreshToken != null) {
                    putString(KEY_REFRESH_TOKEN, refreshToken)
                } else {
                    remove(KEY_REFRESH_TOKEN)
                }
            }
            .commit()
    }

    /** Atomically persist rotated access and refresh tokens. */
    fun updateTokens(accessToken: String, refreshToken: String) {
        prefs.edit()
            .putString(KEY_ACCESS_TOKEN, accessToken)
            .putString(KEY_REFRESH_TOKEN, refreshToken)
            .commit()
    }

    /** Wipe stored credentials, e.g. when the user signs out. */
    fun clear() {
        prefs.edit().clear().apply()
    }

    companion object {
        private const val PREFS_FILE_NAME = "sprout_secure_prefs"
        private const val KEY_DEVICE_ID = "device_id"
        private const val KEY_ACCESS_TOKEN = "access_token"
        private const val KEY_REFRESH_TOKEN = "refresh_token"
        private const val KEY_FAMILY_ID = "family_id"
        private const val KEY_BASE_URL = "base_url"
        private const val KEY_USE_MOCK = "use_mock_backend"
        private const val KEY_LAST_CHECKED_IN_VERSION = "last_checked_in_version"
        private const val KEY_CACHED_POLICY_JSON = "cached_policy_json"
        private const val KEY_CACHED_POLICY_ETAG = "cached_policy_etag"
        private const val KEY_PARENT_PIN_HASH = "parent_pin_hash"

        @Volatile
        private var instance: SecureStorage? = null

        fun getInstance(context: Context): SecureStorage {
            return instance ?: synchronized(this) {
                instance ?: SecureStorage(context.applicationContext).also { instance = it }
            }
        }
    }
}
