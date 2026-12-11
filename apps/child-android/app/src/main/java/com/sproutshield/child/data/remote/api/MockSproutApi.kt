package com.sproutshield.child.data.remote.api

import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.AlertResponse
import com.sproutshield.child.data.remote.model.AppUsagePayloadDto
import com.sproutshield.child.data.remote.model.CheckInRequest
import com.sproutshield.child.data.remote.model.CheckInResponse
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.remote.model.DeviceTriageResponse
import com.sproutshield.child.data.remote.model.FamilyLiveLocationsResponseDto
import com.sproutshield.child.data.remote.model.LocationBatchRequest
import com.sproutshield.child.data.remote.model.LocationBatchResponse
import com.sproutshield.child.data.remote.model.LocationCheckInRequest
import com.sproutshield.child.data.remote.model.LocationCheckInResponse
import com.sproutshield.child.data.remote.model.LocationHistoryResponseDto
import com.sproutshield.child.data.remote.model.LocationRequest
import com.sproutshield.child.data.remote.model.PairRequest
import com.sproutshield.child.data.remote.model.PairResponse
import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.PolicyRuleDto
import com.sproutshield.child.data.remote.model.RefreshTokenRequest
import com.sproutshield.child.data.remote.model.RefreshTokenResponse
import com.sproutshield.child.data.remote.model.TimeRequestCreateDto
import com.sproutshield.child.data.remote.model.TimeRequestDto
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.remote.model.UsageIngestResponse
import retrofit2.Response
import java.util.UUID
import java.util.concurrent.atomic.AtomicInteger

/**
 * In-memory implementation of [SproutApi] for integration testing and demos.
 *
 * Does not require a running backend. It accepts any 6-character pairing code,
 * returns a deterministic device identity and a sample blocking policy.
 */
class MockSproutApi : SproutApi {

    private val alertCounter = AtomicInteger(0)

    override suspend fun pairDevice(request: PairRequest): Response<PairResponse> {
        return if (request.pairingCode.length >= 6) {
            Response.success(
                PairResponse(
                    deviceId = UUID.nameUUIDFromBytes(request.pairingCode.toByteArray()).toString(),
                    accessToken = "mock-token-${request.pairingCode}",
                    refreshToken = "mock-refresh-${request.pairingCode}",
                    expiresIn = 3600,
                    familyId = "mock-family-id"
                )
            )
        } else {
            Response.error(404, okhttp3.ResponseBody.create(null, "Invalid pairing code"))
        }
    }

    override suspend fun refreshToken(
        deviceId: String,
        deviceProof: String,
        request: RefreshTokenRequest
    ): Response<RefreshTokenResponse> {
        return Response.success(
            RefreshTokenResponse(
                accessToken = "mock-token-refreshed",
                refreshToken = "mock-refresh-refreshed",
                expiresIn = 3600
            )
        )
    }

    override suspend fun getPolicy(
        deviceId: String,
        authHeader: String,
        ifNoneMatch: String?
    ): Response<PolicyResponse> {
        val samplePolicy = PolicyResponse(
            version = 2,
            rules = listOf(
                PolicyRuleDto(
                    type = "app",
                    action = "block",
                    target = "com.example.game",
                    details = mapOf("reason" to "blocked by parent")
                )
            ),
            appRules = listOf(
                mapOf(
                    "type" to "app",
                    "action" to "block",
                    "target" to "com.example.game"
                )
            ),
            webRules = emptyList(),
            timeRules = emptyList(),
            locationRules = emptyList()
        )
        return Response.success(samplePolicy)
    }

    override suspend fun getFamilyLiveLocations(
        deviceId: String,
        authHeader: String
    ): Response<FamilyLiveLocationsResponseDto> {
        return Response.success(
            FamilyLiveLocationsResponseDto(
                members = emptyList(),
                places = emptyList()
            )
        )
    }

