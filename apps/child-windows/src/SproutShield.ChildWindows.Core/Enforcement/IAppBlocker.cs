using SproutShield.ChildWindows.Core.Models;
using SproutShield.ChildWindows.Core.Reporting;

namespace SproutShield.ChildWindows.Core.Enforcement;

/// <summary>
/// Enforces application rules by blocking/allowing processes.
/// </summary>
public interface IAppBlocker
{
    bool IsAvailable { get; }
    EnforcementResult Enforce(IReadOnlyList<AppRule> rules);

    EnforcementResult EnforcePolicy(
        Policy policy,
        DailyUsageSnapshot? dailyUsage = null,
        DateTimeOffset? utcNow = null,
        DateTime? localNow = null) => Enforce(policy.AppRules);
}
