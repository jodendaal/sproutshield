package com.sproutshield.child.service.dns

/**
 * Dual-stack IPv4/IPv6 UDP/TCP packet parser & builder for packets captured from
 * the Android [android.net.VpnService] TUN file descriptor.
 */
object IpUdpPacketCodec {

    private const val PROTO_TCP = 6
    private const val PROTO_UDP = 17

    data class UdpDnsPacket(
        val version: Int, // 4 or 6
        val srcIp: ByteArray,
        val dstIp: ByteArray,
        val srcPort: Int,
        val dstPort: Int,
        val dnsPayload: ByteArray
    )

    data class TcpSynPacket(
        val version: Int,
        val srcIp: ByteArray,
        val dstIp: ByteArray,
        val srcPort: Int,
        val dstPort: Int,
        val seqNum: Long
    )

    fun parseUdpDns(packet: ByteArray, length: Int = packet.size): UdpDnsPacket? {
        if (length < 28) return null
        val version = (packet[0].toInt() ushr 4) and 0x0F
        return when (version) {
            4 -> parseIpv4Udp(packet, length)
            6 -> parseIpv6Udp(packet, length)
            else -> null
        }
    }

    fun buildUdpReply(request: UdpDnsPacket, dnsReply: ByteArray): ByteArray =
        if (request.version == 4) {
            buildIpv4UdpReply(request.dstIp, request.srcIp, request.dstPort, request.srcPort, dnsReply)
        } else {
            buildIpv6UdpReply(request.dstIp, request.srcIp, request.dstPort, request.srcPort, dnsReply)
        }

    fun parseTcpSyn(packet: ByteArray, length: Int = packet.size): TcpSynPacket? {
        if (length < 40) return null
        val version = (packet[0].toInt() ushr 4) and 0x0F
        if (version == 4) {
            val ihl = (packet[0].toInt() and 0x0F) * 4
            if (ihl < 20 || ihl + 20 > length) return null
            if ((packet[9].toInt() and 0xFF) != PROTO_TCP) return null
            val tcpFlags = packet[ihl + 13].toInt() and 0xFF
            if ((tcpFlags and 0x02) == 0 || (tcpFlags and 0x10) != 0) return null // SYN without ACK
            return TcpSynPacket(
                version = 4,
                srcIp = packet.copyOfRange(12, 16),
                dstIp = packet.copyOfRange(16, 20),
                srcPort = u16(packet, ihl),
                dstPort = u16(packet, ihl + 2),
                seqNum = u32(packet, ihl + 4)
            )
        }
        if (version == 6) {
            if (length < 60 || (packet[6].toInt() and 0xFF) != PROTO_TCP) return null
            val tcpFlags = packet[40 + 13].toInt() and 0xFF
            if ((tcpFlags and 0x02) == 0 || (tcpFlags and 0x10) != 0) return null
            return TcpSynPacket(
                version = 6,
                srcIp = packet.copyOfRange(8, 24),
                dstIp = packet.copyOfRange(24, 40),
                srcPort = u16(packet, 40),
                dstPort = u16(packet, 42),
                seqNum = u32(packet, 44)
            )
        }
        return null
    }

    fun buildTcpRstAck(syn: TcpSynPacket): ByteArray {
        val tcpHeader = ByteArray(20)
        putU16(tcpHeader, 0, syn.dstPort)
        putU16(tcpHeader, 2, syn.srcPort)
        putU32(tcpHeader, 4, 0L) // SEQ=0
        putU32(tcpHeader, 8, (syn.seqNum + 1L) and 0xFFFFFFFFL) // ACK=SYN+1
        tcpHeader[12] = 0x50.toByte() // data offset 5 (20 bytes)
        tcpHeader[13] = 0x14.toByte() // RST | ACK

        val checksum = if (syn.version == 4) {
            ipv4PseudoChecksum(syn.dstIp, syn.srcIp, PROTO_TCP, tcpHeader)
        } else {
            ipv6PseudoChecksum(syn.dstIp, syn.srcIp, PROTO_TCP, tcpHeader)
        }
        putU16(tcpHeader, 16, checksum)

        return if (syn.version == 4) {
            wrapIpv4(syn.dstIp, syn.srcIp, PROTO_TCP, tcpHeader)
        } else {
            wrapIpv6(syn.dstIp, syn.srcIp, PROTO_TCP, tcpHeader)
        }
    }

