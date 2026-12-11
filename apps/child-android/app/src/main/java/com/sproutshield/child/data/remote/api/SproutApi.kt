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
import com.sproutshield.child.data.remote.model.RefreshTokenRequest
import com.sproutshield.child.data.remote.model.RefreshTokenResponse
import com.sproutshield.child.data.remote.model.TimeRequestCreateDto
import com.sproutshield.child.data.remote.model.TimeRequestDto
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.remote.model.UsageIngestResponse
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

/**
 * Retrofit service definition for the SproutShield child device API.
 */
interface SproutApi {

    @POST("devices/pair")
    suspend fun pairDevice(@Body request: PairRequest): Response<PairResponse>

    @POST("devices/{device_id}/token/refresh")
    suspend fun refreshToken(
        @Path("device_id") deviceId: String,
        @Header("X-Device-Proof") deviceProof: String,
        @Body request: RefreshTokenRequest
    ): Response<RefreshTokenResponse>

    @GET("devices/{device_id}/policy")
    suspend fun getPolicy(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Header("If-None-Match") ifNoneMatch: String? = null
    ): Response<PolicyResponse>

    @GET("devices/{device_id}/location/family")
    suspend fun getFamilyLiveLocations(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String
    ): Response<FamilyLiveLocationsResponseDto>

    @GET("devices/{device_id}/location/history")
    suspend fun getLocationHistory(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Query("from_date") fromDate: String? = null,
        @Query("to_date") toDate: String? = null,
        @Query("target_device_id") targetDeviceId: String? = null,
        @Query("precision") precision: String = "all",
        @Query("include_geoip") includeGeoip: Boolean = false,
        @Query("include_family") includeFamily: Boolean = false
    ): Response<LocationHistoryResponseDto>

    @POST("devices/{device_id}/location")
    suspend fun postLocation(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: LocationRequest
    ): Response<CheckInResponse>

    @POST("devices/{device_id}/locations/batch")
    suspend fun postLocationBatch(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: LocationBatchRequest
    ): Response<LocationBatchResponse>

    @POST("devices/{device_id}/location/check-in")
    suspend fun postLocationCheckIn(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: LocationCheckInRequest
    ): Response<LocationCheckInResponse>

    @POST("devices/{device_id}/time-requests")
    suspend fun postTimeRequest(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: TimeRequestCreateDto
    ): Response<TimeRequestDto>

    @GET("devices/{device_id}/time-requests/recent")
    suspend fun getRecentTimeRequests(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String
    ): Response<List<TimeRequestDto>>

    @POST("devices/{device_id}/check-in")
    suspend fun checkIn(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String
    ): Response<CheckInResponse>

    @POST("devices/{device_id}/check-in")
    suspend fun checkInWithStatus(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: CheckInRequest
    ): Response<CheckInResponse>

    @POST("devices/{device_id}/alerts")
    suspend fun postAlert(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: AlertRequest
    ): Response<AlertResponse>

    @POST("devices/{device_id}/triage")
    suspend fun postTriage(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: DeviceTriageRequest
    ): Response<DeviceTriageResponse>

    @POST("devices/{device_id}/usage")
    suspend fun postUsage(
        @Path("device_id") deviceId: String,
        @Header("Authorization") authHeader: String,
        @Body request: AppUsagePayloadDto
    ): Response<UsageIngestResponse>

    @GET("updates/latest")
    suspend fun getLatestUpdate(
        @Query("platform") platform: String,
        @Query("current_version") currentVersion: String,
        @Query("refresh") refresh: Boolean = false
    ): Response<UpdateManifestDto>
}
