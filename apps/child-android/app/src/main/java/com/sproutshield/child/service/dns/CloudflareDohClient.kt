package com.sproutshield.child.service.dns

import android.util.Log
import okhttp3.Dns
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.net.InetAddress
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

interface DnsUpstreamResolver {
    fun resolve(queryPacket: ByteArray, profile: String): ByteArray?
    fun resolveTargetAddresses(targetHost: String, qtype: Int, profile: String): List<InetAddress>
}

/**
 * Encrypted RFC 8484 Cloudflare DNS-over-HTTPS upstream forwarder using direct
 * anycast bootstrap IPs (bypassing ISP/router DNS interception while keeping
 * real Cloudflare TLS hostname/SAN certificate validation).
 */
class CloudflareDohClient : DnsUpstreamResolver {

    private data class ProfileEndpoint(val host: String, val bootstrapIps: List<String>)
    private data class CachedReply(val packet: ByteArray, val expiresAtMs: Long)
    private data class CachedTargets(val addresses: List<InetAddress>, val expiresAtMs: Long)

    private val queryCache = ConcurrentHashMap<String, CachedReply>()
    private val targetCache = ConcurrentHashMap<String, CachedTargets>()

    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(5, TimeUnit.SECONDS)
        .callTimeout(6, TimeUnit.SECONDS)
        .dns(object : Dns {
            override fun lookup(hostname: String): List<InetAddress> {
                val bootstrap = hostBootstrapMap[hostname.lowercase()]
                if (bootstrap != null) {
                    return bootstrap.map { InetAddress.getByName(it) }
                }
                return Dns.SYSTEM.lookup(hostname)
            }
        })
        .build()

    override fun resolve(queryPacket: ByteArray, profile: String): ByteArray? {
        val question = DnsWireCodec.parseQuestion(queryPacket) ?: return null
        val endpoint = profiles[profile.lowercase()] ?: profiles.getValue("family")

        val now = System.currentTimeMillis()
        val cacheKey = "$profile:${question.qtype}:${question.qname}"
        queryCache[cacheKey]?.let { cached ->
            if (cached.expiresAtMs > now) {
                val clone = cached.packet.copyOf()
                DnsWireCodec.rewriteTransactionId(clone, question.transactionId)
                return clone
            }
        }

        val request = Request.Builder()
            .url("https://${endpoint.host}/dns-query")
            .post(queryPacket.toRequestBody(DNS_MESSAGE_MEDIA_TYPE))
            .header("Accept", "application/dns-message")
            .build()

        return try {
            client.newCall(request).execute().use { response ->
                if (!response.isSuccessful) {
                    Log.w(TAG, "Cloudflare DoH HTTP ${response.code} for ${question.qname}")
                    return null
                }
                val bytes = response.body?.bytes() ?: return null
                if (bytes.size >= 12) {
                    val parsed = DnsWireCodec.extractAnswerAddresses(bytes)
                    if (queryCache.size > 2048) queryCache.clear()
                    queryCache[cacheKey] = CachedReply(
                        packet = bytes.copyOf(),
                        expiresAtMs = now + parsed.minTtlSeconds.coerceIn(15L, 300L) * 1000L
                    )
                }
                bytes
            }
        } catch (e: Exception) {
            Log.w(TAG, "Cloudflare DoH failed for ${question.qname}: ${e.message}")
            null
        }
    }

    override fun resolveTargetAddresses(targetHost: String, qtype: Int, profile: String): List<InetAddress> {
        val now = System.currentTimeMillis()
        val key = "$targetHost:$qtype"
        targetCache[key]?.let { cached ->
            if (cached.expiresAtMs > now) return cached.addresses
        }

        val query = DnsWireCodec.buildEncodedQuery(targetHost, qtype)
        val reply = resolve(query, "clean") ?: return emptyList()
        val parsed = DnsWireCodec.extractAnswerAddresses(reply)
        if (parsed.addresses.isNotEmpty()) {
            targetCache[key] = CachedTargets(
                addresses = parsed.addresses,
                expiresAtMs = now + parsed.minTtlSeconds.coerceIn(60L, 600L) * 1000L
            )
        }
        return parsed.addresses
    }

    companion object {
        private const val TAG = "CloudflareDohClient"
        private val DNS_MESSAGE_MEDIA_TYPE = "application/dns-message".toMediaType()

        private val profiles = mapOf(
            "family" to ProfileEndpoint("family.cloudflare-dns.com", listOf("1.1.1.3", "1.0.0.3")),
            "malware" to ProfileEndpoint("security.cloudflare-dns.com", listOf("1.1.1.2", "1.0.0.2")),
            "clean" to ProfileEndpoint("cloudflare-dns.com", listOf("1.1.1.1", "1.0.0.1"))
        )

        private val hostBootstrapMap = mapOf(
            "family.cloudflare-dns.com" to listOf("1.1.1.3", "1.0.0.3"),
            "security.cloudflare-dns.com" to listOf("1.1.1.2", "1.0.0.2"),
            "cloudflare-dns.com" to listOf("1.1.1.1", "1.0.0.1")
        )
    }
}
