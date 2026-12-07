using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public enum DnsDecisionKind
{
    BypassUpstream,
    BlockNxDomain,
    BlockHttpsNoData,
    AllowClean,
    SafeSearchRewrite,
    ForwardProtective,
}

public readonly record struct DnsDecision(
    DnsDecisionKind Kind,
    string? Reason = null,
    string? TargetCname = null,
    string DnsProfile = "family",
    string? LocalDnsServer = null);

/// <summary>
/// Immutable compiled policy matcher evaluated on every intercepted DNS query.
/// </summary>
public sealed class DnsPolicyEvaluator
{
    private readonly DomainTrie _allowTrie;
    private readonly DomainTrie _blockTrie;
    private readonly Dictionary<string, DomainTrie> _categoryTries;
    private readonly WebFilteringSettings _settings;

    private DnsPolicyEvaluator(
        DomainTrie allowTrie,
        DomainTrie blockTrie,
        Dictionary<string, DomainTrie> categoryTries,
        WebFilteringSettings settings)
    {
        _allowTrie = allowTrie;
        _blockTrie = blockTrie;
        _categoryTries = categoryTries;
        _settings = settings;
    }

    public WebFilteringSettings Settings => _settings;

    public static DnsPolicyEvaluator Compile(Policy policy)
    {
        ArgumentNullException.ThrowIfNull(policy);

        var allowTrie = new DomainTrie();
        var blockTrie = new DomainTrie();

        foreach (var rule in policy.WebRules)
        {
            if (string.IsNullOrWhiteSpace(rule.Host))
                continue;

            if (string.Equals(rule.Action, "allow", StringComparison.OrdinalIgnoreCase))
                allowTrie.Add(rule.Host, stripWww: true);
            else if (string.Equals(rule.Action, "block", StringComparison.OrdinalIgnoreCase))
                blockTrie.Add(rule.Host, stripWww: true);
        }

        // Also honour flat web rules if a caller passes an unmerged Policy object directly.
        foreach (var rule in policy.Rules)
        {
            if (!string.Equals(rule.Type, "web", StringComparison.OrdinalIgnoreCase) || string.IsNullOrWhiteSpace(rule.Target))
                continue;

            if (string.Equals(rule.Action, "allow", StringComparison.OrdinalIgnoreCase))
                allowTrie.Add(rule.Target, stripWww: true);
            else if (string.Equals(rule.Action, "block", StringComparison.OrdinalIgnoreCase))
                blockTrie.Add(rule.Target, stripWww: true);
        }

        var wf = policy.WebFiltering ?? new WebFilteringSettings();
        var categoryTries = new Dictionary<string, DomainTrie>(StringComparer.OrdinalIgnoreCase);
        foreach (var cat in wf.BlockedCategories ?? Enumerable.Empty<string>())
        {
            if (WebCategoryCatalog.CategoryDomains.TryGetValue(cat, out var domains))
            {
                var trie = new DomainTrie();
                foreach (var d in domains)
                    trie.Add(d, stripWww: true);
                categoryTries[cat] = trie;
            }
        }

        return new DnsPolicyEvaluator(allowTrie, blockTrie, categoryTries, wf);
    }

    public DnsDecision Evaluate(string qname, ushort qtype)
    {
        var normalized = DomainTrie.NormalizeDomain(qname, stripWww: false);

        // 1. Local / captive-portal domains never go through filtering rules or protective DoH.
        if (WebCategoryCatalog.IsLocalOrCaptivePortal(normalized))
            return new DnsDecision(DnsDecisionKind.BypassUpstream, "local_or_captive", null, "clean", _settings.LocalDnsServer);

        if (!_settings.Enabled)
            return new DnsDecision(DnsDecisionKind.BypassUpstream, "filtering_disabled", null, "clean", _settings.LocalDnsServer);

        // 2. Suppress browser DoH canaries & external public DoH bootstrap domains when guard is enabled.
        if (_settings.BlockDohBypass && WebCategoryCatalog.IsDohCanaryOrBootstrap(normalized))
            return new DnsDecision(DnsDecisionKind.BlockNxDomain, "doh_bypass_guard");

        // 3. Explicit parent allow rules take top priority over block rules, categories, and Family DNS.
        if (_allowTrie.Matches(normalized))
            return new DnsDecision(DnsDecisionKind.AllowClean, "explicit_allow", null, "clean");

        // 4. Explicit parent block domains.
        if (_blockTrie.FindMatch(normalized) is { } matchedBlock)
            return new DnsDecision(DnsDecisionKind.BlockNxDomain, $"blocked_domain:{matchedBlock}");

        // 5. Compact local category packs.
        foreach (var (category, trie) in _categoryTries)
        {
            if (trie.Matches(normalized))
                return new DnsDecision(DnsDecisionKind.BlockNxDomain, $"category:{category}");
        }

        // 6. SafeSearch / YouTube Restricted Mode rewrites (+ HTTPS/SVCB RR suppression to avoid ipv4hint bypass).
        var rewriteTarget = WebCategoryCatalog.TryGetSafeSearchTarget(
            normalized,
            _settings.SafesearchEnabled,
            _settings.YoutubeRestrictedMode);
        if (rewriteTarget is not null)
        {
            if (qtype is DnsWireCodec.TypeHttps or DnsWireCodec.TypeSvcb)
                return new DnsDecision(DnsDecisionKind.BlockHttpsNoData, "safesearch_svcb_suppress", rewriteTarget);
            return new DnsDecision(DnsDecisionKind.SafeSearchRewrite, "safesearch", rewriteTarget);
        }

        // 7. Forward remaining public domains to the configured local DNS (if reachable) or Cloudflare profile.
        var profile = string.IsNullOrWhiteSpace(_settings.DnsProfile)
            ? "family"
            : _settings.DnsProfile.Trim().ToLowerInvariant();
        if (profile == "off")
            return new DnsDecision(DnsDecisionKind.BypassUpstream, "profile_off", null, "clean", _settings.LocalDnsServer);

        return new DnsDecision(DnsDecisionKind.ForwardProtective, null, null, profile, _settings.LocalDnsServer);
    }
}
