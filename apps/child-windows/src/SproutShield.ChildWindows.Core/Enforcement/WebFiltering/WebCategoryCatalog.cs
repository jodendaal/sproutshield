namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

/// <summary>
/// Curated category domain packs, captive-portal exemptions, DoH canary/bootstrap domains,
/// and SafeSearch/YouTube Restricted CNAME targets shared with clients.
/// </summary>
public static class WebCategoryCatalog
{
    private static readonly string[] CaptivePortalAndLocalExact =
    {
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
        "localhost",
    };

    private static readonly string[] LocalSuffixes =
    {
        ".local",
        ".lan",
        ".home.arpa",
        ".internal",
        ".localhost",
        ".localdomain",
        ".in-addr.arpa",
        ".ip6.arpa",
        ".corp",
    };

    private static readonly string[] DohCanaryAndBootstrapHosts =
    {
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
        "freedns.controld.com",
    };

    private static readonly string[] GoogleSafeSearchDomains = BuildGoogleSafeSearchDomains();

    private static readonly string[] BingSafeSearchDomains =
    {
        "www.bing.com",
        "bing.com",
        "cn.bing.com",
    };

    private static readonly string[] DuckDuckGoSafeSearchDomains =
    {
        "duckduckgo.com",
        "www.duckduckgo.com",
        "start.duckduckgo.com",
    };

    private static readonly string[] YouTubeDomains =
    {
        "www.youtube.com",
        "m.youtube.com",
        "youtubei.googleapis.com",
        "youtube.googleapis.com",
        "www.youtube-nocookie.com",
    };

    public static readonly IReadOnlyDictionary<string, string[]> CategoryDomains =
        new Dictionary<string, string[]>(StringComparer.OrdinalIgnoreCase)
        {
            ["social_media"] = new[]
            {
                "tiktok.com", "tiktokcdn.com", "tiktokv.com",
                "instagram.com", "cdninstagram.com",
                "snapchat.com", "sc-cdn.net", "snap-dev.net",
                "facebook.com", "fbcdn.net", "messenger.com",
                "threads.net",
                "reddit.com", "redd.it", "redditmedia.com", "redditstatic.com",
                "x.com", "twitter.com", "twimg.com",
                "discord.com", "discordapp.com", "discord.gg",
                "pinterest.com", "tumblr.com", "bereal.com",
            },
            ["gaming"] = new[]
            {
                "roblox.com", "rbxcdn.com",
                "steampowered.com", "steamcommunity.com", "steamstatic.com",
                "epicgames.com", "fortnite.com",
                "twitch.tv", "ttvnw.net",
                "poki.com", "crazygames.com", "coolmathgames.com", "miniclip.com",
                "chess.com", "lichess.org", "minecraft.net", "xboxlive.com",
                "ea.com", "battle.net", "riotgames.com", "leagueoflegends.com",
            },
            ["video_streaming"] = new[]
            {
                "youtube.com", "youtu.be", "ytimg.com", "googlevideo.com",
                "netflix.com", "nflxvideo.net", "nflxso.net",
                "hulu.com", "disneyplus.com", "primevideo.com",
                "kick.com", "rumble.com", "vimeo.com", "dailymotion.com", "crunchyroll.com",
            },
            ["gambling"] = new[]
            {
                "bet365.com", "draftkings.com", "fanduel.com", "betway.com",
                "pokerstars.com", "888casino.com", "888sport.com",
                "williamhill.com", "paddypower.com", "betfair.com",
                "ladbrokes.com", "coral.co.uk", "skybet.com", "unibet.com",
                "stake.com", "roobet.com", "bovada.lv",
            },
            ["ai_companions"] = new[]
            {
                "character.ai", "beta.character.ai",
                "chai-research.com", "chai.ml",
                "replika.com", "replika.ai",
                "janitorai.com", "crushon.ai", "candy.ai", "spicychat.ai",
                "talkie-ai.com", "polybuzz.ai",
            },
            ["adult"] = new[]
            {
                "pornhub.com", "xvideos.com", "xnxx.com", "xhamster.com",
                "redtube.com", "youporn.com", "onlyfans.com", "chaturbate.com",
                "stripchat.com", "cam4.com", "bongacams.com", "rule34.xxx",
            },
            ["malware_phishing"] = new[]
            {
                "testsafebrowsing.appspot.com",
                "malware.testing.google.test",
            },
        };

