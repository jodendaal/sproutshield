package com.sproutshield.child.service

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.util.Log
import androidx.core.content.FileProvider
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest

/**
 * Downloads a verified APK from the server-provided update manifest and installs it
 * via Android's session-based [PackageInstaller] API (with [PackageInstaller.PACKAGE_SOURCE_STORE]
 * on Android 13+ to avoid Restricted Settings stripping Accessibility/Notification permissions).
 */
object AppUpdater {

    private const val TAG = "AppUpdater"
    private val client = OkHttpClient.Builder().followRedirects(true).build()
    private val shaRegex = Regex("^[0-9a-f]{64}$")

    fun canRequestPackageInstalls(context: Context): Boolean =
        context.packageManager.canRequestPackageInstalls()

    fun installPermissionIntent(context: Context): Intent =
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply {
            data = Uri.parse("package:${context.packageName}")
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }

    internal fun validateManifest(manifest: UpdateManifestDto): Pair<String, String> {
        val url = manifest.downloadUrl
            ?: throw IllegalArgumentException("No download URL in manifest")
        if (!url.startsWith("https://", ignoreCase = true)) {
            throw IllegalArgumentException("Refusing non-HTTPS update URL")
        }

        val expectedSha = manifest.sha256?.trim()?.lowercase()
        if (expectedSha.isNullOrBlank() || !shaRegex.matches(expectedSha)) {
            throw IllegalArgumentException("Missing or invalid SHA-256 checksum for update")
        }

        return url to expectedSha
    }

    internal fun computeSha256Hex(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(8192)
            var read: Int
            while (input.read(buf).also { read = it } > 0) {
                digest.update(buf, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    suspend fun downloadAndLaunchInstaller(context: Context, manifest: UpdateManifestDto): Result<Unit> =
        withContext(Dispatchers.IO) {
            val (url, expectedSha) = try {
                validateManifest(manifest)
            } catch (e: Exception) {
                return@withContext Result.failure(e)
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

                // Verify SHA-256 checksum before opening an installer session.
                val actualSha = computeSha256Hex(apkFile)
                if (actualSha != expectedSha) {
                    apkFile.delete()
                    return@withContext Result.failure(SecurityException("SHA-256 checksum mismatch"))
                }

                try {
                    installViaSession(context, apkFile)
                    apkFile.delete()
                } catch (sessionEx: Exception) {
                    Log.w(TAG, "PackageInstaller session failed; falling back to ACTION_VIEW installer", sessionEx)
                    launchLegacyViewInstaller(context, apkFile)
                }

                Result.success(Unit)
            } catch (e: Exception) {
                apkFile.delete()
                Result.failure(e)
            }
        }

    private fun installViaSession(context: Context, apkFile: File) {
        val packageInstaller = context.packageManager.packageInstaller

        // Prune any stale unactivated sessions left behind by aborted updates.
        runCatching {
            for (info in packageInstaller.mySessions) {
                if (!info.isActive) {
                    packageInstaller.abandonSession(info.sessionId)
                }
            }
        }

        val apkSize = apkFile.length()
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            setSize(apkSize)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                setPackageSource(PackageInstaller.PACKAGE_SOURCE_STORE)
            }
        }

        val sessionId = packageInstaller.createSession(params)
        var committed = false
        try {
            packageInstaller.openSession(sessionId).use { session ->
                session.openWrite("base.apk", 0, apkSize).use { out ->
                    apkFile.inputStream().use { input ->
                        input.copyTo(out)
                    }
                    session.fsync(out)
                }

                val callbackIntent = Intent(context, UpdateInstallStatusReceiver::class.java).apply {
                    action = UpdateInstallStatusReceiver.ACTION_INSTALL_STATUS
                    setPackage(context.packageName)
                }
                val pendingFlags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
                } else {
                    PendingIntent.FLAG_UPDATE_CURRENT
                }
                val pendingIntent = PendingIntent.getBroadcast(
                    context,
                    sessionId,
                    callbackIntent,
                    pendingFlags
                )

                session.commit(pendingIntent.intentSender)
                committed = true
            }
        } finally {
            if (!committed) {
                runCatching { packageInstaller.abandonSession(sessionId) }
            }
        }
    }

    private fun launchLegacyViewInstaller(context: Context, apkFile: File) {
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
    }
}
