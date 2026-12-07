package com.sproutshield.child.data.remote

import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.remote.api.SproutApi
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.LocationRequest
import com.sproutshield.child.data.remote.model.PairRequest
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory

class SproutApiTest {

    private lateinit var server: MockWebServer
    private lateinit var api: SproutApi

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        api = Retrofit.Builder()
            .baseUrl(server.url("/api/v1/"))
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(SproutApi::class.java)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `pairDevice posts correct fields and parses response`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                        "device_id": "dev-123",
                        "access_token": "token-abc",
                        "family_id": "fam-456"
                    }
                    """.trimIndent()
                )
        )

        val response = api.pairDevice(PairRequest("ABCDEFGH", "Kid phone", "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE"))

        assertTrue(response.isSuccessful)
        val body = response.body()
        assertNotNull(body)
        assertEquals("dev-123", body?.deviceId)
        assertEquals("token-abc", body?.accessToken)
        assertEquals("fam-456", body?.familyId)

        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/api/v1/devices/pair", request.path)
        val rawBody = request.body.readUtf8()
        assertTrue(rawBody.contains("\"pairing_code\":\"ABCDEFGH\""))
        assertTrue(rawBody.contains("\"public_key\":\"MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE\""))
    }

    @Test
    fun `getPolicy includes bearer token and parses rules`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(
                    """
                    {
                        "version": 3,
                        "rules": [
                            {"type": "app", "action": "block", "target": "com.example.game"}
                        ],
                        "app_rules": [],
                        "web_rules": [],
                        "time_rules": [],
                        "location_rules": []
                    }
                    """.trimIndent()
                )
        )

        val response = api.getPolicy("dev-123", "Bearer token-abc")

        assertTrue(response.isSuccessful)
        val body = response.body()
        assertNotNull(body)
        assertEquals(3, body?.version)
        assertEquals(1, body?.rules?.size)
        assertEquals("app", body?.rules?.get(0)?.type)

        val request = server.takeRequest()
        assertEquals("GET", request.method)
        assertEquals("/api/v1/devices/dev-123/policy", request.path)
        assertEquals("Bearer token-abc", request.getHeader("Authorization"))
    }

    @Test
    fun `postAlert returns id and received`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(201)
                .setBody("""{"id": "alert-1", "received": true}""")
        )

        val response = api.postAlert(
            "dev-123",
            "Bearer token-abc",
            AlertRequest("app_blocked", "medium", "Blocked app")
        )

        assertTrue(response.isSuccessful)
        val body = response.body()
        assertNotNull(body)
        assertEquals("alert-1", body?.id)
        assertEquals(true, body?.received)
    }

    @Test
    fun `postLocation returns received`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"received": true}""")
        )

        val response = api.postLocation(
            "dev-123",
            "Bearer token-abc",
            LocationRequest(51.5, -0.1)
        )

        assertTrue(response.isSuccessful)
        assertEquals(true, response.body()?.received)
    }

    @Test
    fun `checkIn returns received`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"received": true}""")
        )

        val response = api.checkIn("dev-123", "Bearer token-abc")

        assertTrue(response.isSuccessful)
        assertEquals(true, response.body()?.received)
    }

    @Test
    fun `version header interceptor attaches current version on checkIn`() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("""{"received": true}""")
        )

        val versionedApi = Retrofit.Builder()
            .baseUrl(server.url("/api/v1/"))
            .client(
                OkHttpClient.Builder()
                    .addInterceptor(ChildRepository.versionHeaderInterceptor())
                    .build()
            )
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(SproutApi::class.java)

        val response = versionedApi.checkIn("dev-123", "Bearer token-abc")
        assertTrue(response.isSuccessful)

        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/api/v1/devices/dev-123/check-in", request.path)
        assertEquals(BuildConfig.VERSION_NAME, request.getHeader("X-SproutShield-Version"))
    }
}
