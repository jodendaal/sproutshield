package com.sproutshield.child.service.dns

/**
 * Curated category domain packs, captive-portal exemptions, DoH canary/bootstrap
 * suppression list, and SafeSearch / YouTube Restricted CNAME targets.
 */
object WebCategoryCatalog {

    private val captivePortalAndLocalExact = listOf(
        "connectivitycheck.gstatic.com",
        "connectivitycheck.android.com",
        "clients3.google.com",
        "msftconnecttest.com",
        "www.msftconnecttest.com",
        "msftncsi.com",
        "dns.msftncsi.com",
        "captive.apple.com",
        "detectportal.firefox.com",
        "nmcheck.gnome.org",
        "network-test.debian.org",
        "localhost"
    )

    private val localSuffixes = listOf(
        ".local",
        ".lan",
        ".home.arpa",
        ".internal",
        ".localhost",
        ".localdomain",
        ".in-addr.arpa",
        ".ip6.arpa",
        ".corp"
    )

    private val dohCanaryAndBootstrapHosts = listOf(
        "use-application-dns.net",
        "mask.icloud.com",
        "mask-h2.icloud.com",
        "dns.google",
        "dns.google.com",
        "cloudflare-dns.com",
        "mozilla.cloudflare-dns.com",
        "1dot1dot1dot1.cloudflare-dns.com",
        "chrome.cloudflare-dns.com",
        "dns.quad9.net",
        "dns9.quad9.net",
        "dns10.quad9.net",
        "dns11.quad9.net",
        "dns.adguard-dns.com",
        "dns.adguard.com",
        "family.adguard-dns.com",
        "doh.opendns.com",
        "familyshield.opendns.com",
        "dns.nextdns.io",
        "doh.cleanbrowsing.org",
        "freedns.controld.com"
    )

    val categoryDomains: Map<String, List<String>> = mapOf(
        "social_media" to listOf(
            "tiktok.com", "tiktokcdn.com", "tiktokv.com",
            "instagram.com", "cdninstagram.com",
            "snapchat.com", "sc-cdn.net", "snap-dev.net",
            "facebook.com", "fbcdn.net", "messenger.com",
            "threads.net",
            "reddit.com", "redd.it", "redditmedia.com", "redditstatic.com",
            "x.com", "twitter.com", "twimg.com",
            "discord.com", "discordapp.com", "discord.gg",
            "pinterest.com", "tumblr.com", "bereal.com"
        ),
        "gaming" to listOf(
            "roblox.com", "rbxcdn.com",
            "steampowered.com", "steamcommunity.com", "steamstatic.com",
            "epicgames.com", "fortnite.com",
            "twitch.tv", "ttvnw.net",
            "poki.com", "crazygames.com", "coolmathgames.com", "miniclip.com",
            "chess.com", "lichess.org", "minecraft.net", "xboxlive.com",
            "ea.com", "battle.net", "riotgames.com", "leagueoflegends.com"
        ),
        "video_streaming" to listOf(
            "youtube.com", "youtu.be", "ytimg.com", "googlevideo.com",
            "netflix.com", "nflxvideo.net", "nflxso.net",
            "hulu.com", "disneyplus.com", "primevideo.com",
            "kick.com", "rumble.com", "vimeo.com", "dailymotion.com", "crunchyroll.com"
        ),
        "gambling" to listOf(
            "bet365.com", "draftkings.com", "fanduel.com", "betway.com",
            "pokerstars.com", "888casino.com", "888sport.com",
            "williamhill.com", "paddypower.com", "betfair.com",
            "ladbrokes.com", "coral.co.uk", "skybet.com", "unibet.com",
            "stake.com", "roobet.com", "bovada.lv"
        ),
        "ai_companions" to listOf(
            "character.ai", "beta.character.ai",
            "chai-research.com", "chai.ml",
            "replika.com", "replika.ai",
            "janitorai.com", "crushon.ai", "candy.ai", "spicychat.ai",
            "talkie-ai.com", "polybuzz.ai"
        ),
        "adult" to listOf(
            "pornhub.com", "xvideos.com", "xnxx.com", "xhamster.com",
            "redtube.com", "youporn.com", "onlyfans.com", "chaturbate.com",
            "stripchat.com", "cam4.com", "bongacams.com", "rule34.xxx"
        ),
        "malware_phishing" to listOf(
            "testsafebrowsing.appspot.com",
            "malware.testing.google.test"
        )
    )

    private val googleSafeSearchSet: Set<String> = buildSet {
        val tlds = listOf(
            "google.com", "google.co.uk", "google.ca", "google.com.au", "google.de",
            "google.fr", "google.es", "google.it", "google.nl", "google.be",
            "google.ch", "google.at", "google.se", "google.no", "google.dk",
            "google.fi", "google.ie", "google.co.nz", "google.co.za", "google.co.in",
            "google.co.jp", "google.com.br", "google.com.mx", "google.pl", "google.pt"
        )
        for (tld in tlds) {
            add(tld)
            add("www.$tld")
        }
    }

    private val bingSafeSearchSet = setOf("www.bing.com", "bing.com", "cn.bing.com")
    private val duckDuckGoSafeSearchSet = setOf("duckduckgo.com", "www.duckduckgo.com", "start.duckduckgo.com")
    private val youtubeSet = setOf(
        "www.youtube.com",
        "m.youtube.com",
        "youtubei.googleapis.com",
        "youtube.googleapis.com",
        "www.youtube-nocookie.com"
    )

    private val captiveAndLocalTrie = DomainTrie().apply {
        captivePortalAndLocalExact.forEach { add(it, stripWww = false) }
    }

    private val dohCanaryTrie = DomainTrie().apply {
        dohCanaryAndBootstrapHosts.forEach { add(it, stripWww = false) }
    }

    fun isLocalOrCaptivePortal(qname: String): Boolean {
        val normalized = DomainTrie.normalizeDomain(qname, stripWww = false)
        if (normalized.isEmpty() || !normalized.contains('.')) return true
        if (localSuffixes.any { normalized.endsWith(it) }) return true
        return captiveAndLocalTrie.matches(normalized)
    }

    fun isDohCanaryOrBootstrap(qname: String): Boolean = dohCanaryTrie.matches(qname)

    fun tryGetSafeSearchTarget(
        qname: String,
        safeSearchEnabled: Boolean,
        youtubeRestrictedMode: String?
    ): String? {
        val normalized = DomainTrie.normalizeDomain(qname, stripWww = false)
        if (normalized.isEmpty()) return null

        if (safeSearchEnabled) {
            if (normalized in googleSafeSearchSet) return "forcesafesearch.google.com"
            if (normalized in bingSafeSearchSet) return "strict.bing.com"
            if (normalized in duckDuckGoSafeSearchSet) return "safe.duckduckgo.com"
        }

        val ytMode = (youtubeRestrictedMode ?: "off").trim().lowercase()
        if (normalized in youtubeSet) {
            if (ytMode == "moderate") return "restrictmoderate.youtube.com"
            if (ytMode == "strict") return "restrict.youtube.com"
        }

        return null
    }
}
