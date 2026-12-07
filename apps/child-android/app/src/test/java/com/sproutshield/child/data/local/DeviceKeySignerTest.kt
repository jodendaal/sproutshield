package com.sproutshield.child.data.local

import com.sproutshield.child.data.repository.ChildRepository
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.KeyFactory
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

class DeviceKeySignerTest {

    @Test
    fun `in-memory signer produces verifiable X509 SPKI public key and ES256 proof`() {
        val signer = InMemoryDeviceKeySigner()
        val pubB64 = signer.ensurePublicKeyBase64()
        val pubBytes = Base64.getDecoder().decode(pubB64)
        val pubKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(pubBytes))

        val token = "header.payload.signature"
        val proof = signer.signProof("GET", "/api/v1/devices/dev-1/policy", token, timestampSeconds = 1700000000L, nonce = "nonce123")
        val parts = proof.split(".")
        assertEquals(3, parts.size)
        assertEquals("1700000000", parts[0])
        assertEquals("nonce123", parts[1])

        val sigBytes = Base64.getUrlDecoder().decode(parts[2])
        val expectedMsg = ProofFormatter.buildSignedMessage("GET", "/api/v1/devices/dev-1/policy", 1700000000L, "nonce123", token)
        val verifier = Signature.getInstance("SHA256withECDSA").apply {
            initVerify(pubKey)
            update(expectedMsg)
        }
        assertTrue(verifier.verify(sigBytes))
    }

    @Test
    fun `proofHeaderInterceptor attaches X-Device-Proof on bearer requests`() {
        val server = MockWebServer()
        server.start()
        try {
            server.enqueue(MockResponse().setResponseCode(200).setBody("ok"))
            val signer = InMemoryDeviceKeySigner()
            val client = OkHttpClient.Builder()
                .addInterceptor(ChildRepository.proofHeaderInterceptor(signer))
                .build()

            val req = Request.Builder()
                .url(server.url("/api/v1/devices/dev-1/check-in"))
                .header("Authorization", "Bearer my-jwt-token")
                .build()
            client.newCall(req).execute().close()

            val recorded = server.takeRequest()
            val proof = recorded.getHeader("X-Device-Proof")
            assertNotNull(proof)
            assertEquals(3, proof!!.split(".").size)
        } finally {
            server.shutdown()
        }
    }
}
