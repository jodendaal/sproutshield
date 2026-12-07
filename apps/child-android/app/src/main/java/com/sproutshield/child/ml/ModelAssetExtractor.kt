package com.sproutshield.child.ml

import android.content.Context
import android.util.Log
import com.sproutshield.child.BuildConfig
import java.io.File
import java.io.FileOutputStream

/**
 * Materializes bundled ONNX model assets to app-private storage once per app version
 * so ONNX Runtime can load/mmap them from a file path instead of allocating 8-23 MB
 * heap ByteArrays on every session creation.
 */
internal object ModelAssetExtractor {
    private const val TAG = "ModelAssetExtractor"
    private const val DIR_PREFIX = "ml_models_v"
    private const val BUFFER_SIZE = 16 * 1024

    fun materializeAsset(context: Context, assetName: String): File? {
        return try {
            val baseDir = context.noBackupFilesDir ?: context.cacheDir ?: return null
            val versionDir = File(baseDir, "$DIR_PREFIX${BuildConfig.VERSION_CODE}")
            cleanupStaleDirs(baseDir, versionDir.name)

            if (!versionDir.exists() && !versionDir.mkdirs() && !versionDir.isDirectory) {
                return null
            }

            val target = File(versionDir, assetName)
            if (target.isFile && target.length() > 0L) {
                return target
            }

            val temp = File(versionDir, "$assetName.tmp")
            context.assets.open(assetName).use { input ->
                FileOutputStream(temp).use { output ->
                    val buffer = ByteArray(BUFFER_SIZE)
                    while (true) {
                        val read = input.read(buffer)
                        if (read <= 0) break
                        output.write(buffer, 0, read)
                    }
                    output.fd.sync()
                }
            }

            if (target.exists()) {
                target.delete()
            }
            if (!temp.renameTo(target)) {
                temp.delete()
                return null
            }
            target
        } catch (e: Throwable) {
            Log.w(TAG, "Failed to materialize $assetName: ${e.message}")
            null
        }
    }

    private fun cleanupStaleDirs(baseDir: File, activeDirName: String) {
        val children = baseDir.listFiles() ?: return
        for (child in children) {
            if (child.isDirectory && child.name.startsWith(DIR_PREFIX) && child.name != activeDirName) {
                runCatching { child.deleteRecursively() }
            }
        }
    }
}
