package com.sproutshield.child.ui.home

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.sproutshield.child.R
import com.sproutshield.child.admin.AdminReceiver
import com.sproutshield.child.service.PrivateDnsInfo
import com.sproutshield.child.service.ScreenTimeTracker
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutErrorBg
import com.sproutshield.child.ui.theme.SproutErrorFg
import com.sproutshield.child.ui.theme.SproutOnPrimaryContainer
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer
import com.sproutshield.child.ui.theme.SproutSuccessBg
import com.sproutshield.child.ui.theme.SproutSuccessFg
import com.sproutshield.child.ui.theme.SproutSurface
import com.sproutshield.child.ui.theme.SproutSurfaceHighest
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle

internal object ProtectionIntents {
    fun openAccessibilitySettings(context: Context) {
        context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
    }

    fun openUsageAccessSettings(context: Context) {
        context.startActivity(ScreenTimeTracker.usageAccessSettingsIntent())
    }

    fun openNotificationListenerSettings(context: Context) {
        context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
    }

    fun openNetworkSettings(context: Context) {
        context.startActivity(Intent(Settings.ACTION_WIRELESS_SETTINGS))
    }

    fun openAppLocationSettings(context: Context) {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
            data = Uri.fromParts("package", context.packageName, null)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(intent)
    }

    fun openAppDetailsSettings(context: Context) {
        // Android 13+ hides the "Allow restricted settings" overflow menu when App info
        // is opened directly from within the same app. Opening the Apps list and letting
        // the user tap SproutShield from there keeps the menu visible.
        val intent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            Intent(Settings.ACTION_APPLICATION_SETTINGS)
        } else {
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                data = Uri.fromParts("package", context.packageName, null)
            }
        }
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun openDeviceAdminSetup(context: Context) {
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
}

private data class SetupStepSpec(
    val title: String,
    val subtitle: String,
    val done: Boolean,
    val actionLabel: String,
    val showRestrictedTip: Boolean = false,
    val onAction: () -> Unit
)

@Composable
internal fun PrivateDnsConflictBanner(
    privateDnsInfo: PrivateDnsInfo,
    modifier: Modifier = Modifier
) {
    if (!privateDnsInfo.conflict) return
    val context = LocalContext.current

    SproutSectionCard(
        modifier = modifier,
        containerColor = SproutErrorBg,
        borderColor = Color(0xFFFCA5A5),
        contentPadding = PaddingValues(16.dp)
    ) {
        Row(verticalAlignment = Alignment.Top) {
            Icon(
                painter = painterResource(R.drawable.ic_alert_triangle),
                contentDescription = null,
                tint = SproutErrorFg,
                modifier = Modifier
                    .padding(top = 2.dp)
                    .size(20.dp)
            )
            Spacer(modifier = Modifier.width(10.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Private DNS conflict detected",
                    style = MaterialTheme.typography.titleSmall,
                    color = SproutErrorFg
                )
                Text(
                    text = "Android Private DNS (${privateDnsInfo.serverName}) overrides SproutShield Web Shield. Switch Private DNS to Automatic or Off.",
                    style = MaterialTheme.typography.bodySmall,
                    color = SproutErrorFg,
                    modifier = Modifier.padding(top = 4.dp, bottom = 10.dp)
                )
                OutlinedButton(
                    onClick = { ProtectionIntents.openNetworkSettings(context) },
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, SproutErrorFg.copy(alpha = 0.4f)),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = SproutErrorFg),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
                    modifier = Modifier.height(36.dp)
                ) {
                    Text("Open Network Settings", style = MaterialTheme.typography.labelMedium)
                }
            }
        }
    }
}

/**
 * Guided setup checklist card shown until Web Shield VPN, Accessibility, Usage Access,
 * and Parent PIN are configured. Designed for quick, guided initial setup.
 */
