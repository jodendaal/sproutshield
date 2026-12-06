namespace SproutShield.ChildWindows.Core.ML;

public enum TriageGateDecision
{
    Proceed,
    SkipCachedSuppressed,
    SkipCachedAlerted,
    CooldownFallback,
}

/// <summary>
/// Controls LLM triage deduplication and rate limiting per app source and content fingerprint
/// so low-risk benign pre-screens cannot starve high-risk alerts across switching windows.
/// </summary>
public sealed class LlmTriageGate
{
    private const int MaxCachedFingerprints = 256;

    private readonly Dictionary<string, (DateTimeOffset TriagedAt, bool AlertCreated)> _triagedFingerprints =
        new(StringComparer.Ordinal);
    private readonly Dictionary<string, DateTimeOffset> _lastLowRiskTriageAt =
        new(StringComparer.OrdinalIgnoreCase);

    public TriageGateDecision Evaluate(
        string source,
        string fingerprint,
        float risk,
        float actionableThreshold,
        TimeSpan cooldown,
        DateTimeOffset now)
    {
        var fpKey = $"{source.ToLowerInvariant()}|{fingerprint}";
        var fpTtl = TimeSpan.FromSeconds(Math.Clamp(cooldown.TotalSeconds * 4.0, 120.0, 600.0));

        if (_triagedFingerprints.TryGetValue(fpKey, out var cached))
        {
            if (now - cached.TriagedAt < fpTtl)
            {
                if (cached.AlertCreated)
                    return TriageGateDecision.SkipCachedAlerted;
                if (risk < actionableThreshold)
                    return TriageGateDecision.SkipCachedSuppressed;
            }
            else
            {
                _triagedFingerprints.Remove(fpKey);
            }
        }

        if (risk < actionableThreshold &&
            _lastLowRiskTriageAt.TryGetValue(source, out var lastAt) &&
            now - lastAt < cooldown)
        {
            return TriageGateDecision.CooldownFallback;
        }

        return TriageGateDecision.Proceed;
    }

    public void Record(string source, string fingerprint, bool alertCreated, DateTimeOffset now)
    {
        var fpKey = $"{source.ToLowerInvariant()}|{fingerprint}";
        _triagedFingerprints[fpKey] = (now, alertCreated);
        _lastLowRiskTriageAt[source] = now;

        if (_triagedFingerprints.Count > MaxCachedFingerprints)
        {
            var oldestKey = _triagedFingerprints.MinBy(kv => kv.Value.TriagedAt).Key;
            if (oldestKey is not null)
                _triagedFingerprints.Remove(oldestKey);
        }
    }
}
