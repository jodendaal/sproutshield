package com.sproutshield.child.ui.home

import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.R
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.service.PrivateDnsInfo
import com.sproutshield.child.ui.components.SproutIconBadge
import com.sproutshield.child.ui.components.SproutRowDivider
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.components.SproutSectionHeader
import com.sproutshield.child.ui.components.SproutSettingsRow
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.SproutSwitchRow
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBackground
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutError
import com.sproutshield.child.ui.theme.SproutErrorBg
import com.sproutshield.child.ui.theme.SproutErrorFg
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer
import com.sproutshield.child.ui.theme.SproutSurface
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle

/**
 * Dedicated full-screen Parent Settings view, accessed from the child activity overview
 * after verifying the Parent PIN (when configured). Locking or navigating back automatically
 * returns to the child overview and locks parent controls.
 */
@Composable
internal fun ParentSettingsScreen(
    storage: SecureStorage,
    hasParentPin: Boolean,
    isVpnActive: Boolean,
    hasAccessibility: Boolean,
    hasUsagePerm: Boolean,
    hasDeviceAdmin: Boolean,
    hasNotificationAccess: Boolean,
    hasLocationPerm: Boolean,
    hasFineLocationPerm: Boolean,
    hasBackgroundLocationPerm: Boolean,
    privateDnsInfo: PrivateDnsInfo,
    isSyncing: Boolean,
    syncStatus: String?,
    updateManifest: UpdateManifestDto?,
    isCheckingForUpdates: Boolean,
    isUpdating: Boolean,
    updateStatus: String?,
    modelStatus: String?,
    testMessage: String,
    isAnalyzing: Boolean,
    riskStatus: String?,
    onTestMessageChange: (String) -> Unit,
    onToggleWebShield: (Boolean) -> Unit,
    onRequestLocationPermission: () -> Unit,
    onManualSync: () -> Unit,
    onCheckForUpdates: () -> Unit,
    onDownloadAndInstallUpdate: (UpdateManifestDto) -> Unit,
    onOpenSetPin: () -> Unit,
    onSignOut: () -> Unit,
    onSendTestAlert: () -> Unit,
    onAnalyzeTestMessage: () -> Unit,
    authorizeFeedbackToggle: (() -> Unit) -> Unit,
    onCloseAndLock: () -> Unit,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    var showDiagnostics by remember { mutableStateOf(false) }
    var confirmUnpair by remember { mutableStateOf(false) }

    BackHandler(onBack = onCloseAndLock)

    Scaffold(
        modifier = modifier.fillMaxSize(),
        containerColor = SproutBackground,
        topBar = {
            Surface(color = SproutSurface) {
                Column(modifier = Modifier.statusBarsPadding()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 8.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        IconButton(onClick = onCloseAndLock) {
                            Icon(
                                painter = painterResource(R.drawable.ic_arrow_back),
                                contentDescription = "Back",
                                tint = MaterialTheme.colorScheme.onSurface
                            )
                        }
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Parent Settings",
                                style = MaterialTheme.typography.titleLarge,
                                color = MaterialTheme.colorScheme.onSurface
                            )
                            Text(
                                text = "Permissions, updates & device security",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        FilledTonalButton(
                            onClick = if (hasParentPin) onCloseAndLock else onOpenSetPin,
                            shape = RoundedCornerShape(10.dp),
                            colors = ButtonDefaults.filledTonalButtonColors(
                                containerColor = if (hasParentPin) SproutSurfaceSubtle else SproutPrimaryContainer,
                                contentColor = MaterialTheme.colorScheme.onSurface
                            ),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                            modifier = Modifier
                                .padding(end = 8.dp)
                                .height(36.dp)
                        ) {
                            Icon(
                                painter = painterResource(if (hasParentPin) R.drawable.ic_lock else R.drawable.ic_key),
                                contentDescription = null,
                                modifier = Modifier.size(15.dp)
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = if (hasParentPin) "Lock" else "Set PIN",
                                style = MaterialTheme.typography.labelMedium
                            )
                        }
                    }
                    HorizontalDivider(color = SproutBorder, thickness = 0.8.dp)
                }
            }
        }
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            if (privateDnsInfo.conflict) {
                PrivateDnsConflictBanner(privateDnsInfo = privateDnsInfo)
            }

            if (updateManifest?.updateAvailable == true) {
                val isRequired = updateManifest.required
                SproutSectionCard(
                    containerColor = if (isRequired) SproutErrorBg else Color(0xFFF3FBF6),
                    borderColor = if (isRequired) Color(0xFFFCA5A5) else SproutPrimaryContainer,
                    contentPadding = PaddingValues(16.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        SproutIconBadge(
                            iconRes = R.drawable.ic_download,
                            contentDescription = null,
                            tone = if (isRequired) StatusTone.Danger else StatusTone.Success
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = if (isRequired) {
                                    "Required update: v${updateManifest.latestVersion}"
                                } else {
                                    "Update available: v${updateManifest.latestVersion}"
                                },
                                style = MaterialTheme.typography.titleSmall,
                                color = if (isRequired) SproutErrorFg else MaterialTheme.colorScheme.onSurface
                            )
                            Text(
                                text = "Installed: v${BuildConfig.VERSION_NAME}",
                                style = MaterialTheme.typography.bodySmall,
                                color = if (isRequired) SproutErrorFg else MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                    Button(
                        onClick = { onDownloadAndInstallUpdate(updateManifest) },
                        enabled = !isUpdating && !isCheckingForUpdates,
                        shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (isRequired) SproutError else SproutPrimary,
                            contentColor = Color.White
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(44.dp)
                    ) {
                        if (isUpdating) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(16.dp),
                                strokeWidth = 2.dp,
                                color = Color.White
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                        }
                        Text(
                            text = if (isUpdating) "Downloading…" else "Download & install v${updateManifest.latestVersion}",
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                }
            }

            // Group 1: Protection & Permissions
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                SproutSectionHeader(title = "Protection & permissions")
                SproutSectionCard {
                    SproutSwitchRow(
                        title = "Web Shield (VPN)",
                        subtitle = if (isVpnActive) {
                            "Active — filtering unsafe domains & SafeSearch"
                        } else {
                            "Paused — turn on to filter web traffic"
                        },
                        checked = isVpnActive,
                        onCheckedChange = onToggleWebShield,
                        iconRes = R.drawable.ic_globe
                    )
                    SproutRowDivider()
                    SproutSettingsRow(
                        title = "App Limits & Risk Shield",
                        subtitle = if (hasAccessibility) {
                            "Accessibility service active"
                        } else {
                            "Required for app rules & safety alerts"
                        },
                        iconRes = R.drawable.ic_apps,
                        iconTone = if (hasAccessibility) StatusTone.Success else StatusTone.Warning,
                        statusText = if (hasAccessibility) "Active" else "Turn on",
                        statusTone = if (hasAccessibility) StatusTone.Success else StatusTone.Warning,
                        onClick = { ProtectionIntents.openAccessibilitySettings(context) }
                    )
                    SproutRowDivider()
                    SproutSettingsRow(
                        title = "Screen Time Reporting",
                        subtitle = if (hasUsagePerm) {
                            "Usage access granted"
                        } else {
                            "Allow usage stats to report daily activity"
                        },
                        iconRes = R.drawable.ic_clock,
                        iconTone = if (hasUsagePerm) StatusTone.Success else StatusTone.Warning,
                        statusText = if (hasUsagePerm) "Granted" else "Allow",
                        statusTone = if (hasUsagePerm) StatusTone.Success else StatusTone.Warning,
                        onClick = { ProtectionIntents.openUsageAccessSettings(context) }
                    )
                    SproutRowDivider()
                    SproutSettingsRow(
                        title = "Background Message Protection",
                        subtitle = if (hasNotificationAccess) {
                            "Notification scanning active"
                        } else {
                            "Optional · Scan incoming DM/chat notifications"
                        },
                        iconRes = R.drawable.ic_message,
                        iconTone = if (hasNotificationAccess) StatusTone.Success else StatusTone.Neutral,
                        statusText = if (hasNotificationAccess) "Active" else "Optional",
                        statusTone = if (hasNotificationAccess) StatusTone.Success else StatusTone.Neutral,
                        onClick = { ProtectionIntents.openNotificationListenerSettings(context) }
                    )
                    SproutRowDivider()
                    val locationSubtitle = when {
                        !hasLocationPerm -> "Allow GPS so the dashboard uses real coordinates instead of IP"
                        !hasFineLocationPerm -> "Approximate only — enable Precise location for GPS accuracy"
                        !hasBackgroundLocationPerm -> "While in use only — choose 'Allow all the time' for background GPS"
                        else -> "Precise GPS active (including background sync)"
                    }
                    val locationStatusText = when {
                        !hasLocationPerm -> "Allow"
                        !hasFineLocationPerm -> "Precise"
                        !hasBackgroundLocationPerm -> "Always"
                        else -> "Active"
                    }
                    val locationAllGranted = hasLocationPerm && hasFineLocationPerm && hasBackgroundLocationPerm
                    SproutSettingsRow(
                        title = "Location & GPS",
                        subtitle = locationSubtitle,
                        iconRes = R.drawable.ic_map_pin,
                        iconTone = if (locationAllGranted) StatusTone.Success else StatusTone.Warning,
                        statusText = locationStatusText,
                        statusTone = if (locationAllGranted) StatusTone.Success else StatusTone.Warning,
                        onClick = onRequestLocationPermission
                    )
                    SproutRowDivider()
                    SproutSettingsRow(
                        title = "Uninstall Protection",
                        subtitle = if (hasDeviceAdmin) {
                            "Device Admin active"
                        } else {
                            "Optional alert if protection removal is attempted"
                        },
                        iconRes = R.drawable.ic_shield_check,
                        iconTone = if (hasDeviceAdmin) StatusTone.Success else StatusTone.Neutral,
                        statusText = if (hasDeviceAdmin) "Active" else "Optional",
                        statusTone = if (hasDeviceAdmin) StatusTone.Success else StatusTone.Neutral,
                        onClick = { ProtectionIntents.openDeviceAdminSetup(context) }
                    )
                    if (!hasAccessibility && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        SproutRowDivider()
                        SproutSettingsRow(
                            title = "Allow Restricted Settings",
                            subtitle = "Open Apps → SproutShield → ⋮ menu if Accessibility is grayed out",
                            iconRes = R.drawable.ic_smartphone,
                            iconTone = StatusTone.Primary,
                            onClick = { ProtectionIntents.openAppDetailsSettings(context) }
                        )
                    }
                }
            }

            // Group 2: Sync & Updates
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                SproutSectionHeader(title = "Sync & updates")
                SproutSectionCard {
                    SproutSettingsRow(
                        title = "Sync policy & usage now",
                        subtitle = if (isSyncing) {
                            "Syncing rules, usage, and device check-in…"
                        } else {
                            "Pull latest rules and upload pending activity"
                        },
                        iconRes = R.drawable.ic_refresh,
                        iconTone = StatusTone.Primary,
                        enabled = !isSyncing,
                        onClick = onManualSync,
                        trailing = {
                            if (isSyncing) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(18.dp),
                                    strokeWidth = 2.dp,
                                    color = SproutPrimary
                                )
                            } else {
                                SproutStatusPill(text = "Sync now", tone = StatusTone.Primary)
                            }
                        }
                    )

                    if (!syncStatus.isNullOrBlank()) {
                        Surface(
                            color = SproutSurfaceSubtle,
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(start = 16.dp, end = 16.dp, bottom = 12.dp)
                        ) {
                            Text(
                                text = syncStatus,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)
                            )
                        }
                    }

                    SproutRowDivider()

                    SproutSettingsRow(
                        title = "Check for updates",
                        subtitle = updateStatus ?: "Installed version v${BuildConfig.VERSION_NAME}",
                        iconRes = R.drawable.ic_download,
                        iconTone = StatusTone.Neutral,
                        enabled = !isCheckingForUpdates && !isUpdating,
                        onClick = onCheckForUpdates,
                        trailing = {
                            if (isCheckingForUpdates) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(18.dp),
                                    strokeWidth = 2.dp,
                                    color = SproutPrimary
                                )
                            } else {
                                SproutStatusPill(
                                    text = "v${BuildConfig.VERSION_NAME}",
                                    tone = StatusTone.Neutral
                                )
                            }
                        }
                    )
                }
            }

            // Group 3: Security & Pairing
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                SproutSectionHeader(title = "Security & pairing")
                SproutSectionCard {
                    SproutSettingsRow(
                        title = if (hasParentPin) "Change parent PIN" else "Set parent PIN",
                        subtitle = "4–8 digit PIN required to access these controls",
                        iconRes = R.drawable.ic_key,
                        iconTone = if (hasParentPin) StatusTone.Success else StatusTone.Warning,
                        statusText = if (hasParentPin) "Set" else "Required",
                        statusTone = if (hasParentPin) StatusTone.Success else StatusTone.Warning,
                        onClick = onOpenSetPin
                    )
                    SproutRowDivider()
                    SproutSettingsRow(
                        title = "Unpair device",
                        subtitle = "Disconnect from your family account and pause protection",
                        iconRes = R.drawable.ic_logout,
                        destructive = true,
                        onClick = { confirmUnpair = true }
                    )
                }
            }

            // Group 4: Collapsible Developer & Testing Tools
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                SproutSectionHeader(title = "Diagnostics & debug tools")
                SproutSectionCard {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { showDiagnostics = !showDiagnostics }
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        SproutIconBadge(
                            iconRes = R.drawable.ic_sliders,
                            contentDescription = null,
                            tone = StatusTone.Neutral
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Testing & interactive feedback",
                                style = MaterialTheme.typography.bodyLarge,
                                fontWeight = FontWeight.Medium
                            )
                            Text(
                                text = if (showDiagnostics) "Tap to collapse tools" else "Debug feedback inbox, test alert & AI check",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        Icon(
                            painter = painterResource(R.drawable.ic_chevron_down),
                            contentDescription = if (showDiagnostics) "Collapse" else "Expand",
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier
                                .size(18.dp)
                                .rotate(if (showDiagnostics) 180f else 0f)
                        )
                    }

                    AnimatedVisibility(visible = showDiagnostics) {
                        Column(modifier = Modifier.fillMaxWidth()) {
                            SproutRowDivider(insetIcon = false)

                            FeedbackSettings(
                                storage = storage,
                                authorizeToggle = authorizeFeedbackToggle
                            )

                            SproutRowDivider(insetIcon = false)

                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(16.dp),
                                verticalArrangement = Arrangement.spacedBy(10.dp)
                            ) {
                                modelStatus?.let {
                                    Text(
                                        text = it,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }

                                OutlinedButton(
                                    onClick = onSendTestAlert,
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(42.dp)
                                ) {
                                    Text("Send test alert to Parent Portal")
                                }

                                OutlinedTextField(
                                    value = testMessage,
                                    onValueChange = onTestMessageChange,
                                    label = { Text("Sample text to test local risk model") },
                                    shape = RoundedCornerShape(12.dp),
                                    colors = OutlinedTextFieldDefaults.colors(
                                        focusedBorderColor = SproutPrimary,
                                        unfocusedBorderColor = SproutBorder
                                    ),
                                    modifier = Modifier.fillMaxWidth()
                                )

                                FilledTonalButton(
                                    onClick = onAnalyzeTestMessage,
                                    enabled = !isAnalyzing,
                                    shape = RoundedCornerShape(10.dp),
                                    colors = ButtonDefaults.filledTonalButtonColors(
                                        containerColor = SproutPrimaryContainer,
                                        contentColor = MaterialTheme.colorScheme.onPrimaryContainer
                                    ),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(42.dp)
                                ) {
                                    if (isAnalyzing) {
                                        CircularProgressIndicator(
                                            modifier = Modifier.size(16.dp),
                                            strokeWidth = 2.dp
                                        )
                                        Spacer(modifier = Modifier.width(8.dp))
                                    }
                                    Text("Analyse message", fontWeight = FontWeight.SemiBold)
                                }

                                riskStatus?.let { resultText ->
                                    Surface(
                                        shape = RoundedCornerShape(10.dp),
                                        color = SproutSurfaceSubtle,
                                        border = BorderStroke(1.dp, SproutBorder),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        Text(
                                            text = resultText,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.onSurface,
                                            modifier = Modifier.padding(10.dp)
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Text(
                text = "SproutShield v${BuildConfig.VERSION_NAME}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier
                    .align(Alignment.CenterHorizontally)
                    .padding(vertical = 8.dp)
            )
        }
    }

    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this device?") },
            text = {
                Text(
                    "SproutShield will stop filtering web traffic and enforcing rules until this device is paired with a family account again."
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmUnpair = false
                    onSignOut()
                }) {
                    Text("Unpair device", color = SproutError, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmUnpair = false }) { Text("Cancel") }
            }
        )
    }
}
