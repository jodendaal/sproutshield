package com.sproutshield.child.data.repository

import android.content.Context
import android.util.Log
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.local.AndroidKeyStoreDeviceSigner
import com.sproutshield.child.data.local.DeviceKeySigner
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
import com.sproutshield.child.data.remote.model.LocationBatchRequest
import com.sproutshield.child.data.remote.model.LocationBatchResponse
import com.sproutshield.child.data.remote.model.LocationCheckInRequest
import com.sproutshield.child.data.remote.model.LocationCheckInResponse
import com.sproutshield.child.data.remote.model.LocationHistoryResponseDto
import com.sproutshield.child.data.remote.model.LocationRequest
import com.sproutshield.child.data.remote.model.PairRequest
import com.sproutshield.child.data.remote.model.PairResponse
import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.ProtectionStatusRequest
import com.sproutshield.child.data.remote.model.RefreshTokenRequest
import com.sproutshield.child.data.remote.model.TimeRequestCreateDto
import com.sproutshield.child.data.remote.model.TimeRequestDto
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.remote.model.UsageIngestResponse
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.concurrent.TimeUnit

/**
 * Single entry point for backend communication.
 *
 * Decides whether to use the real Retrofit client or the mock backend based on
 * [SecureStorage.useMockBackend]. The base URL is also configurable in storage.
 */
class ChildRepository private constructor(context: Context) {

