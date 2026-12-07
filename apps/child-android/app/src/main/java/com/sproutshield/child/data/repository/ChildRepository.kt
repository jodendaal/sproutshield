package com.sproutshield.child.data.repository

import android.content.Context
import android.util.Log
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.api.MockSproutApi
import com.sproutshield.child.data.remote.api.SproutApi
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.AlertResponse
import com.sproutshield.child.data.remote.model.AppUsageEntryDto
import com.sproutshield.child.data.remote.model.AppUsagePayloadDto
import com.sproutshield.child.data.remote.model.CheckInRequest
import com.sproutshield.child.data.remote.model.CheckInResponse
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.remote.model.DeviceTriageResponse
import com.sproutshield.child.data.remote.model.LocationRequest
import com.sproutshield.child.data.remote.model.PairRequest
import com.sproutshield.child.data.remote.model.PairResponse
import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.ProtectionStatusRequest
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.remote.model.UsageIngestResponse
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory

/**
 * Single entry point for backend communication.
 *
 * Decides whether to use the real Retrofit client or the mock backend based on
 * [SecureStorage.useMockBackend]. The base URL is also configurable in storage.
 */
class ChildRepository private constructor(context: Context) {

    private val storage = SecureStorage.getInstance(context)

    @Volatile
    private var cachedBaseUrl: String? = null

    @Volatile
    private var cachedRealApi: SproutApi? = null

    private fun getRealApi(): SproutApi {
        val currentUrl = normalizeBaseUrl(storage.baseUrl)
        val existing = cachedRealApi
        if (existing != null && cachedBaseUrl == currentUrl) {
            return existing
        }
        return synchronized(this) {
            val rechecked = cachedRealApi
            if (rechecked != null && cachedBaseUrl == currentUrl) {
                rechecked
            } else {
                createRealApi(currentUrl).also {
                    cachedBaseUrl = currentUrl
                    cachedRealApi = it
                }
            }
        }
    }

    private val api: SproutApi
        get() = if (storage.useMockBackend) MockSproutApi() else getRealApi()

    private fun authHeader(): String = "Bearer ${storage.accessToken ?: ""}"

