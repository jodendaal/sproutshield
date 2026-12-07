package com.sproutshield.child.service.dns

import java.net.InetAddress

/**
 * Pure-Kotlin DNS wire processor shared by [SproutVpnService] and unit tests.
 */
class DnsPacketProcessor(
    private val upstreamResolver: DnsUpstreamResolver,
    private val onBlocked: ((domain: String, reason: String) -> Unit)? = null
) {

    fun process(queryPacket: ByteArray, evaluator: DnsPolicyEvaluator): ByteArray? {
        val question = DnsWireCodec.parseQuestion(queryPacket) ?: return null
        val decision = evaluator.evaluate(question.qname, question.qtype)

        return when (decision.kind) {
            DnsDecisionKind.BLOCK_NXDOMAIN -> {
                if (decision.reason != "doh_bypass_guard") {
                    onBlocked?.invoke(question.qname, decision.reason ?: "blocked")
                }
                DnsWireCodec.buildNxDomainResponse(queryPacket, question)
            }

            DnsDecisionKind.BLOCK_HTTPS_NODATA -> {
                DnsWireCodec.buildNoDataResponse(queryPacket, question)
            }

            DnsDecisionKind.SAFESEARCH_REWRITE -> {
                val target = decision.targetCname
                if ((question.qtype == DnsWireCodec.TYPE_A || question.qtype == DnsWireCodec.TYPE_AAAA) && target != null) {
                    val ips = upstreamResolver.resolveTargetAddresses(target, question.qtype, "clean")
                    if (ips.isNotEmpty()) {
                        DnsWireCodec.buildAddressResponse(queryPacket, question, ips, ttlSeconds = 60L)
                    } else {
                        DnsWireCodec.buildServFailResponse(queryPacket, question)
                    }
                } else {
                    DnsWireCodec.buildNoDataResponse(queryPacket, question)
                }
            }

            DnsDecisionKind.BYPASS_UPSTREAM,
            DnsDecisionKind.ALLOW_CLEAN,
            DnsDecisionKind.FORWARD_PROTECTIVE -> {
                val upstreamResult = upstreamResolver.resolveWithSource(
                    queryPacket = queryPacket,
                    profile = decision.dnsProfile,
                    localDnsServer = decision.localDnsServer
                ) ?: return DnsWireCodec.buildServFailResponse(queryPacket, question)

                if (decision.kind == DnsDecisionKind.FORWARD_PROTECTIVE &&
                    !upstreamResult.fromLocalDns &&
                    (decision.dnsProfile == "family" || decision.dnsProfile == "malware")
                ) {
                    val answers = DnsWireCodec.extractAnswerAddresses(upstreamResult.packet)
                    if (answers.addresses.any { isZeroAddress(it) }) {
                        onBlocked?.invoke(question.qname, "cloudflare_${decision.dnsProfile}")
                    }
                }
                upstreamResult.packet
            }
        }
    }

    private fun isZeroAddress(address: InetAddress): Boolean =
        address.address.all { it.toInt() == 0 }
}
