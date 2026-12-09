using System.IO.Pipes;
using System.Runtime.Versioning;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Logging;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public sealed record WebBlockToastMessage(string Domain, string Reason);

public sealed record AppBlockNoticeMessage(string AppName, string? Reason);

/// <summary>
/// Lightweight local Named Pipe channel used by the Windows Service (LocalSystem) to
/// ask the interactive Tray process to display a friendly block notification, plus a
/// pipe for forwarding protocol activation links (sproutshield://pair?...).
/// </summary>
public static class LocalTrayPipe
{
    public const string BlockToastPipeName = "SproutShield.WebBlockToast";
    public const string AppBlockNoticePipeName = "SproutShield.AppBlockNotice";
    public const string ServiceSyncPolicyPipeName = "SproutShield.ServiceSyncPolicy";
    public const string UriActivationPipeName = "SproutShield.TrayUriActivation";

    /// <summary>
    /// Creates an inbound pipe server stream that explicitly grants the LocalSystem service
    /// (Session 0) write access alongside the interactive user and local administrators.
    /// </summary>
    [SupportedOSPlatform("windows")]
    public static NamedPipeServerStream CreateServerStream(
        string pipeName,
        int maxNumberOfServerInstances = NamedPipeServerStream.MaxAllowedServerInstances)
    {
        var security = new PipeSecurity();
        using var identity = WindowsIdentity.GetCurrent();
        if (identity.User is not null)
        {
            security.AddAccessRule(new PipeAccessRule(
                identity.User,
                PipeAccessRights.FullControl,
                AccessControlType.Allow));
        }

        security.AddAccessRule(new PipeAccessRule(
            new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
            PipeAccessRights.ReadWrite,
            AccessControlType.Allow));

        security.AddAccessRule(new PipeAccessRule(
            new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null),
            PipeAccessRights.FullControl,
            AccessControlType.Allow));

        return NamedPipeServerStreamAcl.Create(
            pipeName,
            PipeDirection.In,
            maxNumberOfServerInstances,
            PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous,
            inBufferSize: 4096,
            outBufferSize: 4096,
            security);
    }

    /// <summary>
    /// Creates an inbound pipe server stream hosted by the Windows Service (LocalSystem)
    /// that allows interactive users in the Tray process to trigger a read-only policy sync.
    /// </summary>
    [SupportedOSPlatform("windows")]
    public static NamedPipeServerStream CreateServiceServerStream(
        string pipeName,
        int maxNumberOfServerInstances = NamedPipeServerStream.MaxAllowedServerInstances)
    {
        var security = new PipeSecurity();
        security.AddAccessRule(new PipeAccessRule(
            new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
            PipeAccessRights.FullControl,
            AccessControlType.Allow));
        security.AddAccessRule(new PipeAccessRule(
            new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null),
            PipeAccessRights.FullControl,
            AccessControlType.Allow));
        security.AddAccessRule(new PipeAccessRule(
            new SecurityIdentifier(WellKnownSidType.InteractiveSid, null),
            PipeAccessRights.ReadWrite,
            AccessControlType.Allow));

        return NamedPipeServerStreamAcl.Create(
            pipeName,
            PipeDirection.In,
            maxNumberOfServerInstances,
            PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous,
            inBufferSize: 1024,
            outBufferSize: 1024,
            security);
    }

    public static Task TrySendBlockToastAsync(
        string domain,
        string reason,
        ILogger? logger = null,
        CancellationToken cancellationToken = default) =>
        TrySendBlockToastToPipeAsync(BlockToastPipeName, domain, reason, logger, cancellationToken);

    internal static async Task<bool> TrySendBlockToastToPipeAsync(
        string pipeName,
        string domain,
        string reason,
        ILogger? logger = null,
        CancellationToken cancellationToken = default)
    {
        try
        {
            var payload = JsonSerializer.Serialize(new WebBlockToastMessage(domain, reason));
            return await TryWriteLineAsync(pipeName, payload, timeoutMs: 1000, cancellationToken);
        }
        catch (Exception ex) when (ex is OperationCanceledException or TimeoutException)
        {
            logger?.LogDebug("Timed out sending block toast for {Domain} (tray may not be signed in).", domain);
            return false;
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Failed to send block toast for {Domain} over local pipe.", domain);
            return false;
        }
    }

    public static Task TrySendAppBlockNoticeAsync(
        string appName,
        string? reason,
        ILogger? logger = null,
        CancellationToken cancellationToken = default) =>
        TrySendAppBlockNoticeToPipeAsync(AppBlockNoticePipeName, appName, reason, logger, cancellationToken);

    internal static async Task<bool> TrySendAppBlockNoticeToPipeAsync(
        string pipeName,
        string appName,
        string? reason,
        ILogger? logger = null,
        CancellationToken cancellationToken = default)
    {
        try
        {
            var payload = JsonSerializer.Serialize(new AppBlockNoticeMessage(appName, reason));
            return await TryWriteLineAsync(pipeName, payload, timeoutMs: 1000, cancellationToken);
        }
        catch (Exception ex) when (ex is OperationCanceledException or TimeoutException)
        {
            logger?.LogDebug("Timed out sending app block notice for {AppName} (tray may not be signed in).", appName);
            return false;
        }
        catch (Exception ex)
        {
            logger?.LogWarning(ex, "Failed to send app block notice for {AppName} over local pipe.", appName);
            return false;
        }
    }

    public static Task<bool> TryRequestServicePolicySyncAsync(
        ILogger? logger = null,
        CancellationToken cancellationToken = default) =>
        TryRequestServicePolicySyncToPipeAsync(ServiceSyncPolicyPipeName, logger, cancellationToken);

    internal static async Task<bool> TryRequestServicePolicySyncToPipeAsync(
        string pipeName,
        ILogger? logger = null,
        CancellationToken cancellationToken = default)
    {
        try
        {
            return await TryWriteLineAsync(pipeName, "sync", timeoutMs: 1500, cancellationToken);
        }
        catch (Exception ex) when (ex is OperationCanceledException or TimeoutException)
        {
            logger?.LogDebug("Timed out requesting immediate policy sync from service.");
            return false;
        }
        catch (Exception ex)
        {
            logger?.LogDebug(ex, "Failed to request immediate policy sync from service over local pipe.");
            return false;
        }
    }

    public static async Task<bool> TrySendUriActivationAsync(string uri, CancellationToken cancellationToken = default)
    {
        try
        {
            return await TryWriteLineAsync(UriActivationPipeName, uri, timeoutMs: 1000, cancellationToken);
        }
        catch
        {
            return false;
        }
    }

    private static async Task<bool> TryWriteLineAsync(
        string pipeName,
        string line,
        int timeoutMs,
        CancellationToken cancellationToken)
    {
        using var client = new NamedPipeClientStream(".", pipeName, PipeDirection.Out, PipeOptions.Asynchronous);
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeoutCts.CancelAfter(timeoutMs);
        await client.ConnectAsync(timeoutCts.Token);
        var payload = Encoding.UTF8.GetBytes(line + "\n");
        await client.WriteAsync(payload, timeoutCts.Token);
        return true;
    }
}
