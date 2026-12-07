package com.sproutshield.child.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.sproutshield.child.data.local.SecureStorage

/**
 * Reschedules background sync after the device reboots so protection resumes
 * without the child having to open the app.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            if (SecureStorage.getInstance(context).isPaired) {
                PolicyCache.ensureLoaded(context)
                SproutWorker.schedule(context)
                SproutVpnService.startIfEnabledAndPrepared(context)
            }
        }
    }
}
