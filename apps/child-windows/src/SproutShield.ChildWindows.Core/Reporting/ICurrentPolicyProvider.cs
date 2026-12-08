using SproutShield.ChildWindows.Core.Models;

namespace SproutShield.ChildWindows.Core.Reporting;

/// <summary>
/// Provides the most recent device policy known to the agent.
/// </summary>
public interface ICurrentPolicyProvider
{
    /// <summary>
    /// Returns the current policy; never null.
    /// </summary>
    Policy GetCurrentPolicy();

    /// <summary>
    /// Updates the current policy.
    /// </summary>
    void UpdatePolicy(Policy? policy);
}

/// <summary>
/// Mutable holder for the current policy, updated by the worker that syncs policy.
/// </summary>
public sealed class CurrentPolicyProvider : ICurrentPolicyProvider
{
    private Policy _policy = new();

    public Policy GetCurrentPolicy() => _policy;

    public void UpdatePolicy(Policy? policy)
    {
        _policy = policy ?? new Policy();
    }
}
