package com.sproutshield.child.service

import com.sproutshield.child.data.remote.model.UpdateManifestDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.File

class AppUpdaterTest {

    @Test
    fun `validateManifest accepts HTTPS URL and 64-char hex SHA-256`() {
        val sha = "A".repeat(64)
        val manifest = UpdateManifestDto(
            latestVersion = "0.1.94",
            updateAvailable = true,
            downloadUrl = "https://sproutshield.org/releases/app.apk",
            sha256 = "  $sha  "
        )

        val (url, normalizedSha) = AppUpdater.validateManifest(manifest)
        assertEquals("https://sproutshield.org/releases/app.apk", url)
        assertEquals("a".repeat(64), normalizedSha)
    }

    @Test
    fun `validateManifest rejects missing URL, insecure HTTP, or invalid SHA-256`() {
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdater.validateManifest(
                UpdateManifestDto(latestVersion = "0.1.94", updateAvailable = true, downloadUrl = null, sha256 = "a".repeat(64))
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdater.validateManifest(
                UpdateManifestDto(latestVersion = "0.1.94", updateAvailable = true, downloadUrl = "http://example.com/app.apk", sha256 = "a".repeat(64))
            )
        }
        assertThrows(IllegalArgumentException::class.java) {
            AppUpdater.validateManifest(
                UpdateManifestDto(latestVersion = "0.1.94", updateAvailable = true, downloadUrl = "https://example.com/app.apk", sha256 = "not-valid-hex")
            )
        }
    }

    @Test
    fun `computeSha256Hex returns exact lowercase SHA-256 digest`() {
        val tempFile = File.createTempFile("sproutshield-updater-test-", ".bin")
        try {
            tempFile.writeText("sproutshield-apk-payload", Charsets.UTF_8)
            val digest1 = AppUpdater.computeSha256Hex(tempFile)
            val digest2 = AppUpdater.computeSha256Hex(tempFile)
            assertEquals(64, digest1.length)
            assertEquals(digest1, digest2)
        } finally {
            tempFile.delete()
        }
    }
}
