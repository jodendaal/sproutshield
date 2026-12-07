package com.sproutshield.child.service.dns

import android.util.Log
import okhttp3.Dns
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

data class UpstreamDnsResult(
    val packet: ByteArray,
    val fromLocalDns: Boolean
)

interface DnsUpstreamResolver {
    fun resolve(queryPacket: ByteArray, profile: String): ByteArray?
    fun resolveTargetAddresses(targetHost: String, qtype: Int, profile: String): List<InetAddress>

    fun resolveWithSource(
        queryPacket: ByteArray,
        profile: String,
        localDnsServer: String? = null
    ): UpstreamDnsResult? {
        val packet = resolve(queryPacket, profile) ?: return null
        return UpstreamDnsResult(packet = packet, fromLocalDns = false)
    }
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
    private val localDnsBackoffUntilMs = ConcurrentHashMap<String, Long>()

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

    override fun resolveWithSource(
        queryPacket: ByteArray,
        profile: String,
        localDnsServer: String?
    ): UpstreamDnsResult? {
        val endpoint = parseLocalDnsEndpoint(localDnsServer)
        if (endpoint != null) {
            val now = System.currentTimeMillis()
            val backoffUntil = localDnsBackoffUntilMs[endpoint.key] ?: 0L
            if (now >= backoffUntil) {
                val localReply = tryResolveViaLocalDns(queryPacket, endpoint)
                if (localReply != null) {
                    return UpstreamDnsResult(packet = localReply, fromLocalDns = true)
                }
            }
        }

        val dohReply = resolve(queryPacket, profile) ?: return null
        return UpstreamDnsResult(packet = dohReply, fromLocalDns = false)
    }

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

    private data class LocalDnsEndpoint(val address: InetAddress, val port: Int, val key: String)

    private fun tryResolveViaLocalDns(queryPacket: ByteArray, endpoint: LocalDnsEndpoint): ByteArray? {
        val question = DnsWireCodec.parseQuestion(queryPacket) ?: return null
        val now = System.currentTimeMillis()
        val cacheKey = "local:${endpoint.key}:${question.qtype}:${question.qname}"
        queryCache[cacheKey]?.let { cached ->
            if (cached.expiresAtMs > now) {
                val clone = cached.packet.copyOf()
                DnsWireCodec.rewriteTransactionId(clone, question.transactionId)
                return clone
            }
        }

        return try {
            var reply = queryUdp(queryPacket, endpoint)
            if (reply != null && reply.size >= 12 && (reply[2].toInt() and 0x02) != 0) {
                // TC (truncated) flag set — retry over TCP.
                queryTcp(queryPacket, endpoint)?.let { reply = it }
            }

            if (reply == null || reply!!.size < 12) {
                setLocalBackoff(endpoint.key)
                return null
            }

            val bytes = reply!!
            if ((bytes[2].toInt() and 0x80) == 0 || bytes[0] != queryPacket[0] || bytes[1] != queryPacket[1]) {
                setLocalBackoff(endpoint.key)
                return null
            }

            val rcode = bytes[3].toInt() and 0x0F
            if (rcode == 2 || rcode == 5) { // SERVFAIL or REFUSED
                setLocalBackoff(endpoint.key)
                Log.w(TAG, "Local DNS ${endpoint.key} returned RCODE $rcode for ${question.qname}; falling back to Cloudflare DoH")
                return null
            }

            if (rcode == 0 || rcode == 3) {
                val parsed = DnsWireCodec.extractAnswerAddresses(bytes)
                if (queryCache.size > 2048) queryCache.clear()
                queryCache[cacheKey] = CachedReply(
                    packet = bytes.copyOf(),
                    expiresAtMs = now + parsed.minTtlSeconds.coerceIn(15L, 120L) * 1000L
                )
            }

            localDnsBackoffUntilMs.remove(endpoint.key)
            bytes
        } catch (e: Exception) {
            setLocalBackoff(endpoint.key)
            Log.d(TAG, "Local DNS ${endpoint.key} unreachable for ${question.qname}: ${e.message}")
            null
        }
    }

