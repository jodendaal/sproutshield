package com.sproutshield.child.data.local

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.PublicKey
import java.security.SecureRandom
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Base64

interface DeviceKeySigner {
    fun ensurePublicKeyBase64(): String
    fun signProof(
        method: String,
        path: String,
        token: String,
        timestampSeconds: Long = System.currentTimeMillis() / 1000L,
        nonce: String = ProofFormatter.generateNonce()
    ): String
    fun deleteKey()
}

object ProofFormatter {
    private val random = SecureRandom()

    fun generateNonce(): String {
        val bytes = ByteArray(16)
        random.nextBytes(bytes)
        return bytes.joinToString("") { "%02x".format(it) }
    }

    fun sha256Hex(value: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun buildSignedMessage(
        method: String,
        path: String,
        timestampSeconds: Long,
        nonce: String,
        token: String
    ): ByteArray {
        val payload = "${method.uppercase()}\n$path\n$timestampSeconds\n$nonce\n${sha256Hex(token)}"
        return payload.toByteArray(Charsets.UTF_8)
    }

    fun formatHeader(timestampSeconds: Long, nonce: String, derSignature: ByteArray): String {
        val sig = Base64.getUrlEncoder().withoutPadding().encodeToString(derSignature)
        return "$timestampSeconds.$nonce.$sig"
    }
}

/**
 * Hardware-backed ECDSA P-256 keypair stored in AndroidKeyStore.
 * Private key never leaves the Keystore TEE/StrongBox.
 */
class AndroidKeyStoreDeviceSigner(
    private val alias: String = DEFAULT_ALIAS
) : DeviceKeySigner {

    private fun ensureEntry(): KeyStore.PrivateKeyEntry {
        val ks = KeyStore.getInstance(KEYSTORE_PROVIDER).apply { load(null) }
        val existing = ks.getEntry(alias, null) as? KeyStore.PrivateKeyEntry
        if (existing != null) {
            return existing
        }
        val kpg = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, KEYSTORE_PROVIDER)
        val spec = KeyGenParameterSpec.Builder(
            alias,
            KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY
        )
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .build()
        kpg.initialize(spec)
        kpg.generateKeyPair()
        return ks.getEntry(alias, null) as KeyStore.PrivateKeyEntry
    }

    override fun ensurePublicKeyBase64(): String {
        val entry = ensureEntry()
        return Base64.getEncoder().encodeToString(entry.certificate.publicKey.encoded)
    }

    override fun signProof(
        method: String,
        path: String,
        token: String,
        timestampSeconds: Long,
        nonce: String
    ): String {
        val entry = ensureEntry()
        val msg = ProofFormatter.buildSignedMessage(method, path, timestampSeconds, nonce, token)
        val sig = Signature.getInstance("SHA256withECDSA").apply {
            initSign(entry.privateKey)
            update(msg)
        }.sign()
        return ProofFormatter.formatHeader(timestampSeconds, nonce, sig)
    }

    override fun deleteKey() {
        runCatching {
            val ks = KeyStore.getInstance(KEYSTORE_PROVIDER).apply { load(null) }
            if (ks.containsAlias(alias)) {
                ks.deleteEntry(alias)
            }
        }
    }

    companion object {
        private const val KEYSTORE_PROVIDER = "AndroidKeyStore"
        private const val DEFAULT_ALIAS = "sproutshield_device_pop_ec_p256"
    }
}

/**
 * Pure JVM ECDSA P-256 signer for unit tests.
 */
class InMemoryDeviceKeySigner : DeviceKeySigner {
    private var privateKey: PrivateKey? = null
    private var publicKey: PublicKey? = null

    private fun ensureKeyPair() {
        if (privateKey != null && publicKey != null) return
        val kpg = KeyPairGenerator.getInstance("EC")
        kpg.initialize(ECGenParameterSpec("secp256r1"))
        val kp = kpg.generateKeyPair()
        privateKey = kp.private
        publicKey = kp.public
    }

    override fun ensurePublicKeyBase64(): String {
        ensureKeyPair()
        return Base64.getEncoder().encodeToString(publicKey!!.encoded)
    }

    override fun signProof(
        method: String,
        path: String,
        token: String,
        timestampSeconds: Long,
        nonce: String
    ): String {
        ensureKeyPair()
        val msg = ProofFormatter.buildSignedMessage(method, path, timestampSeconds, nonce, token)
        val sig = Signature.getInstance("SHA256withECDSA").apply {
            initSign(privateKey)
            update(msg)
        }.sign()
        return ProofFormatter.formatHeader(timestampSeconds, nonce, sig)
    }

    override fun deleteKey() {
        privateKey = null
        publicKey = null
    }
}
