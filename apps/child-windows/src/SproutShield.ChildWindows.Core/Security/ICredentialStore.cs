namespace SproutShield.ChildWindows.Core.Security;

/// <summary>
/// Stores and retrieves the device's pairing credentials.
/// Production implementations use DPAPI or Windows Credential Manager.
/// </summary>
public interface ICredentialStore
{
    Task SaveAsync(CredentialSet credentials, CancellationToken cancellationToken = default);
    Task<CredentialSet?> LoadAsync(CancellationToken cancellationToken = default);
    Task ClearAsync(CancellationToken cancellationToken = default);
    bool IsAvailable { get; }
}

/// <summary>
/// The persisted pairing result for this device.
/// </summary>
public sealed class CredentialSet
{
    public string DeviceId { get; set; } = string.Empty;
    public string AccessToken { get; set; } = string.Empty;
    public string RefreshToken { get; set; } = string.Empty;
    public string FamilyId { get; set; } = string.Empty;
    public string PrivateKeyPkcs8 { get; set; } = string.Empty;
    public string PublicKeySpki { get; set; } = string.Empty;
}
