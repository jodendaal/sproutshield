package com.sproutshield.child.ui.home

import androidx.annotation.DrawableRes
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.sproutshield.child.R
import com.sproutshield.child.ui.components.SproutIconBadge
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBackground
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutSurface
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle
import com.sproutshield.child.ui.theme.SproutTeal
import com.sproutshield.child.ui.theme.SproutTextMuted
import com.sproutshield.child.ui.theme.SproutTextPrimary
import com.sproutshield.child.ui.theme.SproutTextSecondary

internal data class BlockScreenCopy(
    val badgeLabel: String,
    val tone: StatusTone,
    @DrawableRes val iconRes: Int,
    val headline: String,
    val message: String
)

internal fun buildBlockScreenCopy(
    targetName: String,
    reasonCode: String?,
    reasonMessage: String?,
    isWeb: Boolean
): BlockScreenCopy {
    val cleanTarget = targetName.trim().ifEmpty { if (isWeb) "This website" else "This app" }

    if (isWeb || reasonCode.equals("web_blocked", ignoreCase = true)) {
        return BlockScreenCopy(
            badgeLabel = "Website Blocked",
            tone = StatusTone.Danger,
            iconRes = R.drawable.ic_globe,
            headline = "$cleanTarget is blocked",
            message = reasonMessage ?: "$cleanTarget is blocked by your family's SproutShield policy."
        )
    }

    if (reasonCode != null) {
        if (reasonCode.startsWith("schedule:", ignoreCase = true)) {
            val scheduleName = reasonCode.removePrefix("schedule:").trim()
            val defaultMsg = if (scheduleName.isNotEmpty()) {
                "$cleanTarget is paused right now during your \"$scheduleName\" schedule."
            } else {
                "$cleanTarget is paused right now during an active family schedule."
            }
            return BlockScreenCopy(
                badgeLabel = "Active Schedule",
                tone = StatusTone.Warning,
                iconRes = R.drawable.ic_clock,
                headline = "$cleanTarget was closed",
                message = reasonMessage ?: defaultMsg
            )
        }

        if (reasonCode.startsWith("daily_app_limit:", ignoreCase = true)) {
            return BlockScreenCopy(
                badgeLabel = "Daily App Limit",
                tone = StatusTone.Warning,
                iconRes = R.drawable.ic_clock,
                headline = "Time's up for $cleanTarget",
                message = reasonMessage ?: "You've reached today's daily screen-time limit for $cleanTarget."
            )
        }

        if (reasonCode.equals("daily_device_limit", ignoreCase = true)) {
            return BlockScreenCopy(
                badgeLabel = "Daily Limit Reached",
                tone = StatusTone.Warning,
                iconRes = R.drawable.ic_clock,
                headline = "Daily screen-time limit reached",
                message = reasonMessage ?: "You've reached today's daily screen-time limit on this device."
            )
        }
    }

    return BlockScreenCopy(
        badgeLabel = "Family Policy",
        tone = StatusTone.Danger,
        iconRes = R.drawable.ic_lock,
        headline = "$cleanTarget was closed",
        message = reasonMessage ?: "$cleanTarget is blocked by your family's SproutShield policy."
    )
}

/**
 * Full-screen branded notice displayed when SproutShield closes a blocked or
 * time-limited app (or blocked website), so the user clearly understands why it ended.
 */