@Composable
internal fun ProtectionSetupCard(
    webFilteringEnabled: Boolean,
    isVpnActive: Boolean,
    hasAccessibility: Boolean,
    hasUsagePerm: Boolean,
    hasParentPin: Boolean,
    hasDeviceAdmin: Boolean,
    hasNotificationAccess: Boolean = false,
    privateDnsInfo: PrivateDnsInfo,
    onEnableWebShield: () -> Unit,
    onSetPin: () -> Unit,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    val allCoreReady = (!webFilteringEnabled || isVpnActive) && hasAccessibility && hasUsagePerm && hasParentPin

    if (privateDnsInfo.conflict) {
        PrivateDnsConflictBanner(
            privateDnsInfo = privateDnsInfo,
            modifier = Modifier.padding(bottom = 12.dp)
        )
    }

    if (allCoreReady) return

    val coreSteps = buildList {
        if (webFilteringEnabled) {
            add(
                SetupStepSpec(
                    title = "Web & SafeSearch Shield",
                    subtitle = if (isVpnActive) {
                        "Active — filtering unsafe websites"
                    } else {
                        "Allow local DNS filtering (1 tap)"
                    },
                    done = isVpnActive,
                    actionLabel = "Turn on",
                    onAction = onEnableWebShield
                )
            )
        }
        add(
            SetupStepSpec(
                title = "App Limits & Risk Shield",
                subtitle = if (hasAccessibility) {
                    "Accessibility protection active"
                } else {
                    "Needed for app blocking & safety alerts"
                },
                done = hasAccessibility,
                actionLabel = "Enable",
                showRestrictedTip = !hasAccessibility && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU,
                onAction = { ProtectionIntents.openAccessibilitySettings(context) }
            )
        )
        add(
            SetupStepSpec(
                title = "Screen Time Reporting",
                subtitle = if (hasUsagePerm) {
                    "Usage access granted"
                } else {
                    "Shows daily app screen time"
                },
                done = hasUsagePerm,
                actionLabel = "Allow",
                onAction = { ProtectionIntents.openUsageAccessSettings(context) }
            )
        )
        add(
            SetupStepSpec(
                title = "Parent PIN (Required)",
                subtitle = if (hasParentPin) {
                    "Parent PIN configured"
                } else {
                    "Locks controls and prevents unpairing"
                },
                done = hasParentPin,
                actionLabel = "Set PIN",
                onAction = onSetPin
            )
        )
    }

    val completedCount = coreSteps.count { it.done }
    val totalCount = coreSteps.size.coerceAtLeast(1)

    SproutSectionCard(
        modifier = modifier.padding(bottom = 14.dp),
        contentPadding = PaddingValues(18.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Finish device setup",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Text(
                    text = "Complete these quick steps to activate protection.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 2.dp)
                )
            }
            Spacer(modifier = Modifier.width(8.dp))
            SproutStatusPill(
                text = "$completedCount / $totalCount ready",
                tone = if (completedCount == totalCount) StatusTone.Success else StatusTone.Primary
            )
        }

        LinearProgressIndicator(
            progress = { completedCount.toFloat() / totalCount.toFloat() },
            color = SproutPrimary,
            trackColor = SproutSurfaceHighest,
            drawStopIndicator = {},
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 12.dp, bottom = 14.dp)
                .height(6.dp)
                .clip(CircleShape)
        )

        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            coreSteps.forEachIndexed { index, step ->
                SetupStepCard(
                    stepNumber = index + 1,
                    title = step.title,
                    subtitle = step.subtitle,
                    done = step.done,
                    actionLabel = step.actionLabel,
                    onAction = step.onAction,
                    extraContent = if (step.showRestrictedTip) {
                        {
                            Surface(
                                color = SproutSurfaceSubtle,
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(top = 10.dp)
                            ) {
                                Column(modifier = Modifier.padding(10.dp)) {
                                    Text(
                                        text = "Sideloaded APK? If Accessibility is grayed out, open Apps → SproutShield → ⋮ menu (top-right) → Allow restricted settings.",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                    Spacer(modifier = Modifier.height(8.dp))
                                    OutlinedButton(
                                        onClick = { ProtectionIntents.openAppDetailsSettings(context) },
                                        shape = RoundedCornerShape(8.dp),
                                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                        modifier = Modifier.height(32.dp)
                                    ) {
                                        Text("Open Apps", style = MaterialTheme.typography.labelSmall)
                                    }
                                }
                            }
                        }
                    } else null
                )
            }

            if (!hasNotificationAccess) {
                SetupStepCard(
                    stepNumber = null,
                    title = "Background Message Protection",
                    subtitle = "Optional · Scans incoming chat notifications before they are opened",
                    done = false,
                    actionLabel = "Enable",
                    outlinedAction = true,
                    onAction = { ProtectionIntents.openNotificationListenerSettings(context) }
                )
            }

            if (!hasDeviceAdmin) {
                SetupStepCard(
                    stepNumber = null,
                    title = "Uninstall Protection",
                    subtitle = "Optional · Device Admin alerts if removal is attempted",
                    done = false,
                    actionLabel = "Enable",
                    outlinedAction = true,
                    onAction = { ProtectionIntents.openDeviceAdminSetup(context) }
                )
            }
        }
    }
}

@Composable
private fun SetupStepCard(
    stepNumber: Int?,
    title: String,
    subtitle: String,
    done: Boolean,
    actionLabel: String,
    onAction: () -> Unit,
    outlinedAction: Boolean = false,
    extraContent: (@Composable () -> Unit)? = null
) {
    val bgColor = if (done) SproutSurfaceSubtle else SproutSurface
    val borderColor = if (done) Color.Transparent else SproutBorder

    Surface(
        shape = RoundedCornerShape(14.dp),
        color = bgColor,
        border = if (borderColor != Color.Transparent) BorderStroke(1.dp, borderColor) else null,
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(
                    modifier = Modifier
                        .size(30.dp)
                        .clip(CircleShape)
                        .background(
                            when {
                                done -> SproutSuccessBg
                                stepNumber != null -> SproutPrimaryContainer
                                else -> SproutSurfaceSubtle
                            }
                        ),
                    contentAlignment = Alignment.Center
                ) {
                    if (done) {
                        Icon(
                            painter = painterResource(R.drawable.ic_check),
                            contentDescription = "Ready",
                            tint = SproutSuccessFg,
                            modifier = Modifier.size(16.dp)
                        )
                    } else {
                        Text(
                            text = stepNumber?.toString() ?: "+",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.Bold,
                            color = if (stepNumber != null) SproutOnPrimaryContainer else MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }

                Spacer(modifier = Modifier.width(12.dp))

                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = title,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                    Text(
                        text = subtitle,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 1.dp)
                    )
                }

                Spacer(modifier = Modifier.width(10.dp))

                if (done) {
                    SproutStatusPill(
                        text = "Ready",
                        tone = StatusTone.Success,
                        iconRes = R.drawable.ic_check
                    )
                } else if (outlinedAction) {
                    OutlinedButton(
                        onClick = onAction,
                        shape = RoundedCornerShape(10.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                        modifier = Modifier.height(36.dp)
                    ) {
                        Text(actionLabel, style = MaterialTheme.typography.labelMedium)
                    }
                } else {
                    FilledTonalButton(
                        onClick = onAction,
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.filledTonalButtonColors(
                            containerColor = SproutPrimary,
                            contentColor = Color.White
                        ),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 4.dp),
                        modifier = Modifier.height(36.dp)
                    ) {
                        Text(actionLabel, style = MaterialTheme.typography.labelMedium)
                    }
                }
            }

            if (extraContent != null) {
                extraContent()
            }
        }
    }
}
