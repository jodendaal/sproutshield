package com.sproutshield.child.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.widget.Toast
import androidx.core.content.IntentCompat

/**
 * Receives asynchronous commit callbacks from [PackageInstaller.Session.commit].
 * Launches the system confirmation prompt when user approval is required.
 */
class UpdateInstallStatusReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_INSTALL_STATUS) return

        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirmIntent = IntentCompat.getParcelableExtra(
                    intent,
                    Intent.EXTRA_INTENT,
                    Intent::class.java
                )
                if (confirmIntent != null) {
                    confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    runCatching { context.startActivity(confirmIntent) }
                        .onFailure { Log.e(TAG, "Failed to launch install confirmation prompt", it) }
                }
            }

            PackageInstaller.STATUS_SUCCESS -> {
                Log.i(TAG, "In-app update installed successfully")
            }

            PackageInstaller.STATUS_FAILURE_ABORTED -> {
                Log.i(TAG, "In-app update cancelled by user")
            }

            else -> {
                val msg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "status=$status"
                Log.w(TAG, "In-app update failed: $msg")
                Handler(Looper.getMainLooper()).post {
                    Toast.makeText(context.applicationContext, "Update failed: $msg", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    companion object {
        private const val TAG = "UpdateInstallReceiver"
        const val ACTION_INSTALL_STATUS = "com.sproutshield.child.action.UPDATE_INSTALL_STATUS"
    }
}
