package com.sproutshield.child.service.dns

import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.nio.charset.StandardCharsets

data class DnsQuestion(
    val transactionId: Int,
    val flags: Int,
    val qname: String,
    val qtype: Int,
    val qclass: Int,
    val questionEndOffset: Int
)

/**
 * Minimal RFC 1035 wire parser and synthetic response builder.
 */
object DnsWireCodec {

    const val TYPE_A = 1
    const val TYPE_CNAME = 5
    const val TYPE_AAAA = 28
    const val TYPE_SVCB = 64
    const val TYPE_HTTPS = 65
    const val TYPE_ANY = 255
    const val CLASS_IN = 1

    fun parseQuestion(packet: ByteArray): DnsQuestion? {
        if (packet.size < 12) return null
        val id = readU16(packet, 0)
        val flags = readU16(packet, 2)
        val qdCount = readU16(packet, 4)
        if (qdCount < 1) return null

        val nameResult = readDomainName(packet, 12) ?: return null
        val qname = nameResult.first
        val offset = nameResult.second
        if (offset + 4 > packet.size) return null

        val qtype = readU16(packet, offset)
        val qclass = readU16(packet, offset + 2)
        return DnsQuestion(id, flags, qname, qtype, qclass, offset + 4)
    }

    fun buildNxDomainResponse(requestPacket: ByteArray, question: DnsQuestion): ByteArray =
        buildEmptyResponse(requestPacket, question, rcode = 3)

    fun buildNoDataResponse(requestPacket: ByteArray, question: DnsQuestion): ByteArray =
        buildEmptyResponse(requestPacket, question, rcode = 0)

    fun buildServFailResponse(requestPacket: ByteArray, question: DnsQuestion): ByteArray =
        buildEmptyResponse(requestPacket, question, rcode = 2)

    fun buildEmptyResponse(requestPacket: ByteArray, question: DnsQuestion, rcode: Int): ByteArray {
        val qLen = minOf(question.questionEndOffset, requestPacket.size)
        val response = requestPacket.copyOfRange(0, qLen)
        writeU16(response, 2, responseFlags(question.flags, rcode))
        writeU16(response, 4, 1)
        writeU16(response, 6, 0)
        writeU16(response, 8, 0)
        writeU16(response, 10, 0)
        return response
    }

    fun buildAddressResponse(
        requestPacket: ByteArray,
        question: DnsQuestion,
        addresses: List<InetAddress>,
        ttlSeconds: Long = 60L
    ): ByteArray {
        val filtered = addresses.filter { addr ->
            val len = addr.address.size
            (question.qtype == TYPE_A && len == 4) || (question.qtype == TYPE_AAAA && len == 16)
        }
        if (filtered.isEmpty()) return buildNoDataResponse(requestPacket, question)

        val qLen = minOf(question.questionEndOffset, requestPacket.size)
        val out = ByteArrayOutputStream(qLen + filtered.size * 32)
        out.write(requestPacket, 0, qLen)

        for (addr in filtered) {
            val raw = addr.address
            writeU16Stream(out, 0xC00C) // pointer to QNAME at offset 12
            writeU16Stream(out, question.qtype)
            writeU16Stream(out, CLASS_IN)
            writeU32Stream(out, ttlSeconds)
            writeU16Stream(out, raw.size)
            out.write(raw)
        }

        val buffer = out.toByteArray()
        writeU16(buffer, 2, responseFlags(question.flags, rcode = 0))
        writeU16(buffer, 4, 1)
        writeU16(buffer, 6, filtered.size)
        writeU16(buffer, 8, 0)
        writeU16(buffer, 10, 0)
        return buffer
    }

    fun buildEncodedQuery(domainName: String, qtype: Int, transactionId: Int = 0x1234): ByteArray {
        val encodedName = encodeDomainName(domainName)
        val buffer = ByteArray(12 + encodedName.size + 4)
        writeU16(buffer, 0, transactionId)
        writeU16(buffer, 2, 0x0100) // RD=1
        writeU16(buffer, 4, 1)      // QDCOUNT=1
        System.arraycopy(encodedName, 0, buffer, 12, encodedName.size)
        writeU16(buffer, 12 + encodedName.size, qtype)
        writeU16(buffer, 14 + encodedName.size, CLASS_IN)
        return buffer
    }

    data class ParsedAnswers(val addresses: List<InetAddress>, val minTtlSeconds: Long)

