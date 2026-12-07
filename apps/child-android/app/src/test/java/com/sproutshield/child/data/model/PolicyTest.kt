package com.sproutshield.child.data.model

import com.sproutshield.child.data.remote.model.PolicyResponse
import com.sproutshield.child.data.remote.model.PolicyRuleDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PolicyTest {

    @Test
    fun `flat app rules are parsed into blocked packages`() {
        val response = PolicyResponse(
            version = 1,
            rules = listOf(
                PolicyRuleDto(
                    type = "app",
                    action = "block",
                    target = "com.example.game"
                )
            )
        )

        val policy = response.toPolicy()

        assertEquals(setOf("com.example.game"), policy.blockedPackages())
    }

    @Test
    fun `typed app_rules are parsed into blocked packages`() {
        val response = PolicyResponse(
            version = 2,
            appRules = listOf(
                mapOf(
                    "type" to "app",
                    "action" to "block",
                    "target" to "com.social.app"
                )
            )
        )

        val policy = response.toPolicy()

        assertEquals(setOf("com.social.app"), policy.blockedPackages())
    }

    @Test
    fun `allowed app rules are not included in blocked packages`() {
        val response = PolicyResponse(
            version = 1,
            rules = listOf(
                PolicyRuleDto(type = "app", action = "allow", target = "com.allowed.app"),
                PolicyRuleDto(type = "app", action = "block", target = "com.blocked.app")
            )
        )

        val policy = response.toPolicy()

        assertEquals(setOf("com.blocked.app"), policy.blockedPackages())
    }

    @Test
    fun `empty policy returns no blocked packages`() {
        val policy = PolicyResponse(version = 0).toPolicy()

        assertTrue(policy.blockedPackages().isEmpty())
    }

    @Test
    fun `web rules block exact domain and subdomains`() {
        val response = PolicyResponse(
            version = 3,
            webRules = listOf(
                mapOf("host" to "bbc.co.uk", "action" to "block")
            )
        )

        val policy = response.toPolicy()

        assertTrue(policy.isDomainBlocked("bbc.co.uk"))
        assertTrue(policy.isDomainBlocked("www.bbc.co.uk"))
        assertTrue(policy.isDomainBlocked("news.bbc.co.uk"))
        assertEquals(false, policy.isDomainBlocked("notbbc.co.uk"))
    }

    @Test
    fun `ml rule parses scan settings`() {
        val response = PolicyResponse(
            version = 1,
            rules = listOf(
                PolicyRuleDto(
                    type = "ml",
                    action = "scan",
                    details = mapOf(
                        "scan_mode" to "selected",
                        "scan_packages" to listOf("com.whatsapp", "com.instagram.android"),
                        "scan_interval_seconds" to 10,
                        "max_text_length" to 1500,
                        "pause_on_low_battery" to true,
                        "pause_when_screen_off" to false
                    )
                )
            )
        )

        val policy = response.toPolicy()

        assertEquals("selected", policy.mlSettings.scanMode)
        assertEquals(setOf("com.whatsapp", "com.instagram.android"), policy.mlSettings.scanPackages)
        assertEquals(10, policy.mlSettings.scanIntervalSeconds)
        assertEquals(1500, policy.mlSettings.maxTextLength)
        assertTrue(policy.mlSettings.pauseOnLowBattery)
        assertEquals(false, policy.mlSettings.pauseWhenScreenOff)
        assertTrue(policy.shouldScanPackage("com.whatsapp"))
        assertTrue(policy.shouldScanPackage("com.instagram.android"))
        assertEquals(false, policy.shouldScanPackage("com.unknown.app"))
    }

    @Test
    fun `default ml settings scan all packages`() {
        val policy = PolicyResponse(version = 1).toPolicy()

        assertEquals("all", policy.mlSettings.scanMode)
        assertTrue(policy.shouldScanPackage("com.anything.app"))
    }

    @Test
    fun `explicit allow overrides web block and webFiltering defaults match approved config`() {
        val response = PolicyResponse(
            version = 4,
            webRules = listOf(
                mapOf("host" to "reddit.com", "action" to "block"),
                mapOf("host" to "docs.reddit.com", "action" to "allow")
            )
        )
        val policy = response.toPolicy()

        assertTrue(policy.isDomainBlocked("reddit.com"))
        assertEquals(false, policy.isDomainBlocked("docs.reddit.com"))
        assertEquals("family", policy.webFiltering.dnsProfile)
        assertEquals("off", policy.webFiltering.youtubeRestrictedMode)
        assertTrue(policy.webFiltering.safesearchEnabled)
        assertTrue(policy.webFiltering.blockDohBypass)
        assertEquals(null, policy.webFiltering.localDnsServer)
    }

    @Test
    fun `parses trimmed localDnsServer from WebFilteringSettingsDto`() {
        val response = com.sproutshield.child.data.remote.model.PolicyResponse(
            version = 5,
            webFiltering = com.sproutshield.child.data.remote.model.WebFilteringSettingsDto(
                enabled = true,
                dnsProfile = "family",
                localDnsServer = "  192.168.1.10  "
            )
        )
        val policy = response.toPolicy()
        assertEquals("192.168.1.10", policy.webFiltering.localDnsServer)
    }
}
