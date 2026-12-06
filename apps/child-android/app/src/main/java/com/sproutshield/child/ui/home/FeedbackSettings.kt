package com.sproutshield.child.ui.home

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy
import com.sproutshield.child.data.local.AlertFeedback
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.ml.LighthouseConfig
import com.sproutshield.child.service.InteractiveFeedback
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun FeedbackSettings(storage: SecureStorage, authorizeToggle: (() -> Unit) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val revision by InteractiveFeedback.revision.collectAsState()
    val entries = remember(revision) { storage.feedbackEntries }
    val enabled = storage.feedbackEnabled
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    var inbox by remember { mutableStateOf(false) }
    var confirmEnable by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (!granted) status = "Notifications are off. Use Review feedback here, or enable notifications in Android Settings."
    }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/x-ndjson")) { uri ->
        if (uri != null) scope.launch {
            status = try {
                withContext(Dispatchers.IO) {
                    val jsonl = AlertFeedback.jsonLines(storage.feedbackEntries)
                    requireNotNull(context.contentResolver.openOutputStream(uri, "wt")).bufferedWriter(Charsets.UTF_8).use {
                        it.write(jsonl)
                    }
                }
                "Feedback exported."
            } catch (_: Exception) {
                "Export failed. Choose a writable destination."
            }
        }
    }
    OutlinedButton(onClick = {
        if (enabled) authorizeToggle { InteractiveFeedback.setEnabled(context, false) } else confirmEnable = true
    }) { Text("Interactive debug feedback: ${if (enabled) "On" else "Off"}") }
    if (enabled || entries.isNotEmpty()) {
        TextButton(onClick = { inbox = true }) { Text("Review feedback (${entries.size})") }
        TextButton(enabled = entries.any { it.FeedbackTag != null }, onClick = { export.launch("feedback.jsonl") }) {
            Text("Export rated feedback (includes text)")
        }
        if (entries.isNotEmpty()) TextButton(onClick = { confirmClear = true }) { Text("Delete local feedback") }
    }
    if (status.isNotEmpty()) Text(status)
    if (confirmEnable || confirmClear) AlertDialog(
        onDismissRequest = { confirmEnable = false; confirmClear = false },
        title = { Text(if (confirmEnable) "Enable debug feedback?" else "Delete all local feedback?") },
        text = { Text(if (confirmEnable)
            "Keep up to 512 characters of analyzed text per alert in encrypted app storage. " +
                "Anyone using the unlocked device can rate a notification without the parent PIN. Exporting requires access to Parent Settings. Use only with test data."
            else "Pending and rated entries will be removed. Previously exported copies are not affected.") },
        confirmButton = { TextButton(onClick = {
            if (confirmEnable) {
                authorizeToggle {
                    InteractiveFeedback.setEnabled(context, true)
                    if (Build.VERSION.SDK_INT >= 33 &&
                        context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                    ) permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
            } else InteractiveFeedback.clear(context)
            confirmEnable = false
            confirmClear = false
        }) { Text(if (confirmEnable) "Enable" else "Delete") } },
        dismissButton = { TextButton(onClick = { confirmEnable = false; confirmClear = false }) { Text("Cancel") } }
    )
    val secure = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn)
    if (inbox && selected == null) AlertDialog(
        properties = secure, onDismissRequest = { inbox = false },
        title = { Text("Alert feedback") },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            if (entries.isEmpty()) Text("No alerts captured.")
            entries.sortedByDescending { it.Timestamp }.forEach {
                TextButton(onClick = { selected = it.Id }) {
                    Text("${it.Timestamp} • ${it.Category}: ${it.FeedbackTag ?: "Not rated"}")
                }
            }
        } },
        confirmButton = { TextButton(onClick = { inbox = false }) { Text("Close") } }
    )
    val entry = entries.find { it.Id == selected }
    if (entry != null) FeedbackRatingDialog(entry, enabled) { selected = null }
    else if (selected != null) LaunchedEffect(selected) { selected = null }
}

@Composable
internal fun FeedbackRatingDialog(entry: AlertFeedback, enabled: Boolean, close: () -> Unit) {
    val context = LocalContext.current
    key(entry.Id) {
        var tag by rememberSaveable { mutableStateOf(entry.FeedbackTag) }
        var expected by rememberSaveable { mutableStateOf(entry.ExpectedCategory?.takeIf { it in LighthouseConfig.CATEGORIES }) }
        AlertDialog(
            properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn), onDismissRequest = close,
            title = { Text("Rate this alert") },
            text = { Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("${entry.Timestamp}\n${entry.Category} • ${entry.Severity}")
                if (entry.TextPreview.isNotEmpty()) Text(entry.TextPreview)
                if (enabled) {
                    TextButton(onClick = {
                        if (entry.rate("true_positive", null) == null) {
                            tag = "true_positive"
                        } else if (InteractiveFeedback.rate(context, entry.Id, "true_positive", null)) close()
                    }) { Text("Correct alert") }
                    TextButton(onClick = {
                        if (InteractiveFeedback.rate(context, entry.Id, "false_positive", null)) close()
                    }) { Text("Actually safe") }
                    Choice(tag ?: "Choose rating", AlertFeedback.tags) { tag = it }
                    if (tag == "wrong_category" || tag == "missed_threat" ||
                        (tag == "true_positive" && entry.Category !in LighthouseConfig.CATEGORIES && entry.TextPreview.isNotEmpty())
                    ) Choice(expected ?: "Choose expected category",
                        LighthouseConfig.CATEGORIES.filterNot { tag == "wrong_category" && it == entry.Category }
                    ) { expected = it }
                } else Text("Rating: ${entry.FeedbackTag} • ${entry.ExpectedCategory}")
            } },
            confirmButton = {
                val expectedForTag = if (tag == "true_positive" && entry.Category in LighthouseConfig.CATEGORIES) null else expected
                TextButton(enabled = enabled && tag?.let { entry.rate(it, expectedForTag) } != null, onClick = {
                    if (InteractiveFeedback.rate(context, entry.Id, tag.orEmpty(), expectedForTag)) close()
                }) { Text("Save rating") }
            },
            dismissButton = { TextButton(onClick = close) { Text("Close") } }
        )
    }
}

@Composable
private fun Choice(label: String, options: List<String>, onSelect: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    androidx.compose.foundation.layout.Box {
        TextButton(onClick = { open = true }) { Text(label.replace('_', ' ')) }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { option ->
                DropdownMenuItem(text = { Text(option.replace('_', ' ')) }, onClick = { onSelect(option); open = false })
            }
        }
    }
}