    private fun parseIpv4Udp(packet: ByteArray, length: Int): UdpDnsPacket? {
        val ihl = (packet[0].toInt() and 0x0F) * 4
        if (ihl < 20 || ihl + 8 > length) return null
        if ((packet[9].toInt() and 0xFF) != PROTO_UDP) return null

        val totalLen = minOf(u16(packet, 2), length)
        if (totalLen < ihl + 8) return null
        val srcPort = u16(packet, ihl)
        val dstPort = u16(packet, ihl + 2)
        val udpLen = u16(packet, ihl + 4)
        if (udpLen < 8) return null

        val payloadEnd = minOf(ihl + udpLen, totalLen)
        return UdpDnsPacket(
            version = 4,
            srcIp = packet.copyOfRange(12, 16),
            dstIp = packet.copyOfRange(16, 20),
            srcPort = srcPort,
            dstPort = dstPort,
            dnsPayload = packet.copyOfRange(ihl + 8, payloadEnd)
        )
    }

    private fun parseIpv6Udp(packet: ByteArray, length: Int): UdpDnsPacket? {
        if (length < 48) return null
        if ((packet[6].toInt() and 0xFF) != PROTO_UDP) return null

        val payloadLen = u16(packet, 4)
        val totalEnd = minOf(40 + payloadLen, length)
        if (totalEnd < 48) return null

        val srcPort = u16(packet, 40)
        val dstPort = u16(packet, 42)
        val udpLen = u16(packet, 44)
        if (udpLen < 8) return null

        val dnsEnd = minOf(40 + udpLen, totalEnd)
        return UdpDnsPacket(
            version = 6,
            srcIp = packet.copyOfRange(8, 24),
            dstIp = packet.copyOfRange(24, 40),
            srcPort = srcPort,
            dstPort = dstPort,
            dnsPayload = packet.copyOfRange(48, dnsEnd)
        )
    }

    private fun buildIpv4UdpReply(
        srcIp: ByteArray,
        dstIp: ByteArray,
        srcPort: Int,
        dstPort: Int,
        payload: ByteArray
    ): ByteArray {
        val udpSegment = ByteArray(8 + payload.size)
        putU16(udpSegment, 0, srcPort)
        putU16(udpSegment, 2, dstPort)
        putU16(udpSegment, 4, udpSegment.size)
        System.arraycopy(payload, 0, udpSegment, 8, payload.size)
        var csum = ipv4PseudoChecksum(srcIp, dstIp, PROTO_UDP, udpSegment)
        if (csum == 0) csum = 0xFFFF
        putU16(udpSegment, 6, csum)
        return wrapIpv4(srcIp, dstIp, PROTO_UDP, udpSegment)
    }

    private fun buildIpv6UdpReply(
        srcIp: ByteArray,
        dstIp: ByteArray,
        srcPort: Int,
        dstPort: Int,
        payload: ByteArray
    ): ByteArray {
        val udpSegment = ByteArray(8 + payload.size)
        putU16(udpSegment, 0, srcPort)
        putU16(udpSegment, 2, dstPort)
        putU16(udpSegment, 4, udpSegment.size)
        System.arraycopy(payload, 0, udpSegment, 8, payload.size)
        var csum = ipv6PseudoChecksum(srcIp, dstIp, PROTO_UDP, udpSegment)
        if (csum == 0) csum = 0xFFFF
        putU16(udpSegment, 6, csum)
        return wrapIpv6(srcIp, dstIp, PROTO_UDP, udpSegment)
    }