    /**
     * Pair this device with the parent-generated pairing code.
     * On success the credentials are persisted securely.
     */
    suspend fun pair(code: String, deviceName: String): Result<PairResponse> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.pairDevice(PairRequest(code.uppercase(), deviceName))
                response.body()?.let { body ->
                    storage.savePairing(body.deviceId, body.accessToken, body.familyId)
                    Result.success(body)
                } ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "pair failed", e)
                Result.failure(e)
            }
        }

    /** Fetch the latest policy from the server and persist it for offline/boot protection. */
    suspend fun syncPolicy(): Result<PolicyResponse> = withContext(Dispatchers.IO) {
        val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
        try {
            val response = api.getPolicy(deviceId, authHeader())
            response.body()?.let { body ->
                if (!storage.useMockBackend) {
                    storage.cachedPolicyJson = com.google.gson.Gson().toJson(body)
                }
                Result.success(body)
            } ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
        } catch (e: Exception) {
            Log.e(TAG, "syncPolicy failed", e)
            Result.failure(e)
        }
    }

    /** Report the device location. */
    suspend fun postLocation(latitude: Double, longitude: Double): Result<CheckInResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = api.postLocation(deviceId, authHeader(), LocationRequest(latitude, longitude))
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postLocation failed", e)
                Result.failure(e)
            }
        }

    /** Tell the server this device is alive and optionally attach protection telemetry. */
    suspend fun checkIn(protectionStatus: ProtectionStatusRequest? = null): Result<CheckInResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = if (protectionStatus != null) {
                    api.checkInWithStatus(deviceId, authHeader(), CheckInRequest(protectionStatus))
                } else {
                    api.checkIn(deviceId, authHeader())
                }
                response.body()?.let {
                    storage.lastCheckedInVersion = currentVersionStamp()
                    Result.success(it)
                } ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "checkIn failed", e)
                Result.failure(e)
            }
        }

    /** Send an alert to the parent dashboard. */
    suspend fun sendAlert(request: AlertRequest): Result<AlertResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = api.postAlert(deviceId, authHeader(), request)
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "sendAlert failed", e)
                Result.failure(e)
            }
        }

    /** Send ephemeral screen text to the server LLM triage endpoint (when enabled by policy). */
    suspend fun postTriage(request: DeviceTriageRequest): Result<DeviceTriageResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = api.postTriage(deviceId, authHeader(), request)
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postTriage failed", e)
                Result.failure(e)
            }
        }

    /** Upload app usage sessions to the parent dashboard. */
    suspend fun postUsage(entries: List<AppUsageEntryDto>): Result<UsageIngestResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            if (entries.isEmpty()) return@withContext Result.success(UsageIngestResponse(received = true, count = 0))
            try {
                val response = api.postUsage(deviceId, authHeader(), AppUsagePayloadDto(entries))
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postUsage failed", e)
                Result.failure(e)
            }
        }

    /** Check if a newer Android APK release is available. */
    suspend fun getLatestUpdate(): Result<UpdateManifestDto> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.getLatestUpdate("android", BuildConfig.VERSION_NAME)
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "getLatestUpdate failed", e)
                Result.failure(e)
            }
        }

    /** Convenience helper to report a simple alert without building a request object. */
    suspend fun reportAlert(category: String, severity: String, summary: String, details: String? = null) =
        sendAlert(AlertRequest(category, severity, summary, details))

    companion object {
        private const val TAG = "ChildRepository"

        @Volatile
        private var instance: ChildRepository? = null

        fun getInstance(context: Context): ChildRepository {
            return instance ?: synchronized(this) {
                instance ?: ChildRepository(context.applicationContext).also { instance = it }
            }
        }

        fun currentVersionStamp(
            versionName: String = BuildConfig.VERSION_NAME,
            versionCode: Int = BuildConfig.VERSION_CODE
        ): String = "$versionName#$versionCode"

        fun normalizeBaseUrl(rawUrl: String): String {
            var cleaned = rawUrl.trim().trimEnd('/')
            if (cleaned.isEmpty()) {
                cleaned = BuildConfig.DEFAULT_BASE_URL
            }
            if (!cleaned.startsWith("http://", ignoreCase = true) &&
                !cleaned.startsWith("https://", ignoreCase = true)
            ) {
                cleaned = "http://$cleaned"
            }
            return cleaned
        }

        internal fun versionHeaderInterceptor(): okhttp3.Interceptor = okhttp3.Interceptor { chain ->
            val req = chain.request().newBuilder()
                .header("X-SproutShield-Version", BuildConfig.VERSION_NAME)
                .build()
            chain.proceed(req)
        }

        /**
         * Build a new Retrofit instance pointing at [baseUrl].
         * Visible for tests that want to point at a local MockWebServer.
         */
        fun createRealApi(baseUrl: String): SproutApi {
            val normalized = normalizeBaseUrl(baseUrl)
            val logging = HttpLoggingInterceptor().apply {
                level = if (BuildConfig.DEBUG) {
                    HttpLoggingInterceptor.Level.BODY
                } else {
                    HttpLoggingInterceptor.Level.NONE
                }
            }
            val client = OkHttpClient.Builder()
                .addInterceptor(versionHeaderInterceptor())
                .addInterceptor(logging)
                .build()

            return Retrofit.Builder()
                .baseUrl("$normalized${BuildConfig.API_PATH}/")
                .client(client)
                .addConverterFactory(GsonConverterFactory.create())
                .build()
                .create(SproutApi::class.java)
        }
    }
}

/** Thrown when an API call is made before the device has been paired. */
class NotPairedException : Exception("Device is not paired")

/** Generic backend failure with HTTP status and optional body. */
class ApiException(val statusCode: Int, val errorBody: String?) :
    Exception("API error $statusCode: $errorBody")
