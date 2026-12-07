package com.sproutshield.child.ui.pairing

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PairingUriParserTest {

    @Test
    fun `parses valid pairing uri with encoded server`() {
        val parsed = PairingUriParser.parse("sproutshield://pair?code=ab12cd&server=https%3A%2F%2Fapi.sproutshield.test%2F")
        assertEquals("AB12CD", parsed?.code)
        assertEquals("https://api.sproutshield.test", parsed?.serverUrl)
    }

    @Test
    fun `rejects invalid scheme, host, or short code`() {
        assertNull(PairingUriParser.parse("https://example.com/pair?code=123456"))
        assertNull(PairingUriParser.parse("sproutshield://other?code=123456"))
        assertNull(PairingUriParser.parse("sproutshield://pair?code=123"))
        assertNull(PairingUriParser.parse(null))
    }
}