    private fun setLocalBackoff(key: String) {
        localDnsBackoffUntilMs[key] = System.currentTimeMillis() + 20_000L
    }

    private fun queryUdp(queryPacket: ByteArray, endpoint: LocalDnsEndpoint): ByteArray? {
        return DatagramSocket().use { socket ->
            socket.soTimeout = 450
            val outPacket = DatagramPacket(queryPacket, queryPacket.size, endpoint.address, endpoint.port)
            socket.send(outPacket)
            val buffer = ByteArray(4096)
            val inPacket = DatagramPacket(buffer, buffer.size)
            socket.receive(inPacket)
            buffer.copyOf(inPacket.length)
        }
    }

    private fun queryTcp(queryPacket: ByteArray, endpoint: LocalDnsEndpoint): ByteArray? {
        return Socket().use { socket ->
            socket.connect(InetSocketAddress(endpoint.address, endpoint.port), 600)
            socket.soTimeout = 600
            val out = DataOutputStream(socket.getOutputStream())
            out.writeShort(queryPacket.size)
            out.write(queryPacket)
            out.flush()

            val input = DataInputStream(socket.getInputStream())
            val len = input.readUnsignedShort()
            if (len < 12 || len > 4096) return null
            val resp = ByteArray(len)
            input.readFully(resp)
            resp
        }
    }

    companion object {
        private const val TAG = "CloudflareDohClient"
        private val DNS_MESSAGE_MEDIA_TYPE = "application/dns-message".toMediaType()
        private val IPV4_REGEX = Regex("^(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})$")

        internal fun parseLocalDnsServer(raw: String?): Pair<InetAddress, Int>? {
            val ep = parseLocalDnsEndpoint(raw) ?: return null
            return ep.address to ep.port
        }

        private fun parseLocalDnsEndpoint(raw: String?): LocalDnsEndpoint? {
            if (raw.isNullOrBlank()) return null
            val trimmed = raw.trim()
            var host = trimmed
            var port = 53

            if (trimmed.startsWith("[")) {
                val closeBracket = trimmed.indexOf(']')
                if (closeBracket > 1) {
                    host = trimmed.substring(1, closeBracket)
                    if (closeBracket + 2 < trimmed.length && trimmed[closeBracket + 1] == ':') {
                        val parsedPort = trimmed.substring(closeBracket + 2).toIntOrNull()
                        if (parsedPort != null && parsedPort in 1..65535) port = parsedPort
                    }
                }
            } else {
                val lastColon = trimmed.lastIndexOf(':')
                if (lastColon > 0 && trimmed.indexOf(':') == lastColon) {
                    val parsedPort = trimmed.substring(lastColon + 1).toIntOrNull()
                    if (parsedPort != null && parsedPort in 1..65535) {
                        host = trimmed.substring(0, lastColon)
                        port = parsedPort
                    }
                }
            }

            // Require numeric IPv4 or IPv6 literal so InetAddress.getByName never performs a DNS lookup.
            val isNumericIpv4 = IPV4_REGEX.matchEntire(host)?.groupValues?.drop(1)?.all {
                it.toIntOrNull()?.let { octet -> octet in 0..255 } == true
            } == true
            val isNumericIpv6 = host.contains(':') && host.all {
                it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' || it == ':' || it == '.'
            }
            if (!isNumericIpv4 && !isNumericIpv6) return null

            val addr = try {
                InetAddress.getByName(host)
            } catch (_: Exception) {
                return null
            }

            if (addr.isAnyLocalAddress || addr.isMulticastAddress) return null
            if (addr.isLoopbackAddress && port == 53) return null
            val hostAddr = addr.hostAddress ?: return null
            if (hostAddr in setOf("10.10.0.1", "10.10.0.2", "fd00:10:10::1", "fd00:10:10::2")) {
                return null
            }

            return LocalDnsEndpoint(addr, port, "$hostAddr:$port")
        }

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
