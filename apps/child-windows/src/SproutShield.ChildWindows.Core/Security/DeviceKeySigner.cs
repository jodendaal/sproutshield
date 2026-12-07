using System.Security.Cryptography;
using System.Text;

namespace SproutShield.ChildWindows.Core.Security;

public sealed record DeviceKeyMaterial(string PrivateKeyPkcs8Base64, string PublicKeySpkiBase64);

/// <summary>
/// Generates an ECDSA P-256 device identity keypair and signs per-request
/// Proof-of-Possession headers (<c>X-Device-Proof</c>).
/// </summary>
public static class DeviceKeySigner
{
    public static DeviceKeyMaterial GenerateKeyPair()
    {
        using var ecdsa = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var priv = Convert.ToBase64String(ecdsa.ExportPkcs8PrivateKey());
        var pub = Convert.ToBase64String(ecdsa.ExportSubjectPublicKeyInfo());
        return new DeviceKeyMaterial(priv, pub);
    }

    public static string SignProof(
        string privateKeyPkcs8Base64,
        string method,
        string path,
        string token,
        long? timestampSeconds = null,
        string? nonce = null)
    {
        if (string.IsNullOrWhiteSpace(privateKeyPkcs8Base64))
            throw new ArgumentException("Private key is required.", nameof(privateKeyPkcs8Base64));

        var ts = timestampSeconds ?? DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        var n = string.IsNullOrEmpty(nonce)
            ? Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant()
            : nonce;

        var message = BuildSignedMessage(method, path, ts, n, token);
        using var ecdsa = ECDsa.Create();
        ecdsa.ImportPkcs8PrivateKey(Convert.FromBase64String(privateKeyPkcs8Base64), out _);
        var derSig = ecdsa.SignData(message, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
        return $"{ts}.{n}.{Base64UrlEncode(derSig)}";
    }

    public static byte[] BuildSignedMessage(
        string method,
        string path,
        long timestampSeconds,
        string nonce,
        string token)
    {
        var tokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(token))).ToLowerInvariant();
        var payload = $"{method.ToUpperInvariant()}\n{path}\n{timestampSeconds}\n{nonce}\n{tokenHash}";
        return Encoding.UTF8.GetBytes(payload);
    }

    public static bool VerifyProof(
        string publicKeySpkiBase64,
        string proofHeader,
        string method,
        string path,
        string token)
    {
        var parts = proofHeader.Split('.');
        if (parts.Length != 3 || !long.TryParse(parts[0], out var ts))
            return false;

        var message = BuildSignedMessage(method, path, ts, parts[1], token);
        var sigBytes = Base64UrlDecode(parts[2]);
        using var ecdsa = ECDsa.Create();
        ecdsa.ImportSubjectPublicKeyInfo(Convert.FromBase64String(publicKeySpkiBase64), out _);
        return ecdsa.VerifyData(message, sigBytes, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
    }

    private static string Base64UrlEncode(byte[] bytes) =>
        Convert.ToBase64String(bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_');

    private static byte[] Base64UrlDecode(string value)
    {
        var s = value.Replace('-', '+').Replace('_', '/');
        var pad = (4 - (s.Length % 4)) % 4;
        if (pad > 0)
            s = s.PadRight(s.Length + pad, '=');
        return Convert.FromBase64String(s);
    }
}