    override suspend fun getLocationHistory(
        deviceId: String,
        authHeader: String,
        fromDate: String?,
        toDate: String?,
        targetDeviceId: String?,
        precision: String,
        includeGeoip: Boolean,
        includeFamily: Boolean
    ): Response<LocationHistoryResponseDto> {
        return Response.success(
            LocationHistoryResponseDto(
                retentionDays = null,
                fromDate = fromDate ?: "",
                toDate = toDate ?: "",
                devices = emptyList(),
                places = emptyList()
            )
        )
    }

    override suspend fun postLocation(
        deviceId: String,
        authHeader: String,
        request: LocationRequest
    ): Response<CheckInResponse> {
        return Response.success(CheckInResponse(received = true))
    }

    override suspend fun postLocationBatch(
        deviceId: String,
        authHeader: String,
        request: LocationBatchRequest
    ): Response<LocationBatchResponse> {
        return Response.success(
            LocationBatchResponse(received = true, accepted = request.points.size, skipped = 0)
        )
    }

    override suspend fun postLocationCheckIn(
        deviceId: String,
        authHeader: String,
        request: LocationCheckInRequest
    ): Response<LocationCheckInResponse> {
        val note = request.note?.trim()?.takeIf { it.isNotEmpty() }
        val summary = if (note != null) "Mock Device checked in: $note" else "Mock Device sent a location check-in"
        return Response.success(
            LocationCheckInResponse(
                received = true,
                alertId = "mock-checkin-${alertCounter.incrementAndGet()}",
                matchedPlace = null,
                summary = summary
            )
        )
    }

    override suspend fun postTimeRequest(
        deviceId: String,
        authHeader: String,
        request: TimeRequestCreateDto
    ): Response<TimeRequestDto> = Response.success(
        TimeRequestDto(
            id = "mock-time-req-${alertCounter.incrementAndGet()}",
            deviceId = deviceId,
            scope = request.scope,
            target = request.target,
            requestedMinutes = request.requestedMinutes,
            reason = request.reason,
            status = "pending"
        )
    )

    override suspend fun getRecentTimeRequests(
        deviceId: String,
        authHeader: String
    ): Response<List<TimeRequestDto>> = Response.success(emptyList())

    override suspend fun checkIn(
        deviceId: String,
        authHeader: String
    ): Response<CheckInResponse> {
        return Response.success(CheckInResponse(received = true))
    }

    override suspend fun checkInWithStatus(
        deviceId: String,
        authHeader: String,
        request: CheckInRequest
    ): Response<CheckInResponse> {
        return Response.success(CheckInResponse(received = true))
    }

    override suspend fun postAlert(
        deviceId: String,
        authHeader: String,
        request: AlertRequest
    ): Response<AlertResponse> {
        return Response.success(
            AlertResponse(
                id = "mock-alert-${alertCounter.incrementAndGet()}",
                received = true
            )
        )
    }

    override suspend fun postTriage(
        deviceId: String,
        authHeader: String,
        request: DeviceTriageRequest
    ): Response<DeviceTriageResponse> {
        return Response.success(
            DeviceTriageResponse(
                triaged = true,
                alertCreated = true,
                suppressed = false,
                alertId = "mock-triage-${alertCounter.incrementAndGet()}",
                category = request.localCategory ?: "other",
                severity = request.localSeverity ?: "review",
                confidence = request.localConfidence ?: 0.8f
            )
        )
    }

    override suspend fun postUsage(
        deviceId: String,
        authHeader: String,
        request: AppUsagePayloadDto
    ): Response<UsageIngestResponse> {
        return Response.success(UsageIngestResponse(received = true, count = request.entries.size))
    }

    override suspend fun getLatestUpdate(
        platform: String,
        currentVersion: String,
        refresh: Boolean
    ): Response<UpdateManifestDto> {
        return Response.success(
            UpdateManifestDto(
                platform = platform,
                latestVersion = currentVersion,
                minSupportedVersion = currentVersion,
                currentVersion = currentVersion,
                updateAvailable = false,
                required = false
            )
        )
    }
}