    fun extractAnswerAddresses(packet: ByteArray): ParsedAnswers {
        if (packet.size < 12) return ParsedAnswers(emptyList(), 60L)
        val qdCount = readU16(packet, 4)
        val anCount = readU16(packet, 6)
        var offset = 12

        for (i in 0 until qdCount) {
            offset = skipDomainName(packet, offset) ?: return ParsedAnswers(emptyList(), 60L)
            if (offset + 4 > packet.size) return ParsedAnswers(emptyList(), 60L)
            offset += 4
        }

        val addresses = ArrayList<InetAddress>()
        var minTtl: Long? = null
        for (i in 0 until anCount) {
            offset = skipDomainName(packet, offset) ?: break
            if (offset + 10 > packet.size) break
            val rrType = readU16(packet, offset)
            val ttl = readU32(packet, offset + 4)
            val rdLen = readU16(packet, offset + 8)
            offset += 10
            if (offset + rdLen > packet.size) break

            if ((rrType == TYPE_A && rdLen == 4) || (rrType == TYPE_AAAA && rdLen == 16)) {
                addresses.add(InetAddress.getByAddress(packet.copyOfRange(offset, offset + rdLen)))
                minTtl = if (minTtl == null) ttl else minOf(minTtl, ttl)
            }
            offset += rdLen
        }

        val boundedTtl = (minTtl ?: 60L).coerceIn(15L, 3600L)
        return ParsedAnswers(addresses, boundedTtl)
    }

    fun rewriteTransactionId(packet: ByteArray, transactionId: Int) {
        if (packet.size >= 2) writeU16(packet, 0, transactionId)
    }

    private fun readDomainName(packet: ByteArray, startOffset: Int): Pair<String, Int>? {
        val labels = ArrayList<String>(8)
        var offset = startOffset
        var nextOffset = startOffset
        var jumped = false
        var steps = 0

        while (offset < packet.size) {
            if (++steps > 128) return null
            val len = packet[offset].toInt() and 0xFF
            if (len == 0) {
                if (!jumped) nextOffset = offset + 1
                return Pair(labels.joinToString(".").lowercase(), nextOffset)
            }
            if ((len and 0xC0) == 0xC0) {
                if (offset + 1 >= packet.size) return null
                val ptr = ((len and 0x3F) shl 8) or (packet[offset + 1].toInt() and 0xFF)
                if (ptr >= packet.size) return null
                if (!jumped) nextOffset = offset + 2
                jumped = true
                offset = ptr
                continue
            }
            if ((len and 0xC0) != 0) return null
            offset++
            if (offset + len > packet.size) return null
            labels.add(String(packet, offset, len, StandardCharsets.US_ASCII))
            offset += len
        }
        return null
    }

    private fun skipDomainName(packet: ByteArray, startOffset: Int): Int? {
        var offset = startOffset
        var steps = 0
        while (offset < packet.size) {
            if (++steps > 128) return null
            val len = packet[offset].toInt() and 0xFF
            if (len == 0) return offset + 1
            if ((len and 0xC0) == 0xC0) return if (offset + 1 < packet.size) offset + 2 else null
            if ((len and 0xC0) != 0) return null
            offset += 1 + len
        }
        return null
    }

    private fun encodeDomainName(domainName: String): ByteArray {
        val clean = domainName.trim().trim('.')
        if (clean.isEmpty()) return byteArrayOf(0)
        val out = ByteArrayOutputStream(clean.length + 2)
        for (label in clean.split('.')) {
            val bytes = label.toByteArray(StandardCharsets.US_ASCII)
            val len = minOf(bytes.size, 63)
            out.write(len)
            out.write(bytes, 0, len)
        }
        out.write(0)
        return out.toByteArray()
    }

    private fun responseFlags(requestFlags: Int, rcode: Int): Int {
        val rd = requestFlags and 0x0100
        return 0x8080 or rd or (rcode and 0x0F)
    }

    private fun readU16(buf: ByteArray, offset: Int): Int =
        ((buf[offset].toInt() and 0xFF) shl 8) or (buf[offset + 1].toInt() and 0xFF)

    private fun readU32(buf: ByteArray, offset: Int): Long =
        ((buf[offset].toLong() and 0xFF) shl 24) or
            ((buf[offset + 1].toLong() and 0xFF) shl 16) or
            ((buf[offset + 2].toLong() and 0xFF) shl 8) or
            (buf[offset + 3].toLong() and 0xFF)

    private fun writeU16(buf: ByteArray, offset: Int, value: Int) {
        buf[offset] = ((value ushr 8) and 0xFF).toByte()
        buf[offset + 1] = (value and 0xFF).toByte()
    }

    private fun writeU16Stream(out: ByteArrayOutputStream, value: Int) {
        out.write((value ushr 8) and 0xFF)
        out.write(value and 0xFF)
    }

    private fun writeU32Stream(out: ByteArrayOutputStream, value: Long) {
        out.write(((value ushr 24) and 0xFF).toInt())
        out.write(((value ushr 16) and 0xFF).toInt())
        out.write(((value ushr 8) and 0xFF).toInt())
        out.write((value and 0xFF).toInt())
    }
}
