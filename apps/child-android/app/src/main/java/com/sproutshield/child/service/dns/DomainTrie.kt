package com.sproutshield.child.service.dns

/**
 * Reversed-label domain trie for exact + subdomain matching without false matches
 * on unrelated domains sharing a suffix (e.g. `example.com` != `badexample.com`).
 */
class DomainTrie {

    private class Node {
        var children: HashMap<String, Node>? = null
        var isTerminal: Boolean = false
    }

    private val root = Node()
    var isEmpty: Boolean = true
        private set

    fun add(rawDomain: String, stripWww: Boolean = true) {
        val normalized = normalizeDomain(rawDomain, stripWww)
        if (normalized.isEmpty()) return

        val labels = normalized.split('.')
        var current = root
        for (i in labels.indices.reversed()) {
            val label = labels[i]
            if (label.isEmpty()) continue
            val map = current.children ?: HashMap<String, Node>(4).also { current.children = it }
            current = map.getOrPut(label) { Node() }
        }
        current.isTerminal = true
        isEmpty = false
    }

    fun findMatch(rawQueryDomain: String): String? {
        if (isEmpty) return null
        val normalized = normalizeDomain(rawQueryDomain, stripWww = false)
        if (normalized.isEmpty()) return null

        val labels = normalized.split('.')
        var current = root
        var lastMatched: String? = null
        for (i in labels.indices.reversed()) {
            val next = current.children?.get(labels[i]) ?: break
            current = next
            if (current.isTerminal) {
                lastMatched = labels.subList(i, labels.size).joinToString(".")
            }
        }
        return lastMatched
    }

    fun matches(rawQueryDomain: String): Boolean = findMatch(rawQueryDomain) != null

    companion object {
        fun normalizeDomain(raw: String?, stripWww: Boolean = false): String {
            if (raw.isNullOrBlank()) return ""
            var host = raw.trim().lowercase()
                .removePrefix("http://")
                .removePrefix("https://")
                .substringBefore('/')
                .substringBefore(':')
            if (host.startsWith("*.")) host = host.substring(2)
            host = host.trim('.')
            if (stripWww && host.startsWith("www.") && host.length > 4) {
                host = host.substring(4)
            }
            return host
        }
    }
}
