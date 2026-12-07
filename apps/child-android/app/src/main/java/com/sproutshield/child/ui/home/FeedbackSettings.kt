package com.sproutshield.child.ui.home

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy
import com.sproutshield.child.R
import com.sproutshield.child.data.local.AlertFeedback
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.ml.LighthouseConfig
import com.sproutshield.child.service.InteractiveFeedback
import com.sproutshield.child.ui.components.SproutRowDivider
import com.sproutshield.child.ui.components.SproutSettingsRow
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.SproutSwitchRow
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutError
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun FeedbackSettings(
    storage: SecureStorage,
    authorizeToggle: (() -> Unit) -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val revision by InteractiveFeedback.revision.collectAsState()
    val entries = remember(revision) { storage.feedbackEntries }
    val enabled = remember(revision) { storage.feedbackEnabled }
    val autoLogEnabled = remember(revision) { storage.llmAutoFeedbackEnabled }
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    var inbox by remember { mutableStateOf(false) }
    var confirmEnable by remember { mutableStateOf(false) }
    var confirmEnableAutoLog by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }

    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (!granted) {
            status = "Notifications are off. Use Review captured alerts here or enable notifications in Android Settings."
        }
    }

    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/x-ndjson")) { uri ->
        if (uri != null) {
            scope.launch {
                status = try {
                    withContext(Dispatchers.IO) {
                        val jsonl = AlertFeedback.jsonLines(storage.feedbackEntries)
                        requireNotNull(context.contentResolver.openOutputStream(uri, "wt"))
                            .bufferedWriter(Charsets.UTF_8)
                            .use { it.write(jsonl) }
                    }
                    "Feedback exported."
                } catch (_: Exception) {
                    "Export failed. Choose a writable destination."
                }
            }
        }
    }

    Column(modifier = Modifier.fillMaxWidth()) {
        SproutSwitchRow(
            title = "Interactive debug feedback",
            subtitle = if (enabled) {
                "Capturing alert previews locally (${entries.size} saved)"
            } else {
                "Store recent alert text locally for rating"
            },
            checked = enabled,
            onCheckedChange = { wantEnabled ->
                if (!wantEnabled) {
                    authorizeToggle { InteractiveFeedback.setEnabled(context, false) }
                } else {
                    confirmEnable = true
                }
            },
            iconRes = R.drawable.ic_message,
            iconTone = if (enabled) StatusTone.Primary else StatusTone.Neutral
        )

        SproutRowDivider()
        SproutSwitchRow(
            title = "Auto-log AI verdicts for training",
            subtitle = if (autoLogEnabled) {
                "Auto-labeling AI-reviewed checks (${entries.count { it.FeedbackTag != null }} rated)"
            } else {
                "Save AI second-opinion labels (alerts & false alarms) locally"
            },
            checked = autoLogEnabled,
            onCheckedChange = { wantEnabled ->
                if (!wantEnabled) {
                    authorizeToggle { InteractiveFeedback.setLlmAutoLogEnabled(context, false) }
                } else {
                    confirmEnableAutoLog = true
                }
            },
            iconRes = R.drawable.ic_sliders,
            iconTone = if (autoLogEnabled) StatusTone.Primary else StatusTone.Neutral
        )

        if (enabled || autoLogEnabled || entries.isNotEmpty()) {
            SproutRowDivider()
            SproutSettingsRow(
                title = "Review captured alerts",
                subtitle = if (entries.isEmpty()) "No alerts captured yet" else "Tap to inspect or rate local alerts",
                iconRes = R.drawable.ic_sliders,
                iconTone = StatusTone.Neutral,
                statusText = "${entries.size}",
                statusTone = if (entries.isNotEmpty()) StatusTone.Primary else StatusTone.Neutral,
                onClick = { inbox = true }
            )

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 16.dp, end = 16.dp, bottom = 14.dp, top = 2.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                val hasRated = entries.any { it.FeedbackTag != null }
                OutlinedButton(
                    enabled = hasRated,
                    onClick = { export.launch("feedback.jsonl") },
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                    modifier = Modifier
                        .weight(1f)
                        .height(38.dp)
                ) {
                    Icon(
                        painter = painterResource(R.drawable.ic_download),
                        contentDescription = null,
                        modifier = Modifier.size(15.dp)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text("Export rated", style = MaterialTheme.typography.labelMedium, maxLines = 1)
                }

                if (entries.isNotEmpty()) {
                    OutlinedButton(
                        onClick = { confirmClear = true },
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = SproutError),
                        border = BorderStroke(1.dp, SproutError.copy(alpha = 0.35f)),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                        modifier = Modifier
                            .weight(1f)
                            .height(38.dp)
                    ) {
                        Icon(
                            painter = painterResource(R.drawable.ic_trash),
                            contentDescription = null,
                            modifier = Modifier.size(15.dp)
                        )
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("Clear local", style = MaterialTheme.typography.labelMedium, maxLines = 1)
                    }
                }
            }
        }

        if (status.isNotEmpty()) {
            Text(
                text = status,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 12.dp)
            )
        }
    }

    if (confirmEnable || confirmClear) {
        AlertDialog(
            onDismissRequest = {
                confirmEnable = false
                confirmClear = false
            },
            title = {
                Text(if (confirmEnable) "Enable debug feedback?" else "Delete all local feedback?")
            },
            text = {
                Text(
                    if (confirmEnable) {
                        "Keep up to 512 characters of analyzed text per alert in encrypted app storage. " +
                            "Anyone using the unlocked device can rate a notification without the parent PIN. Exporting requires access to Parent Settings. Use only with test data."
                    } else {
                        "Pending and rated entries will be removed. Previously exported copies are not affected."
                    }
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    if (confirmEnable) {
                        authorizeToggle {
                            InteractiveFeedback.setEnabled(context, true)
                            if (Build.VERSION.SDK_INT >= 33 &&
                                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                            ) {
                                permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                            }
                        }
                    } else {
                        InteractiveFeedback.clear(context)
                    }
                    confirmEnable = false
                    confirmClear = false
                }) {
                    Text(
                        text = if (confirmEnable) "Enable" else "Delete",
                        color = if (confirmEnable) SproutPrimary else SproutError
                    )
                }
            },
            dismissButton = {
                TextButton(onClick = {
                    confirmEnable = false
                    confirmClear = false
                }) { Text("Cancel") }
            }
        )
    }

    if (confirmEnableAutoLog) {
        AlertDialog(
            onDismissRequest = { confirmEnableAutoLog = false },
            title = { Text("Enable AI training feedback?") },
            text = {
                Text(
                    "When Extra AI second-opinion check evaluates text, save up to 512 characters and the AI's verdict " +
                        "(true positive, wrong category, or suppressed false positive) in encrypted local storage without notifications. " +
                        "Export via Parent Settings as feedback.jsonl for model training."
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    authorizeToggle { InteractiveFeedback.setLlmAutoLogEnabled(context, true) }
                    confirmEnableAutoLog = false
                }) {
                    Text("Enable", color = SproutPrimary)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmEnableAutoLog = false }) { Text("Cancel") }
            }
        )
    }

    val secure = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn)
    if (inbox && selected == null) {
        AlertDialog(
            properties = secure,
            onDismissRequest = { inbox = false },
            title = { Text("Alert feedback (${entries.size})") },
            text = {
                Column(
                    modifier = Modifier
                        .heightIn(max = 360.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (entries.isEmpty()) {
                        Text(
                            text = "No alerts captured yet.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    entries.sortedByDescending { it.Timestamp }.forEach { item ->
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = SproutSurfaceSubtle,
                            border = BorderStroke(1.dp, SproutBorder),
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { selected = item.Id }
                        ) {
                            Row(
                                modifier = Modifier.padding(12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = item.Category,
                                        style = MaterialTheme.typography.bodyMedium,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Text(
                                        text = item.Timestamp,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                                Spacer(modifier = Modifier.width(8.dp))
                                SproutStatusPill(
                                    text = item.FeedbackTag?.replace('_', ' ') ?: "Not rated",
                                    tone = if (item.FeedbackTag != null) StatusTone.Success else StatusTone.Neutral
                                )
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { inbox = false }) { Text("Close") }
            }
        )
    }

    val entry = entries.find { it.Id == selected }
    if (entry != null) {
        FeedbackRatingDialog(entry, enabled || autoLogEnabled) { selected = null }
    } else if (selected != null) {
        LaunchedEffect(selected) { selected = null }
    }
}

@Composable
internal fun FeedbackRatingDialog(entry: AlertFeedback, enabled: Boolean, close: () -> Unit) {
    val context = LocalContext.current
    key(entry.Id) {
        var tag by rememberSaveable { mutableStateOf(entry.FeedbackTag) }
        var expected by rememberSaveable {
            mutableStateOf(entry.ExpectedCategory?.takeIf { it in LighthouseConfig.CATEGORIES })
        }
        AlertDialog(
            properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn),
            onDismissRequest = close,
            title = { Text("Rate this alert") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = entry.Category,
                            style = MaterialTheme.typography.titleSmall
                        )
                        SproutStatusPill(
                            text = entry.Severity,
                            tone = if (entry.Severity == "high") StatusTone.Danger else StatusTone.Warning
                        )
                    }
                    Text(
                        text = entry.Timestamp,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    if (entry.TextPreview.isNotEmpty()) {
                        Surface(
                            color = SproutSurfaceSubtle,
                            shape = RoundedCornerShape(10.dp),
                            border = BorderStroke(1.dp, SproutBorder),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Text(
                                text = entry.TextPreview,
                                style = MaterialTheme.typography.bodySmall,
                                modifier = Modifier.padding(10.dp)
                            )
                        }
                    }
                    if (enabled) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            OutlinedButton(
                                onClick = {
                                    if (entry.rate("true_positive", null) == null) {
                                        tag = "true_positive"
                                    } else if (InteractiveFeedback.rate(context, entry.Id, "true_positive", null)) {
                                        close()
                                    }
                                },
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("Correct alert", maxLines = 1, style = MaterialTheme.typography.labelMedium)
                            }
                            OutlinedButton(
                                onClick = {
                                    if (InteractiveFeedback.rate(context, entry.Id, "false_positive", null)) {
                                        close()
                                    }
                                },
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.weight(1f)
                            ) {
                                Text("Actually safe", maxLines = 1, style = MaterialTheme.typography.labelMedium)
                            }
                        }
                        Choice(tag ?: "Choose rating", AlertFeedback.tags) { tag = it }
                        if (tag == "wrong_category" || tag == "missed_threat" ||
                            (tag == "true_positive" && entry.Category !in LighthouseConfig.CATEGORIES && entry.TextPreview.isNotEmpty())
                        ) {
                            Choice(
                                expected ?: "Choose expected category",
                                LighthouseConfig.CATEGORIES.filterNot { tag == "wrong_category" && it == entry.Category }
                            ) { expected = it }
                        }
                    } else {
                        Text("Rating: ${entry.FeedbackTag} • ${entry.ExpectedCategory}")
                    }
                }
            },
            confirmButton = {
                val expectedForTag = if (tag == "true_positive" && entry.Category in LighthouseConfig.CATEGORIES) null else expected
                TextButton(
                    enabled = enabled && tag?.let { entry.rate(it, expectedForTag) } != null,
                    onClick = {
                        if (InteractiveFeedback.rate(context, entry.Id, tag.orEmpty(), expectedForTag)) {
                            close()
                        }
                    }
                ) { Text("Save rating") }
            },
            dismissButton = {
                TextButton(onClick = close) { Text("Close") }
            }
        )
    }
}

@Composable
private fun Choice(label: String, options: List<String>, onSelect: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        Surface(
            shape = RoundedCornerShape(10.dp),
            color = SproutPrimaryContainer.copy(alpha = 0.55f),
            border = BorderStroke(1.dp, SproutBorder),
            modifier = Modifier
                .fillMaxWidth()
                .clickable { open = true }
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = label.replace('_', ' '),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Icon(
                    painter = painterResource(R.drawable.ic_chevron_down),
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(16.dp)
                )
            }
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { option ->
                DropdownMenuItem(
                    text = { Text(option.replace('_', ' ')) },
                    onClick = {
                        onSelect(option)
                        open = false
                    }
                )
            }
        }
    }
}
