package com.sproutshield.child.service

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.location.LocationManager
import android.net.ConnectivityManager
import android.os.Build
import android.provider.Settings
import androidx.core.location.LocationManagerCompat
import com.sproutshield.child.admin.AdminReceiver
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.model.ProtectionStatusRequest

data class PrivateDnsInfo(
    val mode: String, // "off" | "automatic" | "strict"
    val conflict: Boolean,
    val serverName: String? = null
)

/**
 * Inspects Android capability states (Web Shield VPN, Accessibility, Usage Access,
 * Private DNS conflicts, Device Admin, and Parent PIN) for UI checklists and check-in telemetry.
 */
object ProtectionMonitor {

    fun isAccessibilityEnabled(context: Context): Boolean {
        val enabled = Settings.Secure.getString(
            context.contentResolver,
            Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ) ?: return false
        return enabled.contains(context.packageName, ignoreCase = true)
    }

    fun isDeviceAdminEnabled(context: Context): Boolean {
        val dpm = context.getSystemService(Context.DEVICE_POLICY_SERVICE) as? DevicePolicyManager ?: return false
        return dpm.isAdminActive(ComponentName(context, AdminReceiver::class.java))
    }

    fun isNotificationListenerEnabled(context: Context): Boolean {
        val enabled = Settings.Secure.getString(
            context.contentResolver,
            "enabled_notification_listeners"
        ) ?: return false
        val expected = ComponentName(context, SproutNotificationListenerService::class.java).flattenToString()
        return enabled.split(':').any { it.equals(expected, ignoreCase = true) || it.contains(context.packageName, ignoreCase = true) }
    }

    fun inspectPrivateDns(context: Context): PrivateDnsInfo {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) {
            return PrivateDnsInfo(mode = "off", conflict = false)
        }
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            ?: return PrivateDnsInfo(mode = "off", conflict = false)
        val network = cm.activeNetwork ?: return PrivateDnsInfo(mode = "off", conflict = false)
        val linkProps = cm.getLinkProperties(network) ?: return PrivateDnsInfo(mode = "off", conflict = false)
        if (!linkProps.isPrivateDnsActive) {
            return PrivateDnsInfo(mode = "off", conflict = false)
        }
        val serverName = linkProps.privateDnsServerName
        return if (!serverName.isNullOrBlank()) {
            PrivateDnsInfo(mode = "strict", conflict = true, serverName = serverName)
        } else {
            PrivateDnsInfo(mode = "automatic", conflict = false)
        }
    }

    fun getLocationServicesState(context: Context): String {
        if (!LocationTracker(context).hasPermission()) {
            return "no_permission"
        }
        val manager = context.getSystemService(Context.LOCATION_SERVICE) as? LocationManager
            ?: return "unknown"
        return if (LocationManagerCompat.isLocationEnabled(manager)) "active" else "off"
    }

    fun collectStatus(context: Context): ProtectionStatusRequest {
        val policy = PolicyCache.ensureLoaded(context)
        val vpnActive = SproutVpnService.isRunning
        val webShieldState = when {
            vpnActive -> "active"
            !policy.webFiltering.enabled -> "off"
            else -> "off"
        }
        val accessibilityState = if (isAccessibilityEnabled(context)) "active" else "off"
        val notificationListenerState = if (isNotificationListenerEnabled(context)) "active" else "off"
        val privateDns = inspectPrivateDns(context)
        val storage = SecureStorage.getInstance(context)

        return ProtectionStatusRequest(
            webShield = webShieldState,
            accessibility = accessibilityState,
            notificationListener = notificationListenerState,
            privateDnsConflict = privateDns.conflict,
            privateDnsMode = privateDns.mode,
            alwaysOnVpn = false,
            browserDohLocked = false,
            nrptActive = false,
            parentPinSet = storage.hasParentPin,
            locationServices = getLocationServicesState(context)
        )
    }
}
