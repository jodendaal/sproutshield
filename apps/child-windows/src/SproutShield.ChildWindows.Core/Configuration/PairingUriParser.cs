namespace SproutShield.ChildWindows.Core.Configuration;

public sealed record ParsedPairingUri(string Code, string? ServerUrl);

/// <summary>
/// Parses deep-link activation URIs such as sproutshield://pair?code=ABC123&server=https%3A%2F%2F...
/// </summary>
public static class PairingUriParser
{
    public static bool TryParse(string? rawUri, out ParsedPairingUri parsed)
    {
        parsed = default!;
        if (string.IsNullOrWhiteSpace(rawUri))
            return false;

        if (!Uri.TryCreate(rawUri.Trim(), UriKind.Absolute, out var uri))
            return false;

        if (!string.Equals(uri.Scheme, "sproutshield", StringComparison.OrdinalIgnoreCase))
            return false;

        if (!string.Equals(uri.Host, "pair", StringComparison.OrdinalIgnoreCase))
            return false;

        string? code = null;
        string? server = null;

        var query = uri.Query.TrimStart('?');
        foreach (var part in query.Split('&', StringSplitOptions.RemoveEmptyEntries))
        {
            var idx = part.IndexOf('=');
            var key = Uri.UnescapeDataString(idx >= 0 ? part[..idx] : part).Trim().ToLowerInvariant();
            var value = idx >= 0 ? Uri.UnescapeDataString(part[(idx + 1)..]).Trim() : string.Empty;
            if (key == "code" && !string.IsNullOrEmpty(value))
                code = value.ToUpperInvariant();
            else if (key == "server" && !string.IsNullOrEmpty(value))
                server = value.TrimEnd('/');
        }

        if (string.IsNullOrWhiteSpace(code))
            return false;

        parsed = new ParsedPairingUri(code, server);
        return true;
    }
}
