package com.sproutshield.child.service.dns

import com.sproutshield.child.data.model.Policy
import com.sproutshield.child.data.model.WebFilteringSettings
import com.sproutshield.child.data.model.WebRule
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.InetAddress

class DnsFilteringTest {

    private class FakeUpstreamResolver : DnsUpstreamResolver {
        val calls = mutableListOf<Triple<String, String, Int>>()
        val localDnsCalls = mutableListOf<String?>()
        var simulateLocalDns = false
        var returnedIpOverride: InetAddress? = null

        override fun resolve(queryPacket: ByteArray, profile: String): ByteArray? {
            val q = DnsWireCodec.parseQuestion(queryPacket) ?: return null
            calls.add(Triple(profile, q.qname, q.qtype))
            localDnsCalls.add(null)
            val ip = returnedIpOverride ?: if (q.qtype == DnsWireCodec.TYPE_AAAA) {
                InetAddress.getByName("2001:db8::1")
            } else {
                InetAddress.getByName("93.184.216.34")
            }
            return DnsWireCodec.buildAddressResponse(queryPacket, q, listOf(ip), 120L)
        }

        override fun resolveWithSource(
            queryPacket: ByteArray,
            profile: String,
            localDnsServer: String?
        ): UpstreamDnsResult? {
            val q = DnsWireCodec.parseQuestion(queryPacket) ?: return null
            calls.add(Triple(profile, q.qname, q.qtype))
            localDnsCalls.add(localDnsServer)
            val ip = returnedIpOverride ?: if (q.qtype == DnsWireCodec.TYPE_AAAA) {
                InetAddress.getByName("2001:db8::1")
            } else {
                InetAddress.getByName("93.184.216.34")
            }
            val pkt = DnsWireCodec.buildAddressResponse(queryPacket, q, listOf(ip), 120L)
            return UpstreamDnsResult(
                packet = pkt,
                fromLocalDns = simulateLocalDns && !localDnsServer.isNullOrBlank()
            )
        }

        override fun resolveTargetAddresses(targetHost: String, qtype: Int, profile: String): List<InetAddress> {
            calls.add(Triple(profile, targetHost, qtype))
            return if (qtype == DnsWireCodec.TYPE_AAAA) {
                listOf(InetAddress.getByName("2001:4860:4802:32::78"))
            } else {
                listOf(InetAddress.getByName("216.239.38.120"))
            }
        }
    }

    @Test
    fun `domain trie matches exact and subdomains without partial label collisions`() {
        val trie = DomainTrie()
        trie.add("https://www.Example.com/login")

        assertTrue(trie.matches("example.com"))
        assertTrue(trie.matches("www.example.com."))
        assertTrue(trie.matches("sub.cdn.example.com"))
        assertFalse(trie.matches("notexample.com"))
        assertFalse(trie.matches("example.org"))
    }

    @Test
    fun `evaluator enforces allow priority, categories, canary suppression, and SafeSearch`() {
        val policy = Policy(
            version = 3,
            webRules = listOf(
                WebRule(category = "reddit.com", action = "block"),
                WebRule(category = "docs.reddit.com", action = "allow")
            ),
            webFiltering = WebFilteringSettings(
                enabled = true,
                dnsProfile = "family",
                blockedCategories = setOf("gaming", "social_media"),
                safesearchEnabled = true,
                youtubeRestrictedMode = "moderate",
                blockDohBypass = true
            )
        )

        val evaluator = DnsPolicyEvaluator.compile(policy)

        assertEquals(DnsDecisionKind.BYPASS_UPSTREAM, evaluator.evaluate("connectivitycheck.gstatic.com", DnsWireCodec.TYPE_A).kind)
        assertEquals(DnsDecisionKind.BYPASS_UPSTREAM, evaluator.evaluate("nas.local", DnsWireCodec.TYPE_A).kind)
        assertEquals(DnsDecisionKind.BLOCK_NXDOMAIN, evaluator.evaluate("use-application-dns.net", DnsWireCodec.TYPE_A).kind)
        assertEquals(DnsDecisionKind.ALLOW_CLEAN, evaluator.evaluate("docs.reddit.com", DnsWireCodec.TYPE_A).kind)
        assertEquals(DnsDecisionKind.BLOCK_NXDOMAIN, evaluator.evaluate("old.reddit.com", DnsWireCodec.TYPE_A).kind)
        assertEquals(DnsDecisionKind.BLOCK_NXDOMAIN, evaluator.evaluate("www.roblox.com", DnsWireCodec.TYPE_A).kind)

        val googleA = evaluator.evaluate("www.google.com", DnsWireCodec.TYPE_A)
        assertEquals(DnsDecisionKind.SAFESEARCH_REWRITE, googleA.kind)
        assertEquals("forcesafesearch.google.com", googleA.targetCname)

        val googleHttps = evaluator.evaluate("www.google.com", DnsWireCodec.TYPE_HTTPS)
        assertEquals(DnsDecisionKind.BLOCK_HTTPS_NODATA, googleHttps.kind)

        val youtubeA = evaluator.evaluate("m.youtube.com", DnsWireCodec.TYPE_A)
        assertEquals(DnsDecisionKind.SAFESEARCH_REWRITE, youtubeA.kind)
        assertEquals("restrictmoderate.youtube.com", youtubeA.targetCname)

        val normal = evaluator.evaluate("wikipedia.org", DnsWireCodec.TYPE_A)
        assertEquals(DnsDecisionKind.FORWARD_PROTECTIVE, normal.kind)
        assertEquals("family", normal.dnsProfile)
    }

