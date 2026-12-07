using System.IO.Pipes;
using System.Text;
using System.Text.Json;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public sealed record WebBlockToastMessage(string Domain, string Reason);

/// <summary>
/// Lightweight local Named Pipe channel used by the Windows Service (LocalSystem) to
/// ask the interactive Tray process to display a friendly block notification, plus a
/// pipe for forwarding protocol activation links (sproutshield://pair?...).
/// </summary>
public static class LocalTrayPipe
{
    public const string BlockToastPipeName = "SproutShield.WebBlockToast";
    public const string UriActivationPipeName = "SproutShield.TrayUriActivation";

    public static async Task TrySendBlockToastAsync(string domain, string reason, CancellationToken cancellationToken = default)
    {
        try
        {
            var payload = JsonSerializer.Serialize(new WebBlockToastMessage(domain, reason));
            await TryWriteLineAsync(BlockToastPipeName, payload, timeoutMs: 120, cancellationToken);
        }
        catch
        {
            // Tray may not be logged in; ignore cleanly
        }
    }

    public static async Task<bool> TrySendUriActivationAsync(string uri, CancellationToken cancellationToken = default)
    {
        try
        {
            return await TryWriteLineAsync(UriActivationPipeName, uri, timeoutMs: 500, cancellationToken);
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
        await using var writer = new StreamWriter(client, Encoding.UTF8, leaveOpen: true);
        await writer.WriteLineAsync(line.AsMemory(), timeoutCts.Token);
        await writer.FlushAsync(timeoutCts.Token);
        return true;
    }
}
