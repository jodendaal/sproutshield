package com.sproutshield.child.service

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest

/**
 * Downloads a verified APK from the server-provided update manifest and launches
 * Android's native package installer via FileProvider.
 */
object AppUpdater {

    private val client = OkHttpClient.Builder().followRedirects(true).build()

    fun canRequestPackageInstalls(context: Context): Boolean =
        context.packageManager.canRequestPackageInstalls()

    fun installPermissionIntent(context: Context): Intent =
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply {
            data = Uri.parse("package:${context.packageName}")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }

    suspend fun downloadAndLaunchInstaller(context: Context, manifest: UpdateManifestDto): Result<Unit> =
        withContext(Dispatchers.IO) {
            val url = manifest.downloadUrl
                ?: return@withContext Result.failure(IllegalArgumentException("No download URL in manifest"))
            if (!url.startsWith("https://", ignoreCase = true)) {
                return@withContext Result.failure(IllegalArgumentException("Refusing non-HTTPS update URL"))
            }

            val expectedSha = manifest.sha256?.trim()?.lowercase()
            if (expectedSha.isNullOrBlank() || expectedSha.length != 64) {
                return@withContext Result.failure(IllegalArgumentException("Missing SHA-256 checksum for update"))
            }

            val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
            val safeVer = manifest.latestVersion.filter { it.isLetterOrDigit() || it == '.' }.ifBlank { "latest" }
            val apkFile = File(updatesDir, "sproutshield-$safeVer.apk")

            try {
                val request = Request.Builder().url(url).build()
                client.newCall(request).execute().use { response ->
                    if (!response.isSuccessful) {
                        return@withContext Result.failure(IllegalStateException("Download failed (HTTP ${response.code})"))
                    }
                    val body = response.body
                        ?: return@withContext Result.failure(IllegalStateException("Empty download body"))
                    apkFile.outputStream().use { out ->
                        body.byteStream().copyTo(out)
                    }
                }

                // Verify SHA-256 checksum before launching the installer.
                val digest = MessageDigest.getInstance("SHA-256")
                apkFile.inputStream().use { input ->
                    val buf = ByteArray(8192)
                    var read: Int
                    while (input.read(buf).also { read = it } > 0) {
                        digest.update(buf, 0, read)
                    }
                }
                val actualSha = digest.digest().joinToString("") { "%02x".format(it) }
                if (actualSha != expectedSha) {
                    apkFile.delete()
                    return@withContext Result.failure(SecurityException("SHA-256 checksum mismatch"))
                }

                val uri = FileProvider.getUriForFile(
                    context,
                    "${context.packageName}.fileprovider",
                    apkFile
                )
                val installIntent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, "application/vnd.android.package-archive")
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(installIntent)
                Result.success(Unit)
            } catch (e: Exception) {
                apkFile.delete()
                Result.failure(e)
            }
        }
}