    private static readonly DomainTrie CaptiveAndLocalTrie = BuildTrie(CaptivePortalAndLocalExact, stripWww: false);
    private static readonly DomainTrie DohCanaryTrie = BuildTrie(DohCanaryAndBootstrapHosts, stripWww: false);
    private static readonly HashSet<string> GoogleSafeSearchSet = new(GoogleSafeSearchDomains, StringComparer.OrdinalIgnoreCase);
    private static readonly HashSet<string> BingSafeSearchSet = new(BingSafeSearchDomains, StringComparer.OrdinalIgnoreCase);
    private static readonly HashSet<string> DuckDuckGoSafeSearchSet = new(DuckDuckGoSafeSearchDomains, StringComparer.OrdinalIgnoreCase);
    private static readonly HashSet<string> YouTubeSet = new(YouTubeDomains, StringComparer.OrdinalIgnoreCase);

    public static bool IsLocalOrCaptivePortal(string qname)
    {
        var normalized = DomainTrie.NormalizeDomain(qname, stripWww: false);
        if (string.IsNullOrEmpty(normalized) || !normalized.Contains('.'))
            return true;

        foreach (var suffix in LocalSuffixes)
        {
            if (normalized.EndsWith(suffix, StringComparison.Ordinal))
                return true;
        }

        return CaptiveAndLocalTrie.Matches(normalized);
    }

    public static bool IsDohCanaryOrBootstrap(string qname) => DohCanaryTrie.Matches(qname);

    public static string? TryGetSafeSearchTarget(string qname, bool safeSearchEnabled, string? youtubeMode)
    {
        var normalized = DomainTrie.NormalizeDomain(qname, stripWww: false);
        if (string.IsNullOrEmpty(normalized))
            return null;

        if (safeSearchEnabled)
        {
            if (GoogleSafeSearchSet.Contains(normalized))
                return "forcesafesearch.google.com";
            if (BingSafeSearchSet.Contains(normalized))
                return "strict.bing.com";
            if (DuckDuckGoSafeSearchSet.Contains(normalized))
                return "safe.duckduckgo.com";
        }

        var mode = (youtubeMode ?? "off").Trim().ToLowerInvariant();
        if (YouTubeSet.Contains(normalized))
        {
            if (mode == "moderate")
                return "restrictmoderate.youtube.com";
            if (mode == "strict")
                return "restrict.youtube.com";
        }

        return null;
    }

    private static DomainTrie BuildTrie(IEnumerable<string> hosts, bool stripWww)
    {
        var trie = new DomainTrie();
        foreach (var host in hosts)
            trie.Add(host, stripWww);
        return trie;
    }

    private static string[] BuildGoogleSafeSearchDomains()
    {
        var tlds = new[]
        {
            "google.com", "google.co.uk", "google.ca", "google.com.au", "google.de",
            "google.fr", "google.es", "google.it", "google.nl", "google.be",
            "google.ch", "google.at", "google.se", "google.no", "google.dk",
            "google.fi", "google.ie", "google.co.nz", "google.co.za", "google.co.in",
            "google.co.jp", "google.com.br", "google.com.mx", "google.pl", "google.pt",
        };
        var result = new List<string>(tlds.Length * 2);
        foreach (var tld in tlds)
        {
            result.Add(tld);
            result.Add("www." + tld);
        }
        return result.ToArray();
    }
}