    private fun wrapIpv4(srcIp: ByteArray, dstIp: ByteArray, protocol: Int, segment: ByteArray): ByteArray {
        val packet = ByteArray(20 + segment.size)
        packet[0] = 0x45
        putU16(packet, 2, packet.size)
        putU16(packet, 6, 0x4000) // Don't fragment
        packet[8] = 64 // TTL
        packet[9] = protocol.toByte()
        System.arraycopy(srcIp, 0, packet, 12, 4)
        System.arraycopy(dstIp, 0, packet, 16, 4)
        putU16(packet, 10, checksumBytes(packet, 0, 20))
        System.arraycopy(segment, 0, packet, 20, segment.size)
        return packet
    }

    private fun wrapIpv6(srcIp: ByteArray, dstIp: ByteArray, nextHeader: Int, segment: ByteArray): ByteArray {
        val packet = ByteArray(40 + segment.size)
        packet[0] = 0x60
        putU16(packet, 4, segment.size)
        packet[6] = nextHeader.toByte()
        packet[7] = 64 // Hop limit
        System.arraycopy(srcIp, 0, packet, 8, 16)
        System.arraycopy(dstIp, 0, packet, 24, 16)
        System.arraycopy(segment, 0, packet, 40, segment.size)
        return packet
    }

    private fun ipv4PseudoChecksum(srcIp: ByteArray, dstIp: ByteArray, protocol: Int, segment: ByteArray): Int {
        var sum = sumBytes(srcIp) + sumBytes(dstIp) + protocol + segment.size + sumBytes(segment)
        while ((sum ushr 16) != 0) sum = (sum and 0xFFFF) + (sum ushr 16)
        return sum.inv() and 0xFFFF
    }

    private fun ipv6PseudoChecksum(srcIp: ByteArray, dstIp: ByteArray, nextHeader: Int, segment: ByteArray): Int {
        var sum = sumBytes(srcIp) + sumBytes(dstIp) + ((segment.size ushr 16) and 0xFFFF) + (segment.size and 0xFFFF) + nextHeader + sumBytes(segment)
        while ((sum ushr 16) != 0) sum = (sum and 0xFFFF) + (sum ushr 16)
        return sum.inv() and 0xFFFF
    }

    private fun checksumBytes(buf: ByteArray, start: Int, len: Int): Int {
        var sum = sumBytesRange(buf, start, start + len)
        while ((sum ushr 16) != 0) sum = (sum and 0xFFFF) + (sum ushr 16)
        return sum.inv() and 0xFFFF
    }

    private fun sumBytes(buf: ByteArray): Int = sumBytesRange(buf, 0, buf.size)

    private fun sumBytesRange(buf: ByteArray, start: Int, end: Int): Int {
        var sum = 0
        var i = start
        while (i + 1 < end) {
            sum += ((buf[i].toInt() and 0xFF) shl 8) or (buf[i + 1].toInt() and 0xFF)
            i += 2
        }
        if (i < end) {
            sum += (buf[i].toInt() and 0xFF) shl 8
        }
        return sum
    }

    private fun u16(buf: ByteArray, offset: Int): Int =
        ((buf[offset].toInt() and 0xFF) shl 8) or (buf[offset + 1].toInt() and 0xFF)

    private fun u32(buf: ByteArray, offset: Int): Long =
        ((buf[offset].toLong() and 0xFF) shl 24) or
            ((buf[offset + 1].toLong() and 0xFF) shl 16) or
            ((buf[offset + 2].toLong() and 0xFF) shl 8) or
            (buf[offset + 3].toLong() and 0xFF)

    private fun putU16(buf: ByteArray, offset: Int, value: Int) {
        buf[offset] = ((value ushr 8) and 0xFF).toByte()
        buf[offset + 1] = (value and 0xFF).toByte()
    }

    private fun putU32(buf: ByteArray, offset: Int, value: Long) {
        buf[offset] = ((value ushr 24) and 0xFF).toByte()
        buf[offset + 1] = ((value ushr 16) and 0xFF).toByte()
        buf[offset + 2] = ((value ushr 8) and 0xFF).toByte()
        buf[offset + 3] = (value and 0xFF).toByte()
    }
}