    @Test
    fun `packet processor handles allow clean, block nxdomain, and SafeSearch end to end`() {
        val upstream = FakeUpstreamResolver()
        val blockedCallbacks = mutableListOf<Pair<String, String>>()
        val processor = DnsPacketProcessor(upstream) { domain, reason ->
            blockedCallbacks.add(domain to reason)
        }

        val evaluator = DnsPolicyEvaluator.compile(
            Policy(
                version = 2,
                webRules = listOf(
                    WebRule(category = "blocked-site.test", action = "block"),
                    WebRule(category = "bbc.co.uk", action = "allow")
                ),
                webFiltering = WebFilteringSettings(
                    enabled = true,
                    dnsProfile = "family",
                    safesearchEnabled = true,
                    blockDohBypass = true,
                    friendlyBlockAlerts = true
                )
            )
        )

        val blockedQuery = DnsWireCodec.buildEncodedQuery("sub.blocked-site.test", DnsWireCodec.TYPE_A, 0x2233)
        val blockedReply = processor.process(blockedQuery, evaluator)!!
        assertEquals(0x22, blockedReply[0].toInt() and 0xFF)
        assertEquals(0x33, blockedReply[1].toInt() and 0xFF)
        assertEquals(3, blockedReply[3].toInt() and 0x0F)
        assertTrue(upstream.calls.isEmpty())
        assertEquals(1, blockedCallbacks.size)

        val allowQuery = DnsWireCodec.buildEncodedQuery("news.bbc.co.uk", DnsWireCodec.TYPE_A, 0x1111)
        val allowReply = processor.process(allowQuery, evaluator)!!
        assertEquals(0, allowReply[3].toInt() and 0x0F)
        assertEquals("clean", upstream.calls[0].first)

        val searchQuery = DnsWireCodec.buildEncodedQuery("www.google.com", DnsWireCodec.TYPE_A)
        val searchReply = processor.process(searchQuery, evaluator)!!
        val parsed = DnsWireCodec.extractAnswerAddresses(searchReply)
        assertTrue(parsed.addresses.contains(InetAddress.getByName("216.239.38.120")))

        val httpsQuery = DnsWireCodec.buildEncodedQuery("www.google.com", DnsWireCodec.TYPE_HTTPS)
        val httpsReply = processor.process(httpsQuery, evaluator)!!
        assertEquals(0, httpsReply[3].toInt() and 0x0F)
        assertTrue(DnsWireCodec.extractAnswerAddresses(httpsReply).addresses.isEmpty())
    }

    @Test
    fun `ip udp packet codec round-trips IPv4 and IPv6 DNS packets and swaps endpoints`() {
        val dnsQuery = DnsWireCodec.buildEncodedQuery("example.com", DnsWireCodec.TYPE_A, 0x5555)
        val fakeIpv4Request = IpUdpPacketCodec.UdpDnsPacket(
            version = 4,
            srcIp = InetAddress.getByName("10.10.0.1").address,
            dstIp = InetAddress.getByName("10.10.0.2").address,
            srcPort = 54321,
            dstPort = 53,
            dnsPayload = dnsQuery
        )
        // buildUdpReply swaps dst->src for reply; wrap back to simulate request in opposite direction:
        val ipPacket = IpUdpPacketCodec.buildUdpReply(
            fakeIpv4Request.copy(
                srcIp = fakeIpv4Request.dstIp,
                dstIp = fakeIpv4Request.srcIp,
                srcPort = 53,
                dstPort = 54321
            ),
            dnsQuery
        )
        val parsed = IpUdpPacketCodec.parseUdpDns(ipPacket)
        assertNotNull(parsed)
        assertEquals(4, parsed!!.version)
        assertEquals(53, parsed.dstPort)
        assertEquals(54321, parsed.srcPort)
        assertEquals("example.com", DnsWireCodec.parseQuestion(parsed.dnsPayload)?.qname)

        val dnsQuery6 = DnsWireCodec.buildEncodedQuery("example.org", DnsWireCodec.TYPE_AAAA, 0x6666)
        val ipPacket6 = IpUdpPacketCodec.buildUdpReply(
            IpUdpPacketCodec.UdpDnsPacket(
                version = 6,
                srcIp = InetAddress.getByName("fd00:10:10::2").address,
                dstIp = InetAddress.getByName("fd00:10:10::1").address,
                srcPort = 53,
                dstPort = 51234,
                dnsPayload = dnsQuery6
            ),
            dnsQuery6
        )
        val parsed6 = IpUdpPacketCodec.parseUdpDns(ipPacket6)
        assertNotNull(parsed6)
        assertEquals(6, parsed6!!.version)
        assertEquals(53, parsed6.dstPort)
        assertEquals("example.org", DnsWireCodec.parseQuestion(parsed6.dnsPayload)?.qname)

        // Ensure short invalid packet returns null
        assertNull(IpUdpPacketCodec.parseUdpDns(byteArrayOf(0x45, 0x00)))
    }

