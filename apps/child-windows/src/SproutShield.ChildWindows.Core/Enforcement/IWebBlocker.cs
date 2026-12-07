using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Enforcement;

/// <summary>
/// Enforces web rules by blocking/allowing hosts.
/// </summary>
public interface IWebBlocker
{
    bool IsAvailable { get; }
    EnforcementResult ApplyRules(IReadOnlyList<WebRule> rules);
    EnforcementResult ApplyPolicy(Policy policy) => ApplyRules(policy.WebRules);
    ProtectionStatus? GetProtectionStatus(bool parentPinSet) => null;
    void DisableProtection() => ApplyRules(Array.Empty<WebRule>());
}
