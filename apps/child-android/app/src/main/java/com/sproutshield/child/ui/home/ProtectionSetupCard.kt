package com.sproutshield.child.ui.home

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.sproutshield.child.admin.AdminReceiver
import com.sproutshield.child.service.PrivateDnsInfo
import com.sproutshield.child.service.ScreenTimeTracker

/**
 * Guided setup checklist card shown until Web Shield VPN, Accessibility, Usage Access,
 * and Parent PIN are configured. Designed for fast sideloaded APK setup.
 */
@Composable
internal fun ProtectionSetupCard(
    webFilteringEnabled: Boolean,
    isVpnActive: Boolean,
    hasAccessibility: Boolean,
    hasUsagePerm: Boolean,
    hasParentPin: Boolean,
    hasDeviceAdmin: Boolean,
    privateDnsInfo: PrivateDnsInfo,
    onEnableWebShield: () -> Unit,
    onSetPin: () -> Unit
) {
    val context = LocalContext.current
    val allCoreReady = (!webFilteringEnabled || isVpnActive) && hasAccessibility && hasUsagePerm && hasParentPin

    if (privateDnsInfo.conflict) {
        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 12.dp)
        ) {
            Column(modifier = Modifier.padding(14.dp)) {
                Text(
                    text = "Private DNS conflict detected",
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onErrorContainer
                )
                Text(
                    text = "Android Private DNS (${privateDnsInfo.serverName}) overrides SproutShield Web Shield. Set Private DNS to Automatic or Off.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                    modifier = Modifier.padding(top = 4.dp, bottom = 8.dp)
                )
                OutlinedButton(
                    onClick = { context.startActivity(Intent(Settings.ACTION_WIRELESS_SETTINGS)) }
                ) {
                    Text("Open Network Settings")
                }
            }
        }
    }

    if (allCoreReady) return

    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        modifier = Modifier
            .fillMaxWidth()
            .padding(bottom = 12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Finish device protection",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold
            )
            Text(
                text = "Complete these quick steps once to activate automatic protection.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 2.dp, bottom = 12.dp)
            )

            if (webFilteringEnabled) {
                SetupRow(
                    title = "1. Web & SafeSearch Shield (VPN)",
                    subtitle = if (isVpnActive) "Active — filtering browsing with Cloudflare DNS" else "Tap to allow local DNS filtering (1 tap)",
                    done = isVpnActive,
                    actionLabel = "Turn On",
                    onAction = onEnableWebShield
                )
                Spacer(modifier = Modifier.height(8.dp))
            }

            SetupRow(
                title = "2. App Limits & Risk Shield",
                subtitle = if (hasAccessibility) "Accessibility active" else "Needed for app blocking & on-device scam alerts",
                done = hasAccessibility,
                actionLabel = "Accessibility",
                onAction = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            )
            Spacer(modifier = Modifier.height(8.dp))

            SetupRow(
                title = "3. Screen Time Reporting",
                subtitle = if (hasUsagePerm) "Usage access granted" else "Needed for daily app usage summary",
                done = hasUsagePerm,
                actionLabel = "Usage Access",
                onAction = { context.startActivity(ScreenTimeTracker.usageAccessSettingsIntent()) }
            )

            if (!hasAccessibility && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = "Sideloaded APK tip: If Accessibility is grayed out, tap Open App Info -> 3-dot menu (top-right) -> Allow restricted settings.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Spacer(modifier = Modifier.height(4.dp))
                OutlinedButton(
                    onClick = {
                        context.startActivity(
                            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                                data = Uri.fromParts("package", context.packageName, null)
                            }
                        )
                    }
                ) {
                    Text("Open App Info")
                }
            }

            Spacer(modifier = Modifier.height(8.dp))
            SetupRow(
                title = "4. Parent PIN (Required)",
                subtitle = if (hasParentPin) "Parent PIN set" else "Prevents controls from being changed or unpaired",
                done = hasParentPin,
                actionLabel = "Set PIN",
                onAction = onSetPin
            )

            if (!hasDeviceAdmin) {
                Spacer(modifier = Modifier.height(8.dp))
                SetupRow(
                    title = "Optional: Uninstall Protection",
                    subtitle = "Enable Device Admin to alert if protection removal is attempted",
                    done = false,
                    actionLabel = "Enable",
                    onAction = {
                        val intent = Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN).apply {
                            putExtra(
                                DevicePolicyManager.EXTRA_DEVICE_ADMIN,
                                ComponentName(context, AdminReceiver::class.java)
                            )
                            putExtra(
                                DevicePolicyManager.EXTRA_ADD_EXPLANATION,
                                "Helps prevent unapproved removal of SproutShield protection."
                            )
                        }
                        context.startActivity(intent)
                    }
                )
            }
        }
    }
}

@Composable
private fun SetupRow(
    title: String,
    subtitle: String,
    done: Boolean,
    actionLabel: String,
    onAction: () -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        if (done) {
            Text(
                text = "Done",
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.primary
            )
        } else {
            Button(onClick = onAction) {
                Text(actionLabel)
            }
        }
    }
}
