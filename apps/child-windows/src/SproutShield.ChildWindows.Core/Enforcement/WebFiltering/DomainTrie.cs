namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

/// <summary>
/// Thread-safe, immutable-once-built reversed-label domain trie for exact + subdomain matching.
/// For example, adding "example.com" matches "example.com", "www.example.com", and
/// "a.b.example.com", but does not match "badexample.com".
/// </summary>
public sealed class DomainTrie
{
    private sealed class Node
    {
        public Dictionary<string, Node>? Children;
        public bool IsTerminal;
    }

    private readonly Node _root = new();

    public bool IsEmpty { get; private set; } = true;

    public void Add(string rawDomain, bool stripWww = true)
    {
        var normalized = NormalizeDomain(rawDomain, stripWww);
        if (string.IsNullOrEmpty(normalized))
            return;

        var labels = normalized.Split('.');
        var current = _root;
        for (var i = labels.Length - 1; i >= 0; i--)
        {
            var label = labels[i];
            if (string.IsNullOrEmpty(label))
                continue;
            current.Children ??= new Dictionary<string, Node>(StringComparer.Ordinal);
            if (!current.Children.TryGetValue(label, out var next))
            {
                next = new Node();
                current.Children[label] = next;
            }
            current = next;
        }
        current.IsTerminal = true;
        IsEmpty = false;
    }

    public string? FindMatch(string rawQueryDomain)
    {
        if (IsEmpty)
            return null;

        var normalized = NormalizeDomain(rawQueryDomain, stripWww: false);
        if (string.IsNullOrEmpty(normalized))
            return null;

        var labels = normalized.Split('.');
        var current = _root;
        string? lastMatched = null;
        for (var i = labels.Length - 1; i >= 0; i--)
        {
            var label = labels[i];
            if (current.Children is null || !current.Children.TryGetValue(label, out var next))
                break;

            current = next;
            if (current.IsTerminal)
            {
                lastMatched = string.Join('.', labels, i, labels.Length - i);
            }
        }
        return lastMatched;
    }

    public bool Matches(string rawQueryDomain) => FindMatch(rawQueryDomain) is not null;

    public static string NormalizeDomain(string? raw, bool stripWww = false)
    {
        if (string.IsNullOrWhiteSpace(raw))
            return string.Empty;

        var host = raw.Trim().ToLowerInvariant();
        if (host.StartsWith("http://", StringComparison.Ordinal))
            host = host[7..];
        else if (host.StartsWith("https://", StringComparison.Ordinal))
            host = host[8..];

        var slash = host.IndexOf('/');
        if (slash >= 0)
            host = host[..slash];

        var colon = host.IndexOf(':');
        if (colon >= 0)
            host = host[..colon];

        if (host.StartsWith("*.", StringComparison.Ordinal))
            host = host[2..];

        host = host.Trim('.');
        if (stripWww && host.StartsWith("www.", StringComparison.Ordinal) && host.Length > 4)
            host = host[4..];

        return host;
    }
}
