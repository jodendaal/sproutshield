using System.Buffers.Binary;
using System.Net;
using System.Net.Sockets;
using System.Text;

namespace SproutShield.ChildWindows.Core.Enforcement.WebFiltering;

public readonly record struct DnsQuestion(
    ushort TransactionId,
    ushort Flags,
    string QName,
    ushort QType,
    ushort QClass,
    int QuestionEndOffset);

/// <summary>
/// Minimal RFC 1035 wire parser and synthetic response builder for local DNS proxying.
/// </summary>
public static class DnsWireCodec
{
    public const ushort TypeA = 1;
    public const ushort TypeCname = 5;
    public const ushort TypeAaaa = 28;
    public const ushort TypeSvcb = 64;
    public const ushort TypeHttps = 65;
    public const ushort TypeAny = 255;

    public const ushort ClassIn = 1;

    public static bool TryParseQuestion(ReadOnlySpan<byte> packet, out DnsQuestion question)
    {
        question = default;
        if (packet.Length < 12)
            return false;

        var id = BinaryPrimitives.ReadUInt16BigEndian(packet[..2]);
        var flags = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(2, 2));
        var qdCount = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(4, 2));
        if (qdCount < 1)
            return false;

        if (!TryReadDomainName(packet, 12, out var qname, out var nextOffset))
            return false;

        if (nextOffset + 4 > packet.Length)
            return false;

        var qtype = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(nextOffset, 2));
        var qclass = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(nextOffset + 2, 2));

        question = new DnsQuestion(id, flags, qname, qtype, qclass, nextOffset + 4);
        return true;
    }

    public static byte[] BuildNxDomainResponse(ReadOnlySpan<byte> requestPacket, DnsQuestion question) =>
        BuildEmptyResponse(requestPacket, question, rcode: 3);

    public static byte[] BuildNoDataResponse(ReadOnlySpan<byte> requestPacket, DnsQuestion question) =>
        BuildEmptyResponse(requestPacket, question, rcode: 0);

    public static byte[] BuildEmptyResponse(ReadOnlySpan<byte> requestPacket, DnsQuestion question, byte rcode)
    {
        var qLen = Math.Min(question.QuestionEndOffset, requestPacket.Length);
        var response = new byte[qLen];
        requestPacket[..qLen].CopyTo(response);

        var flags = SetResponseFlags(question.Flags, rcode);
        BinaryPrimitives.WriteUInt16BigEndian(response.AsSpan(2, 2), flags);
        BinaryPrimitives.WriteUInt16BigEndian(response.AsSpan(4, 2), 1); // QDCOUNT = 1 (Echo single question)
        BinaryPrimitives.WriteUInt16BigEndian(response.AsSpan(6, 2), 0); // ANCOUNT
        BinaryPrimitives.WriteUInt16BigEndian(response.AsSpan(8, 2), 0); // NSCOUNT
        BinaryPrimitives.WriteUInt16BigEndian(response.AsSpan(10, 2), 0); // ARCOUNT
        return response;
    }

    public static byte[] BuildAddressResponse(
        ReadOnlySpan<byte> requestPacket,
        DnsQuestion question,
        IReadOnlyList<IPAddress> addresses,
        uint ttlSeconds = 60)
    {
        var filtered = addresses
            .Where(ip =>
                (question.QType == TypeA && ip.AddressFamily == AddressFamily.InterNetwork) ||
                (question.QType == TypeAaaa && ip.AddressFamily == AddressFamily.InterNetworkV6))
            .ToList();

        if (filtered.Count == 0)
            return BuildNoDataResponse(requestPacket, question);

        var qLen = Math.Min(question.QuestionEndOffset, requestPacket.Length);
        using var ms = new MemoryStream(qLen + filtered.Count * 32);
        ms.Write(requestPacket[..qLen]);

        var recordLen = question.QType == TypeA ? 4 : 16;
        Span<byte> headerTail = stackalloc byte[12];
        foreach (var ip in filtered)
        {
            // Name pointer to question QNAME at offset 12 (0xC00C)
            BinaryPrimitives.WriteUInt16BigEndian(headerTail[..2], 0xC00C);
            BinaryPrimitives.WriteUInt16BigEndian(headerTail.Slice(2, 2), question.QType);
            BinaryPrimitives.WriteUInt16BigEndian(headerTail.Slice(4, 2), ClassIn);
            BinaryPrimitives.WriteUInt32BigEndian(headerTail.Slice(6, 4), ttlSeconds);
            BinaryPrimitives.WriteUInt16BigEndian(headerTail.Slice(10, 2), (ushort)recordLen);
            ms.Write(headerTail);
            ms.Write(ip.GetAddressBytes());
        }

        var buffer = ms.ToArray();
        var flags = SetResponseFlags(question.Flags, rcode: 0);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(2, 2), flags);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(4, 2), 1);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(6, 2), (ushort)filtered.Count);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(8, 2), 0);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(10, 2), 0);
        return buffer;
    }

    public static byte[] BuildEncodedQuery(string domainName, ushort qtype, ushort transactionId = 0x1234)
    {
        var encodedName = EncodeDomainName(domainName);
        var buffer = new byte[12 + encodedName.Length + 4];
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(0, 2), transactionId);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(2, 2), 0x0100); // RD=1
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(4, 2), 1);      // QDCOUNT=1
        encodedName.CopyTo(buffer, 12);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(12 + encodedName.Length, 2), qtype);
        BinaryPrimitives.WriteUInt16BigEndian(buffer.AsSpan(14 + encodedName.Length, 2), ClassIn);
        return buffer;
    }

    public static IReadOnlyList<IPAddress> ExtractAnswerAddresses(ReadOnlySpan<byte> packet, out uint minTtlSeconds)
    {
        minTtlSeconds = 60;
        var results = new List<IPAddress>();
        if (packet.Length < 12)
            return results;

        var qdCount = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(4, 2));
        var anCount = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(6, 2));
        var offset = 12;

        for (var i = 0; i < qdCount; i++)
        {
            if (!TrySkipDomainName(packet, offset, out offset) || offset + 4 > packet.Length)
                return results;
            offset += 4;
        }

        uint? lowestTtl = null;
        for (var i = 0; i < anCount; i++)
        {
            if (!TrySkipDomainName(packet, offset, out offset) || offset + 10 > packet.Length)
                break;

            var rrType = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(offset, 2));
            var ttl = BinaryPrimitives.ReadUInt32BigEndian(packet.Slice(offset + 4, 4));
            var rdLen = BinaryPrimitives.ReadUInt16BigEndian(packet.Slice(offset + 8, 2));
            offset += 10;

            if (offset + rdLen > packet.Length)
                break;

            if ((rrType == TypeA && rdLen == 4) || (rrType == TypeAaaa && rdLen == 16))
            {
                results.Add(new IPAddress(packet.Slice(offset, rdLen)));
                lowestTtl = lowestTtl.HasValue ? Math.Min(lowestTtl.Value, ttl) : ttl;
            }

            offset += rdLen;
        }

        if (lowestTtl.HasValue)
            minTtlSeconds = Math.Clamp(lowestTtl.Value, 15u, 3600u);

        return results;
    }

    public static void RewriteTransactionId(Span<byte> dnsPacket, ushort transactionId)
    {
        if (dnsPacket.Length >= 2)
            BinaryPrimitives.WriteUInt16BigEndian(dnsPacket[..2], transactionId);
    }

    public static bool TryReadDomainName(ReadOnlySpan<byte> packet, int startOffset, out string domain, out int nextOffset)
    {
        domain = string.Empty;
        nextOffset = startOffset;

        var labels = new List<string>(8);
        var offset = startOffset;
        var jumped = false;
        var steps = 0;

        while (offset < packet.Length)
        {
            if (++steps > 128)
                return false;

            var len = packet[offset];
            if (len == 0)
            {
                if (!jumped)
                    nextOffset = offset + 1;
                domain = string.Join('.', labels).ToLowerInvariant();
                return true;
            }

            if ((len & 0xC0) == 0xC0)
            {
                if (offset + 1 >= packet.Length)
                    return false;

                var ptr = ((len & 0x3F) << 8) | packet[offset + 1];
                if (ptr >= packet.Length)
                    return false;

                if (!jumped)
                    nextOffset = offset + 2;
                jumped = true;
                offset = ptr;
                continue;
            }

            if ((len & 0xC0) != 0)
                return false;

            offset++;
            if (offset + len > packet.Length)
                return false;

            labels.Add(Encoding.ASCII.GetString(packet.Slice(offset, len)));
            offset += len;
        }

        return false;
    }

    private static bool TrySkipDomainName(ReadOnlySpan<byte> packet, int startOffset, out int nextOffset)
    {
        nextOffset = startOffset;
        var offset = startOffset;
        var steps = 0;

        while (offset < packet.Length)
        {
            if (++steps > 128)
                return false;

            var len = packet[offset];
            if (len == 0)
            {
                nextOffset = offset + 1;
                return true;
            }
            if ((len & 0xC0) == 0xC0)
            {
                if (offset + 1 >= packet.Length)
                    return false;
                nextOffset = offset + 2;
                return true;
            }
            if ((len & 0xC0) != 0)
                return false;

            offset += 1 + len;
        }

        return false;
    }

    private static byte[] EncodeDomainName(string domainName)
    {
        var normalized = domainName.Trim().Trim('.');
        if (string.IsNullOrEmpty(normalized))
            return new byte[] { 0 };

        using var ms = new MemoryStream(normalized.Length + 2);
        foreach (var label in normalized.Split('.'))
        {
            var bytes = Encoding.ASCII.GetBytes(label);
            ms.WriteByte((byte)Math.Min(bytes.Length, 63));
            ms.Write(bytes, 0, Math.Min(bytes.Length, 63));
        }
        ms.WriteByte(0);
        return ms.ToArray();
    }

    private static ushort SetResponseFlags(ushort requestFlags, byte rcode)
    {
        // QR=1 (0x8000), preserve RD (0x0100), RA=1 (0x0080), clear Z/AD/CD/RCODE, set RCODE
        var rd = (ushort)(requestFlags & 0x0100);
        return (ushort)(0x8080 | rd | (rcode & 0x0F));
    }
}