    private val storage = SecureStorage.getInstance(context)
    private val keySigner: DeviceKeySigner = AndroidKeyStoreDeviceSigner()
    private val refreshLock = Any()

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
                createRealApi(currentUrl, keySigner).also {
                    cachedBaseUrl = currentUrl
                    cachedRealApi = it
                }
            }
        }
    }

    private val api: SproutApi
        get() = if (storage.useMockBackend) MockSproutApi() else getRealApi()

    private fun authHeader(): String = "Bearer ${storage.accessToken ?: ""}"

    private suspend fun refreshTokens(): Boolean {
        val deviceId = storage.deviceId ?: return false
        val currentRefresh = storage.refreshToken ?: return false
        if (storage.useMockBackend) return false

        val proofPath = "${BuildConfig.API_PATH}/devices/$deviceId/token/refresh"
        val proof = keySigner.signProof("POST", proofPath, currentRefresh)
        val response = api.refreshToken(deviceId, proof, RefreshTokenRequest(currentRefresh))
        val body = response.body()
        if (response.isSuccessful && body != null) {
            storage.updateTokens(body.accessToken, body.refreshToken)
            return true
        }
        if (response.code() == 401) {
            Log.w(TAG, "Device refresh rejected with 401; clearing local tokens for re-pairing")
            storage.accessToken = null
            storage.refreshToken = null
        }
        return false
    }

    private suspend fun <T> executeWithRefresh(call: suspend () -> Response<T>): Response<T> {
        val first = call()
        if (first.code() != 401 || storage.useMockBackend || storage.refreshToken.isNullOrBlank()) {
            return first
        }
        val tokenBefore = storage.accessToken
        val refreshed = synchronized(refreshLock) {
            // Another coroutine may have already rotated the token while we waited
            if (storage.accessToken != null && storage.accessToken != tokenBefore) {
                true
            } else {
                kotlinx.coroutines.runBlocking { refreshTokens() }
            }
        }
        return if (refreshed) call() else first
    }

    /**
     * Pair this device with the parent-generated pairing code.
     * On success the credentials are persisted securely.
     */
    suspend fun pair(code: String, deviceName: String): Result<PairResponse> =
        withContext(Dispatchers.IO) {
            try {
                val publicKey = if (storage.useMockBackend) "" else keySigner.ensurePublicKeyBase64()
                val response = api.pairDevice(PairRequest(code.uppercase(), deviceName, publicKey))
                response.body()?.let { body ->
                    storage.savePairing(
                        deviceId = body.deviceId,
                        accessToken = body.accessToken,
                        familyId = body.familyId,
                        refreshToken = body.refreshToken.ifBlank { null }
                    )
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
            val response = executeWithRefresh { api.getPolicy(deviceId, authHeader()) }
            response.body()?.let { body ->
                if (!storage.useMockBackend) {
                    storage.cachedPolicyJson = com.google.gson.Gson().toJson(body)
                    response.headers()["ETag"]?.let { storage.cachedPolicyEtag = it }
                }
                Result.success(body)
            } ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
        } catch (e: Exception) {
            Log.e(TAG, "syncPolicy failed", e)
            Result.failure(e)
        }
    }

    /**
     * Fetch the latest policy only if the server's ETag differs from the cached one.
     * Returns `Result.success(null)` when the server responds with `304 Not Modified`.
     */
    suspend fun syncPolicyIfChanged(): Result<PolicyResponse?> = withContext(Dispatchers.IO) {
        val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
        try {
            val ifNoneMatch = if (!storage.cachedPolicyJson.isNullOrEmpty()) storage.cachedPolicyEtag else null
            val response = executeWithRefresh { api.getPolicy(deviceId, authHeader(), ifNoneMatch) }
            if (response.code() == 304) {
                response.headers()["ETag"]?.let { storage.cachedPolicyEtag = it }
                return@withContext Result.success(null)
            }
            response.body()?.let { body ->
                if (!storage.useMockBackend) {
                    storage.cachedPolicyJson = com.google.gson.Gson().toJson(body)
                    response.headers()["ETag"]?.let { storage.cachedPolicyEtag = it }
                }
                Result.success(body)
            } ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
        } catch (e: Exception) {
            Log.e(TAG, "syncPolicyIfChanged failed", e)
            Result.failure(e)
        }
    }

    /** Report the device location. */
    suspend fun postLocation(
        latitude: Double,
        longitude: Double,
        accuracyMeters: Float? = null,
        source: String? = null,
        precision: String? = null,
        recordedAt: String? = null
    ): Result<CheckInResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    api.postLocation(
                        deviceId,
                        authHeader(),
                        LocationRequest(
                            latitude = latitude,
                            longitude = longitude,
                            accuracyMeters = accuracyMeters,
                            source = source,
                            precision = precision,
                            recordedAt = recordedAt
                        )
                    )
                }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postLocation failed", e)
                Result.failure(e)
            }
        }

    /** Upload a batch of queued historical location fixes. */
    suspend fun postLocationBatch(
        points: List<LocationRequest>
    ): Result<LocationBatchResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    api.postLocationBatch(
                        deviceId,
                        authHeader(),
                        LocationBatchRequest(points = points)
                    )
                }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postLocationBatch failed", e)
                Result.failure(e)
            }
        }

    /** Fetch live family locations for opted-in members and self. */
    suspend fun getFamilyLiveLocations(): Result<com.sproutshield.child.data.remote.model.FamilyLiveLocationsResponseDto> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    api.getFamilyLiveLocations(
                        deviceId = deviceId,
                        authHeader = authHeader()
                    )
                }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "getFamilyLiveLocations failed", e)
                Result.failure(e)
            }
        }

    /** Fetch location history scoped to the current person's devices (and opted-in family members). */
    suspend fun getLocationHistory(
        fromDate: String? = null,
        toDate: String? = null,
        targetDeviceId: String? = null,
        precision: String = "all",
        includeGeoip: Boolean = false,
        includeFamily: Boolean = false
    ): Result<LocationHistoryResponseDto> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    api.getLocationHistory(
                        deviceId = deviceId,
                        authHeader = authHeader(),
                        fromDate = fromDate,
                        toDate = toDate,
                        targetDeviceId = targetDeviceId,
                        precision = precision,
                        includeGeoip = includeGeoip,
                        includeFamily = includeFamily
                    )
                }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "getLocationHistory failed", e)
                Result.failure(e)
            }
        }

    /** Send a manual 1-tap family check-in with optional GPS coordinates and note. */
    suspend fun postLocationCheckIn(
        latitude: Double?,
        longitude: Double?,
        note: String?,
        accuracyMeters: Float? = null,
        source: String? = null,
        precision: String? = null
    ): Result<LocationCheckInResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    api.postLocationCheckIn(
                        deviceId,
                        authHeader(),
                        LocationCheckInRequest(
                            latitude = latitude,
                            longitude = longitude,
                            note = note,
                            accuracyMeters = accuracyMeters,
                            source = source,
                            precision = precision
                        )
                    )
                }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postLocationCheckIn failed", e)
                Result.failure(e)
            }
        }

    /** Submit a child request for extra screen time (strictly user-initiated, zero background polling). */
    suspend fun requestMoreTime(
        requestedMinutes: Int,
        scope: String = "device",
        target: String? = null,
        reason: String? = null
    ): Result<TimeRequestDto> = withContext(Dispatchers.IO) {
        val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
        try {
            val response = executeWithRefresh {
                api.postTimeRequest(
                    deviceId = deviceId,
                    authHeader = authHeader(),
                    request = TimeRequestCreateDto(
                        scope = scope,
                        target = target,
                        requestedMinutes = requestedMinutes,
                        reason = reason?.trim()?.takeIf { it.isNotEmpty() }
                    )
                )
            }
            response.body()?.let { Result.success(it) }
                ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
        } catch (e: Exception) {
            Log.e(TAG, "requestMoreTime failed", e)
            Result.failure(e)
        }
    }

    /** Fetch recent time requests on demand so the child can check approval status. */
    suspend fun getRecentTimeRequests(): Result<List<TimeRequestDto>> = withContext(Dispatchers.IO) {
        val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
        try {
            val response = executeWithRefresh {
                api.getRecentTimeRequests(deviceId = deviceId, authHeader = authHeader())
            }
            response.body()?.let { Result.success(it) }
                ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
        } catch (e: Exception) {
            Log.e(TAG, "getRecentTimeRequests failed", e)
            Result.failure(e)
        }
    }

    /** Tell the server this device is alive and optionally attach protection telemetry. */
    suspend fun checkIn(protectionStatus: ProtectionStatusRequest? = null): Result<CheckInResponse> =
        withContext(Dispatchers.IO) {
            val deviceId = storage.deviceId ?: return@withContext Result.failure(NotPairedException())
            try {
                val response = executeWithRefresh {
                    if (protectionStatus != null) {
                        api.checkInWithStatus(deviceId, authHeader(), CheckInRequest(protectionStatus))
                    } else {
                        api.checkIn(deviceId, authHeader())
                    }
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
                val response = executeWithRefresh { api.postAlert(deviceId, authHeader(), request) }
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
                val response = executeWithRefresh { api.postTriage(deviceId, authHeader(), request) }
                val body = response.body()
                if (body != null) {
                    Result.success(body)
                } else {
                    val errBody = response.errorBody()?.string()
                    Log.w(TAG, "postTriage HTTP ${response.code()}: $errBody")
                    Result.failure(ApiException(response.code(), errBody))
                }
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
                val response = executeWithRefresh { api.postUsage(deviceId, authHeader(), AppUsagePayloadDto(entries)) }
                response.body()?.let { Result.success(it) }
                    ?: Result.failure(ApiException(response.code(), response.errorBody()?.string()))
            } catch (e: Exception) {
                Log.e(TAG, "postUsage failed", e)
                Result.failure(e)
            }
        }

    /** Check if a newer Android APK release is available. */
    suspend fun getLatestUpdate(forceRefresh: Boolean = false): Result<UpdateManifestDto> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.getLatestUpdate("android", BuildConfig.VERSION_NAME, forceRefresh)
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

        internal fun proofHeaderInterceptor(keySigner: DeviceKeySigner): okhttp3.Interceptor = okhttp3.Interceptor { chain ->
            val original = chain.request()
            val auth = original.header("Authorization")
            if (auth != null && auth.startsWith("Bearer ", ignoreCase = true) && original.header("X-Device-Proof") == null) {
                val token = auth.substring(7).trim()
                if (token.isNotEmpty()) {
                    val proof = keySigner.signProof(original.method, original.url.encodedPath, token)
                    val signedReq = original.newBuilder()
                        .header("X-Device-Proof", proof)
                        .build()
                    return@Interceptor chain.proceed(signedReq)
                }
            }
            chain.proceed(original)
        }

        /**
         * Build a new Retrofit instance pointing at [baseUrl].
         * Visible for tests that want to point at a local MockWebServer.
         */
        fun createRealApi(baseUrl: String, keySigner: DeviceKeySigner? = null): SproutApi {
            val normalized = normalizeBaseUrl(baseUrl)
            val logging = HttpLoggingInterceptor().apply {
                redactHeader("Authorization")
                redactHeader("X-Device-Proof")
                level = if (BuildConfig.DEBUG) {
                    HttpLoggingInterceptor.Level.BASIC
                } else {
                    HttpLoggingInterceptor.Level.NONE
                }
            }
            val client = OkHttpClient.Builder()
                .connectTimeout(15, TimeUnit.SECONDS)
                .writeTimeout(20, TimeUnit.SECONDS)
                .readTimeout(45, TimeUnit.SECONDS)
                .callTimeout(55, TimeUnit.SECONDS)
                .addInterceptor(versionHeaderInterceptor())
                .apply {
                    if (keySigner != null) {
                        addInterceptor(proofHeaderInterceptor(keySigner))
                    }
                }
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
