package com.sproutshield.child.admin

import android.app.admin.DeviceAdminReceiver
import android.content.Context
import android.content.Intent
import com.sproutshield.child.service.AlertReporter

/**
 * Device admin receiver for tamper resistance.
 */
class AdminReceiver : DeviceAdminReceiver() {

    override fun onEnabled(context: Context, intent: Intent) {
        super.onEnabled(context, intent)
    }

    override fun onDisabled(context: Context, intent: Intent) {
        super.onDisabled(context, intent)
        AlertReporter.getInstance(context).report(
            category = "tamper",
            severity = "high",
            summary = "SproutShield Device Admin was disabled",
            details = "Uninstall protection was turned off in Android settings."
        )
    }
}