@Composable
fun AppBlockedScreen(
    appName: String,
    reasonCode: String?,
    reasonMessage: String?,
    isWeb: Boolean = false,
    allowTimeRequests: Boolean = false,
    hasPendingRequest: Boolean = false,
    isRequestingTime: Boolean = false,
    timeRequestStatus: String? = null,
    onRequestMoreTime: ((Int, String?) -> Unit)? = null,
    onCheckApproval: (() -> Unit)? = null,
    onGoHome: () -> Unit,
    onOpenDashboard: () -> Unit,
    modifier: Modifier = Modifier
) {
    val copy = buildBlockScreenCopy(
        targetName = appName,
        reasonCode = reasonCode,
        reasonMessage = reasonMessage,
        isWeb = isWeb
    )
    val isTimeLimitBlock = !isWeb && reasonCode != null && (
        reasonCode.startsWith("daily_app_limit:", ignoreCase = true) ||
            reasonCode.equals("daily_device_limit", ignoreCase = true) ||
            reasonCode.startsWith("schedule:", ignoreCase = true)
        )
    val requestButtonLabel = when {
        reasonCode?.startsWith("daily_app_limit:", ignoreCase = true) == true -> "Request More Time for $appName"
        reasonCode?.startsWith("schedule:", ignoreCase = true) == true -> "Request More Time"
        else -> "Request More Screen Time"
    }
    val requestDialogTitle = when {
        reasonCode?.startsWith("daily_app_limit:", ignoreCase = true) == true -> "More time for $appName"
        reasonCode?.startsWith("schedule:", ignoreCase = true) == true -> {
            val sched = reasonCode.removePrefix("schedule:").trim()
            if (sched.isNotEmpty()) "Extend \"$sched\"" else "Request More Time"
        }
        else -> "Request More Screen Time"
    }
    val canRequestMoreTime = allowTimeRequests && isTimeLimitBlock && onRequestMoreTime != null
    var showRequestDialog by rememberSaveable { mutableStateOf(false) }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(SproutBackground)
            .statusBarsPadding()
            .navigationBarsPadding()
            .padding(horizontal = 20.dp, vertical = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween
    ) {
        // Branded SproutShield header pill
        Surface(
            shape = RoundedCornerShape(999.dp),
            color = SproutTeal
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    painter = painterResource(R.drawable.ic_shield_check),
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = "SproutShield",
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.Bold,
                    color = Color.White
                )
            }
        }

        // Centered explanation card
        SproutSectionCard(
            contentPadding = PaddingValues(24.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                SproutIconBadge(
                    iconRes = copy.iconRes,
                    contentDescription = copy.badgeLabel,
                    tone = copy.tone,
                    size = 64.dp,
                    iconSize = 30.dp
                )

                Spacer(modifier = Modifier.height(16.dp))

                SproutStatusPill(
                    text = copy.badgeLabel,
                    tone = copy.tone
                )

                Spacer(modifier = Modifier.height(14.dp))

                Text(
                    text = copy.headline,
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.Bold,
                    color = SproutTextPrimary,
                    textAlign = TextAlign.Center
                )

                Spacer(modifier = Modifier.height(10.dp))

                Text(
                    text = copy.message,
                    style = MaterialTheme.typography.bodyLarge,
                    color = SproutTextSecondary,
                    textAlign = TextAlign.Center
                )

                Spacer(modifier = Modifier.height(18.dp))

                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(SproutSurfaceSubtle, RoundedCornerShape(12.dp))
                        .padding(14.dp)
                ) {
                    Text(
                        text = timeRequestStatus
                            ?: if (canRequestMoreTime) {
                                "Need a bit more time? Send a quick request to a parent right from here."
                            } else {
                                "If you think this is a mistake or need more time, ask a parent or guardian to update your family policy."
                            },
                        style = MaterialTheme.typography.bodySmall,
                        color = if (timeRequestStatus != null) SproutPrimary else SproutTextSecondary,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth()
                    )
                }

                Spacer(modifier = Modifier.height(18.dp))

                if (canRequestMoreTime) {
                    if (hasPendingRequest && onCheckApproval != null) {
                        Button(
                            onClick = onCheckApproval,
                            enabled = !isRequestingTime,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(48.dp),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = SproutTeal,
                                contentColor = Color.White
                            )
                        ) {
                            Text(
                                text = if (isRequestingTime) "Checking…" else "Check if Approved",
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                    } else {
                        Button(
                            onClick = { showRequestDialog = true },
                            enabled = !isRequestingTime,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(48.dp),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = SproutTeal,
                                contentColor = Color.White
                            )
                        ) {
                            Text(
                                text = if (isRequestingTime) "Sending…" else requestButtonLabel,
                                style = MaterialTheme.typography.labelLarge,
                                fontWeight = FontWeight.SemiBold
                            )
                        }

                        if (timeRequestStatus != null && onCheckApproval != null) {
                            Spacer(modifier = Modifier.height(8.dp))
                            OutlinedButton(
                                onClick = onCheckApproval,
                                enabled = !isRequestingTime,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(44.dp),
                                shape = RoundedCornerShape(12.dp),
                                border = BorderStroke(1.dp, SproutPrimary)
                            ) {
                                Text(
                                    text = "Check if Approved",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = SproutPrimary
                                )
                            }
                        }
                    }

                    Spacer(modifier = Modifier.height(10.dp))
                }

                if (canRequestMoreTime) {
                    OutlinedButton(
                        onClick = onGoHome,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(46.dp),
                        shape = RoundedCornerShape(12.dp),
                        border = BorderStroke(1.dp, SproutBorder)
                    ) {
                        Text(
                            text = "Go to Home Screen",
                            style = MaterialTheme.typography.labelLarge,
                            color = SproutTextPrimary
                        )
                    }
                } else {
                    Button(
                        onClick = onGoHome,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(48.dp),
                        shape = RoundedCornerShape(12.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = SproutTeal,
                            contentColor = Color.White
                        )
                    ) {
                        Text(
                            text = "Go to Home Screen",
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                }

                Spacer(modifier = Modifier.height(10.dp))

                OutlinedButton(
                    onClick = onOpenDashboard,
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(46.dp),
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, SproutBorder)
                ) {
                    Text(
                        text = "Open SproutShield",
                        style = MaterialTheme.typography.labelLarge,
                        color = SproutTextPrimary
                    )
                }
            }
        }

        if (showRequestDialog && onRequestMoreTime != null) {
            var selectedMinutes by rememberSaveable { mutableIntStateOf(15) }
            var reason by rememberSaveable { mutableStateOf("") }
            AlertDialog(
                onDismissRequest = { showRequestDialog = false },
                containerColor = SproutSurface,
                shape = RoundedCornerShape(18.dp),
                title = {
                    Text(
                        text = requestDialogTitle,
                        style = MaterialTheme.typography.titleMedium
                    )
                },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text(
                            text = "Choose how much extra time to ask a parent for:",
                            style = MaterialTheme.typography.bodySmall,
                            color = SproutTextSecondary
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            listOf(15, 30, 60).forEach { mins ->
                                val selected = selectedMinutes == mins
                                OutlinedButton(
                                    onClick = { selectedMinutes = mins },
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, if (selected) SproutPrimary else SproutBorder),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(36.dp)
                                ) {
                                    Text(
                                        text = if (mins == 60) "1h" else "+${mins}m",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = if (selected) SproutPrimary else SproutTextSecondary
                                    )
                                }
                            }
                        }
                        OutlinedTextField(
                            value = reason,
                            onValueChange = { if (it.length <= 120) reason = it },
                            label = { Text("Reason (optional)") },
                            placeholder = { Text("e.g. Finishing a video") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                },
                confirmButton = {
                    Button(
                        onClick = {
                            showRequestDialog = false
                            onRequestMoreTime(selectedMinutes, reason.trim().takeIf { it.isNotEmpty() })
                        },
                        enabled = !isRequestingTime,
                        shape = RoundedCornerShape(10.dp)
                    ) {
                        Text("Send Request")
                    }
                },
                dismissButton = {
                    TextButton(onClick = { showRequestDialog = false }) {
                        Text("Cancel")
                    }
                }
            )
        }

        // Subtle footer caption
        Text(
            text = "Protected by your family's SproutShield safety agent",
            style = MaterialTheme.typography.labelSmall,
            color = SproutTextMuted,
            textAlign = TextAlign.Center
        )
    }
}