    @Test
    fun `packet processor reports blocked sites even when friendlyBlockAlerts popup is disabled`() {
        val upstream = FakeUpstreamResolver()
        val blockedCallbacks = mutableListOf<Pair<String, String>>()
        val processor = DnsPacketProcessor(upstream) { domain, reason ->
            blockedCallbacks.add(domain to reason)
        }

        val evaluator = DnsPolicyEvaluator.compile(
            Policy(
                version = 4,
                webRules = listOf(WebRule(category = "facebook.com", action = "block")),
                webFiltering = WebFilteringSettings(
                    enabled = true,
                    friendlyBlockAlerts = false
                )
            )
        )

        val blockedQuery = DnsWireCodec.buildEncodedQuery("web.facebook.com", DnsWireCodec.TYPE_A, 0x3344)
        val reply = processor.process(blockedQuery, evaluator)!!
        assertEquals(3, reply[3].toInt() and 0x0F)
        assertEquals(1, blockedCallbacks.size)
        assertEquals("web.facebook.com", blockedCallbacks.single().first)
        assertEquals("blocked_domain:facebook.com", blockedCallbacks.single().second)
    }

    @Test
    fun `local dns parser rejects loopback53 and vpn ips and allows lan ips`() {
        assertNull(CloudflareDohClient.parseLocalDnsServer(null))
        assertNull(CloudflareDohClient.parseLocalDnsServer("127.0.0.1"))
        assertNull(CloudflareDohClient.parseLocalDnsServer("0.0.0.0"))
        assertNull(CloudflareDohClient.parseLocalDnsServer("10.10.0.2"))
        assertNull(CloudflareDohClient.parseLocalDnsServer("pi.hole"))

        val lan = CloudflareDohClient.parseLocalDnsServer("192.168.1.10")
        assertNotNull(lan)
        assertEquals(53, lan!!.second)

        val testLoopback = CloudflareDohClient.parseLocalDnsServer("127.0.0.1:5353")
        assertNotNull(testLoopback)
        assertEquals(5353, testLoopback!!.second)
    }

    @Test
    fun `local dns forwards via udp when reachable and suppresses pihole 0_0_0_0 alerts`() {
        val mockPihole = java.net.DatagramSocket(0, InetAddress.getByName("127.0.0.1"))
        val port = mockPihole.localPort
        val serverThread = Thread {
            try {
                val buf = ByteArray(2048)
                val req = java.net.DatagramPacket(buf, buf.size)
                mockPihole.receive(req)
                val packet = buf.copyOf(req.length)
                val q = DnsWireCodec.parseQuestion(packet)!!
                val reply = DnsWireCodec.buildAddressResponse(
                    packet,
                    q,
                    listOf(InetAddress.getByName("192.168.1.42")),
                    60L
                )
                mockPihole.send(java.net.DatagramPacket(reply, reply.size, req.address, req.port))
            } finally {
                mockPihole.close()
            }
        }
        serverThread.start()

        val dohClient = CloudflareDohClient()
        val query = DnsWireCodec.buildEncodedQuery("nas.home.arpa", DnsWireCodec.TYPE_A, 0x4455)
        val result = dohClient.resolveWithSource(query, "family", "127.0.0.1:$port")
        serverThread.join(3000)

        assertNotNull(result)
        assertTrue(result!!.fromLocalDns)
        val parsed = DnsWireCodec.extractAnswerAddresses(result.packet)
        assertTrue(parsed.addresses.any { it.hostAddress == "192.168.1.42" })

        // Suppresses 0.0.0.0 alerts when returned by local Pi-hole
        val fakeUpstream = FakeUpstreamResolver().apply {
            simulateLocalDns = true
            returnedIpOverride = InetAddress.getByName("0.0.0.0")
        }
        val callbacks = mutableListOf<Pair<String, String>>()
        val processor = DnsPacketProcessor(fakeUpstream) { d, r -> callbacks.add(d to r) }
        val evaluator = DnsPolicyEvaluator.compile(
            Policy(
                version = 8,
                webFiltering = WebFilteringSettings(
                    enabled = true,
                    dnsProfile = "family",
                    localDnsServer = "192.168.1.10"
                )
            )
        )
        val adReply = processor.process(
            DnsWireCodec.buildEncodedQuery("ads.example.com", DnsWireCodec.TYPE_A, 0x4456),
            evaluator
        )!!
        assertTrue(DnsWireCodec.extractAnswerAddresses(adReply).addresses.any { it.hostAddress == "0.0.0.0" })
        assertTrue(callbacks.isEmpty())
        assertEquals("192.168.1.10", fakeUpstream.localDnsCalls.last())
    }
}
