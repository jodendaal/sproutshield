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
    private sealed record CompiledScheduleDns(ScheduleRoutine Routine, DomainTrie BlockedTrie);

    private readonly DomainTrie _allowTrie;
    private readonly DomainTrie _blockTrie;
    private readonly DomainTrie _controlPlaneTrie;
    private readonly Dictionary<string, DomainTrie> _categoryTries;
    private readonly List<CompiledScheduleDns> _scheduleRules;
    private readonly WebFilteringSettings _settings;
    private readonly ScreenTimeSettings _screenTime;

    private DnsPolicyEvaluator(
        DomainTrie allowTrie,
        DomainTrie blockTrie,
        DomainTrie controlPlaneTrie,
        Dictionary<string, DomainTrie> categoryTries,
        List<CompiledScheduleDns> scheduleRules,
        WebFilteringSettings settings,
        ScreenTimeSettings screenTime)
    {
        _allowTrie = allowTrie;
        _blockTrie = blockTrie;
        _controlPlaneTrie = controlPlaneTrie;
        _categoryTries = categoryTries;
        _scheduleRules = scheduleRules;
        _settings = settings;
        _screenTime = screenTime;
    }

    public WebFilteringSettings Settings => _settings;

    public static DnsPolicyEvaluator Compile(Policy policy, string? controlPlaneHost = null)
    {
        ArgumentNullException.ThrowIfNull(policy);

        var allowTrie = new DomainTrie();
        var blockTrie = new DomainTrie();
        var controlPlaneTrie = new DomainTrie();

        if (!string.IsNullOrWhiteSpace(controlPlaneHost))
        {
            var host = controlPlaneHost.Trim().ToLowerInvariant();
            if (host != "localhost" && !System.Net.IPAddress.TryParse(host, out _))
                controlPlaneTrie.Add(host, stripWww: false);
        }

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

        var st = policy.ScreenTime ?? new ScreenTimeSettings();
        var compiledSchedules = new List<CompiledScheduleDns>();
        foreach (var routine in st.Schedules)
        {
            if (!routine.Enabled)
                continue;

            var scheduleTrie = new DomainTrie();
            foreach (var domain in routine.BlockedDomains)
            {
                if (!string.IsNullOrWhiteSpace(domain))
                    scheduleTrie.Add(domain, stripWww: true);
            }
            foreach (var cat in routine.BlockedCategories)
            {
                if (WebCategoryCatalog.CategoryDomains.TryGetValue(cat, out var domains))
                {
                    foreach (var d in domains)
                        scheduleTrie.Add(d, stripWww: true);
                }
            }
            compiledSchedules.Add(new CompiledScheduleDns(routine, scheduleTrie));
        }

        return new DnsPolicyEvaluator(allowTrie, blockTrie, controlPlaneTrie, categoryTries, compiledSchedules, wf, st);
    }

    public DnsDecision Evaluate(string qname, ushort qtype) =>
        Evaluate(qname, qtype, DateTimeOffset.UtcNow, DateTime.Now);

    public DnsDecision Evaluate(string qname, ushort qtype, DateTimeOffset utcNow, DateTime localNow)
    {
        var normalized = DomainTrie.NormalizeDomain(qname, stripWww: false);

        // 1. Local / captive-portal domains never go through filtering rules or protective DoH.
        if (WebCategoryCatalog.IsLocalOrCaptivePortal(normalized))
            return new DnsDecision(DnsDecisionKind.BypassUpstream, "local_or_captive", null, "clean", _settings.LocalDnsServer);

        // 2. Always exempt the SproutShield control-plane host so a paused device can still receive unpause policies.
        if (_controlPlaneTrie.Matches(normalized))
            return new DnsDecision(DnsDecisionKind.AllowClean, "control_plane", null, "clean", _settings.LocalDnsServer);

        // 3. Instant 1-tap internet pause.
        if (ScreenTimeEvaluator.IsInternetPaused(_screenTime, utcNow))
            return new DnsDecision(DnsDecisionKind.BlockNxDomain, "internet_paused");

        // 4. Active recurring screen-time schedules.
        foreach (var compiled in _scheduleRules)
        {
            if (!ScreenTimeEvaluator.IsScheduleActive(compiled.Routine, localNow))
                continue;

            if (string.Equals(compiled.Routine.Mode, "pause_internet", StringComparison.OrdinalIgnoreCase))
            {
                if (!_allowTrie.Matches(normalized))
                    return new DnsDecision(DnsDecisionKind.BlockNxDomain, $"schedule:{compiled.Routine.Name}");
            }
            else if (compiled.BlockedTrie.Matches(normalized) && !_allowTrie.Matches(normalized))
            {
                return new DnsDecision(DnsDecisionKind.BlockNxDomain, $"schedule:{compiled.Routine.Name}");
            }
        }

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
