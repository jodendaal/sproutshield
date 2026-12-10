package com.sproutshield.child.data.local

import java.security.MessageDigest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ParentPinHasherTest {

    @Test
    fun `verify fails closed when no pin is set`() {
        assertEquals(false to false, ParentPinHasher.verify("1234", null))
        assertEquals(false to false, ParentPinHasher.verify("", ""))
    }

    @Test
    fun `hash produces unique salted pbkdf2 hashes and verifies correctly`() {
        val h1 = ParentPinHasher.hash("2468")
        val h2 = ParentPinHasher.hash("2468")

        assertTrue(h1.startsWith("pbkdf2$120000$"))
        assertNotEquals(h1, h2)

        assertEquals(true to false, ParentPinHasher.verify("2468", h1))
        assertEquals(false to false, ParentPinHasher.verify("9999", h1))
    }

    @Test
    fun `legacy sha256 pin verifies and signals transparent upgrade`() {
        val legacy = MessageDigest.getInstance("SHA-256")
            .digest("sproutshield-pin:1357".toByteArray())
            .joinToString("") { "%02x".format(it) }

        assertEquals(true to true, ParentPinHasher.verify("1357", legacy))
        assertEquals(false to false, ParentPinHasher.verify("0000", legacy))
    }
}
