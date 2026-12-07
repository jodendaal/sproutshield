package com.sproutshield.child.service.dns

import com.sproutshield.child.data.model.Policy
import com.sproutshield.child.data.model.WebFilteringSettings

enum class DnsDecisionKind {
    BYPASS_UPSTREAM,
    BLOCK_NXDOMAIN,
    BLOCK_HTTPS_NODATA,
    ALLOW_CLEAN,
    SAFESEARCH_REWRITE,
    FORWARD_PROTECTIVE
}

data class DnsDecision(
    val kind: DnsDecisionKind,
    val reason: String? = null,
    val targetCname: String? = null,
    val dnsProfile: String = "family",
    val localDnsServer: String? = null
)

/**
 * Immutable compiled DNS policy matcher evaluated on every DNS packet captured by [SproutVpnService].
 */
class DnsPolicyEvaluator private constructor(
    private val allowTrie: DomainTrie,
    private val blockTrie: DomainTrie,
    private val categoryTries: Map<String, DomainTrie>,
    val settings: WebFilteringSettings
) {

    fun evaluate(qname: String, qtype: Int): DnsDecision {
        val normalized = DomainTrie.normalizeDomain(qname, stripWww = false)

        if (WebCategoryCatalog.isLocalOrCaptivePortal(normalized)) {
            return DnsDecision(
                DnsDecisionKind.BYPASS_UPSTREAM,
                "local_or_captive",
                dnsProfile = "clean",
                localDnsServer = settings.localDnsServer
            )
        }

        if (!settings.enabled) {
            return DnsDecision(
                DnsDecisionKind.BYPASS_UPSTREAM,
                "filtering_disabled",
                dnsProfile = "clean",
                localDnsServer = settings.localDnsServer
            )
        }

        if (settings.blockDohBypass && WebCategoryCatalog.isDohCanaryOrBootstrap(normalized)) {
            return DnsDecision(DnsDecisionKind.BLOCK_NXDOMAIN, "doh_bypass_guard")
        }

        if (allowTrie.matches(normalized)) {
            return DnsDecision(DnsDecisionKind.ALLOW_CLEAN, "explicit_allow", dnsProfile = "clean")
        }

        blockTrie.findMatch(normalized)?.let { matched ->
            return DnsDecision(DnsDecisionKind.BLOCK_NXDOMAIN, "blocked_domain:$matched")
        }

        for ((cat, trie) in categoryTries) {
            if (trie.matches(normalized)) {
                return DnsDecision(DnsDecisionKind.BLOCK_NXDOMAIN, "category:$cat")
            }
        }

        val rewriteTarget = WebCategoryCatalog.tryGetSafeSearchTarget(
            normalized,
            settings.safesearchEnabled,
            settings.youtubeRestrictedMode
        )
        if (rewriteTarget != null) {
            if (qtype == DnsWireCodec.TYPE_HTTPS || qtype == DnsWireCodec.TYPE_SVCB) {
                return DnsDecision(DnsDecisionKind.BLOCK_HTTPS_NODATA, "safesearch_svcb_suppress", rewriteTarget)
            }
            return DnsDecision(DnsDecisionKind.SAFESEARCH_REWRITE, "safesearch", rewriteTarget)
        }

        val profile = settings.dnsProfile.trim().lowercase().ifEmpty { "family" }
        if (profile == "off") {
            return DnsDecision(
                DnsDecisionKind.BYPASS_UPSTREAM,
                "profile_off",
                dnsProfile = "clean",
                localDnsServer = settings.localDnsServer
            )
        }

        return DnsDecision(
            DnsDecisionKind.FORWARD_PROTECTIVE,
            dnsProfile = profile,
            localDnsServer = settings.localDnsServer
        )
    }

    companion object {
        fun compile(policy: Policy): DnsPolicyEvaluator {
            val allowTrie = DomainTrie()
            val blockTrie = DomainTrie()

            for (rule in policy.webRules) {
                val host = rule.category.trim()
                if (host.isEmpty()) continue
                if (rule.action.equals("allow", ignoreCase = true)) {
                    allowTrie.add(host, stripWww = true)
                } else if (rule.action.equals("block", ignoreCase = true)) {
                    blockTrie.add(host, stripWww = true)
                }
            }

            val wf = policy.webFiltering
            val categoryTries = LinkedHashMap<String, DomainTrie>()
            for (cat in wf.blockedCategories) {
                val domains = WebCategoryCatalog.categoryDomains[cat.lowercase()] ?: continue
                val trie = DomainTrie()
                for (domain in domains) {
                    trie.add(domain, stripWww = true)
                }
                categoryTries[cat] = trie
            }

            return DnsPolicyEvaluator(allowTrie, blockTrie, categoryTries, wf)
        }
    }
}
