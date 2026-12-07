package com.sproutshield.child.ui.home

import android.app.Activity
import android.content.Intent
import android.net.VpnService
import android.provider.Settings
import android.text.format.DateFormat
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.runtime.DisposableEffect
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.ml.ITextRiskAnalyzer
import com.sproutshield.child.ml.SelectableTextRiskAnalyzer
import com.sproutshield.child.service.AlertReporter
import com.sproutshield.child.service.AppUpdater
import com.sproutshield.child.service.LocationTracker
import com.sproutshield.child.service.InteractiveFeedback
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.ProtectionMonitor
import com.sproutshield.child.service.ScreenTimeTracker
import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.service.SproutWorker
import java.util.Date
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Home screen shown after pairing.
 *
 * It reminds the child that the device is protected and offers a button to
 * open accessibility settings if the service is not enabled.
 */
@Composable
fun HomeScreen(
    blockedPackage: String? = null,
    feedbackId: String? = null,
    justPaired: Boolean = false,
    onSetupAcknowledge: () -> Unit = {},
    onFeedbackOpened: () -> Unit = {},
    onSignOut: () -> Unit,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val storage = remember { SecureStorage.getInstance(context) }
    val repository = remember { ChildRepository.getInstance(context) }
    val alertReporter = remember { AlertReporter.getInstance(context) }
    val screenTimeTracker = remember { ScreenTimeTracker(context) }
    val locationTracker = remember { LocationTracker(context) }

    var hasParentPin by remember { mutableStateOf(storage.hasParentPin) }
    var parentUnlocked by remember { mutableStateOf(!storage.hasParentPin) }
    var showUnlockDialog by remember { mutableStateOf(false) }
    var pendingFeedbackToggle by remember { mutableStateOf<(() -> Unit)?>(null) }
    var showSetPinDialog by remember { mutableStateOf(false) }
    var pinInput by remember { mutableStateOf("") }
    var pinError by remember { mutableStateOf<String?>(null) }

    var analyzer by remember { mutableStateOf<ITextRiskAnalyzer?>(null) }
    var modelStatus by remember { mutableStateOf<String?>("Loading model...") }

    var todayUsage by remember { mutableStateOf<List<ScreenTimeTracker.AppUsageSummary>>(emptyList()) }
    var rangeDays by remember { mutableIntStateOf(1) }
    var hasUsagePerm by remember { mutableStateOf(screenTimeTracker.hasUsageStatsPermission()) }
    var isVpnActive by remember { mutableStateOf(SproutVpnService.isRunning) }
    var hasAccessibility by remember { mutableStateOf(ProtectionMonitor.isAccessibilityEnabled(context)) }
    var hasDeviceAdmin by remember { mutableStateOf(ProtectionMonitor.isDeviceAdminEnabled(context)) }
    var privateDnsInfo by remember { mutableStateOf(ProtectionMonitor.inspectPrivateDns(context)) }
    val activePolicy by PolicyCache.policy.collectAsState()
    var lastRefreshedAt by remember { mutableStateOf<String?>(null) }

    fun refreshProtectionState() {
        hasUsagePerm = screenTimeTracker.hasUsageStatsPermission()
        isVpnActive = SproutVpnService.isRunning
        hasAccessibility = ProtectionMonitor.isAccessibilityEnabled(context)
        hasDeviceAdmin = ProtectionMonitor.isDeviceAdminEnabled(context)
        privateDnsInfo = ProtectionMonitor.inspectPrivateDns(context)
        hasParentPin = storage.hasParentPin
    }

    val vpnPrepareLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK || VpnService.prepare(context) == null) {
            SproutVpnService.start(context)
            refreshProtectionState()
        }
    }

    fun requestWebShieldStart() {
        val prepareIntent = VpnService.prepare(context)
        if (prepareIntent != null) {
            vpnPrepareLauncher.launch(prepareIntent)
        } else {
            SproutVpnService.start(context)
            refreshProtectionState()
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                refreshProtectionState()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    var showDiagnostics by remember { mutableStateOf(false) }

    var updateManifest by remember { mutableStateOf<UpdateManifestDto?>(null) }
    var isCheckingForUpdates by remember { mutableStateOf(false) }
    var isUpdating by remember { mutableStateOf(false) }
    var updateStatus by remember { mutableStateOf<String?>(null) }

    var syncStatus by remember { mutableStateOf<String?>(null) }
    var isSyncing by remember { mutableStateOf(false) }
    var testMessage by remember { mutableStateOf("") }
    var isAnalyzing by remember { mutableStateOf(false) }
    var riskStatus by remember { mutableStateOf<String?>(null) }

    if (feedbackId != null) {
        val revision by InteractiveFeedback.revision.collectAsState()
        val pending = remember(feedbackId, revision) {
            if (storage.feedbackEnabled) storage.feedbackEntries.find { it.Id == feedbackId && it.FeedbackTag == null }
            else null
        }
        if (pending != null) FeedbackRatingDialog(pending, true, onFeedbackOpened)
        else LaunchedEffect(feedbackId) { onFeedbackOpened() }
    }

    fun refreshUsage(days: Int = rangeDays) {
        scope.launch {
            hasUsagePerm = screenTimeTracker.hasUsageStatsPermission()
            todayUsage = withContext(Dispatchers.IO) {
                screenTimeTracker.getUsageSummary(days = days, limit = 12)
            }
            lastRefreshedAt = if (hasUsagePerm) DateFormat.getTimeFormat(context).format(Date()) else null
        }
    }

    suspend fun checkForUpdates(manual: Boolean) {
        isCheckingForUpdates = true
        updateManifest = null
        updateStatus = "Checking for updates..."
        try {
            repository.getLatestUpdate()
                .onSuccess { manifest ->
                    val mode = PolicyCache.current().mlSettings.autoUpdateMode
                    if (manifest.updateAvailable && (manual || mode == "all" || manifest.required)) {
                        updateManifest = manifest
                        updateStatus = null
                    } else {
                        updateStatus = if (manual) "You're up to date (v${BuildConfig.VERSION_NAME})." else null
                    }
                }
                .onFailure { updateStatus = "Could not check for updates: ${it.localizedMessage}" }
        } finally {
            isCheckingForUpdates = false
        }
    }

    LaunchedEffect(Unit) {
        PolicyCache.ensureLoaded(context)
        refreshProtectionState()
        refreshUsage(1)
        if (justPaired || PolicyCache.current().version == 0) {
            repository.syncPolicy().onSuccess { response ->
                val policy = PolicyCache.persistAndUpdate(context, response)
                if (policy.webFiltering.enabled && VpnService.prepare(context) == null) {
                    SproutVpnService.start(context)
                }
            }
            onSetupAcknowledge()
        } else {
            SproutVpnService.startIfEnabledAndPrepared(context)
        }
        if (!storage.hasParentPin) {
            pinInput = ""
            pinError = null
            showSetPinDialog = true
        }
        refreshProtectionState()
        val mode = PolicyCache.current().mlSettings.autoUpdateMode
        if (mode != "off") {
            checkForUpdates(manual = false)
        }
        analyzer = withContext(Dispatchers.IO) {
            SelectableTextRiskAnalyzer.create(context)
        }
        modelStatus = null
    }

    fun manualSync() {
        isSyncing = true
        syncStatus = null
        scope.launch {
            val results = mutableListOf<String>()
            repository.syncPolicy().onSuccess { response ->
                val policy = PolicyCache.persistAndUpdate(context, response)
                if (policy.webFiltering.enabled) {
                    SproutVpnService.startIfEnabledAndPrepared(context)
                } else {
                    SproutVpnService.stop(context)
                }
                results.add("Policy v${policy.version} synced")
            }.onFailure {
                results.add("Policy failed: ${it.localizedMessage}")
            }

            if (screenTimeTracker.hasUsageStatsPermission()) {
                val batch = withContext(Dispatchers.IO) { screenTimeTracker.collectPendingUsage() }
                if (batch.entries.isNotEmpty()) {
                    repository.postUsage(batch.entries).onSuccess {
                        screenTimeTracker.markSynced(batch.windowEndMs)
                        results.add("Uploaded ${batch.entries.size} usage sessions")
                    }.onFailure {
                        results.add("Usage failed: ${it.localizedMessage}")
                    }
                } else {
                    results.add("No new usage yet")
                }
            } else {
                results.add("Usage access not granted")
            }

            if (locationTracker.hasPermission()) {
                val loc = withContext(Dispatchers.IO) { locationTracker.getLastLocation() }
                if (loc != null) {
                    repository.postLocation(loc.first, loc.second).onSuccess {
                        results.add("Location updated")
                    }.onFailure {
                        results.add("Location failed: ${it.localizedMessage}")
                    }
                }
            }

            repository.checkIn(ProtectionMonitor.collectStatus(context)).onSuccess {
                results.add("Checked in")
            }.onFailure {
                results.add("Check-in failed: ${it.localizedMessage}")
            }
            refreshProtectionState()
            syncStatus = results.joinToString("\n")
            isSyncing = false
        }
    }

    fun sendTestAlert() {
        scope.launch {
            repository.sendAlert(
                AlertRequest(
                    category = "manual_test",
                    severity = "low",
                    summary = "Manual test alert from protected device"
                )
            ).onSuccess {
                syncStatus = "Test alert sent"
                InteractiveFeedback.capture(context, "manual_test", "low", alertId = it.id)
            }.onFailure {
                syncStatus = "Alert failed: ${it.localizedMessage}"
            }
        }
    }

    fun analyzeTestMessage() {
        val currentAnalyzer = analyzer
        if (currentAnalyzer == null) {
            riskStatus = "Model not loaded. Run scripts/fetch-keeper.sh and rebuild."
            return
        }
        val input = testMessage
        if (input.isBlank()) {
            riskStatus = "Enter a message to analyse"
            return
        }
        isAnalyzing = true
        riskStatus = null
        scope.launch {
            val result = withContext(Dispatchers.IO) {
                val ml = PolicyCache.current().mlSettings
                if (currentAnalyzer is SelectableTextRiskAnalyzer) {
                    currentAnalyzer.selectProfile(ml.mlModel)
                }
                currentAnalyzer.minRisk = ml.riskThreshold
                currentAnalyzer.analyze(input)
            }
            isAnalyzing = false
            riskStatus = if (result != null) {
                if (result.severity == "high" || result.severity == "review") {
                    alertReporter.report(
                        category = result.category,
                        severity = result.severity,
                        summary = "${result.category.replaceFirstChar { it.uppercase() }} detected via manual test",
                        details = "Confidence: ${"%.1f".format(result.confidence * 100)}%, inference: ${result.ms}ms",
                        confidence = result.confidence,
                        feedbackText = input
                    )
                }
                "${result.category} — ${result.severity} (${"%.1f".format(result.confidence * 100)}%) in ${result.ms}ms"
            } else {
                "No risk detected"
            }
        }
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        // Header
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text(
                    text = "My Activity",
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    text = "Protected by SproutShield",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            OutlinedButton(onClick = { refreshUsage() }) {
                Text("Refresh")
            }
        }

        blockedPackage?.let {
            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 12.dp)
            ) {
                Text(
                    text = "\u26a0 $it is blocked by your family policy.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                    modifier = Modifier.padding(12.dp)
                )
            }
        }

        if (updateManifest?.required == true) {
            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 12.dp)
            ) {
                Text(
                    text = "Update required (v${updateManifest?.latestVersion}). Please open Parent Settings to install the update.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                    modifier = Modifier.padding(12.dp)
                )
            }
        }

        ProtectionSetupCard(
            webFilteringEnabled = activePolicy.webFiltering.enabled,
            isVpnActive = isVpnActive,
            hasAccessibility = hasAccessibility,
            hasUsagePerm = hasUsagePerm,
            hasParentPin = hasParentPin,
            hasDeviceAdmin = hasDeviceAdmin,
            privateDnsInfo = privateDnsInfo,
            onEnableWebShield = ::requestWebShieldStart,
            onSetPin = {
                pinInput = ""
                pinError = null
                showSetPinDialog = true
            }
        )

        // Range selector pills
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            FilterChip(
                selected = rangeDays == 1,
                onClick = {
                    rangeDays = 1
                    refreshUsage(1)
                },
                label = { Text("Today") }
            )
            FilterChip(
                selected = rangeDays == 7,
                onClick = {
                    rangeDays = 7
                    refreshUsage(7)
                },
                label = { Text("Last 7 days") }
            )
        }

        val totalSeconds = todayUsage.sumOf { it.totalSeconds }

        // Summary card
        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 12.dp)
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "Total screen time",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Text(
                        text = if (hasUsagePerm) formatUsageDuration(totalSeconds) else "—",
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.primary
                    )
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "Apps used",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Text(
                        text = if (hasUsagePerm) todayUsage.size.toString() else "—",
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.Bold
                    )
                }
            }
        }

        // Category Donut Chart card
        if (hasUsagePerm && todayUsage.isNotEmpty() && totalSeconds > 0) {
            val categoryTotals = todayUsage
                .groupBy { it.category }
                .map { (cat, list) -> cat to list.sumOf { it.totalSeconds } }
                .sortedByDescending { it.second }

            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 12.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(
                        text = "Time by category",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(bottom = 12.dp)
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Canvas(
                            modifier = Modifier
                                .size(116.dp)
                                .padding(6.dp)
                        ) {
                            var startAngle = -90f
                            val strokeWidth = 22.dp.toPx()
                            for ((cat, sec) in categoryTotals) {
                                val sweep = (sec.toFloat() / totalSeconds.toFloat()) * 360f
                                if (sweep > 0.5f) {
                                    drawArc(
                                        color = categoryColor(cat),
                                        startAngle = startAngle,
                                        sweepAngle = sweep,
                                        useCenter = false,
                                        style = Stroke(width = strokeWidth, cap = StrokeCap.Butt)
                                    )
                                    startAngle += sweep
                                }
                            }
                        }

                        Spacer(modifier = Modifier.width(16.dp))

                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            categoryTotals.forEach { (cat, sec) ->
                                val pct = ((sec.toFloat() / totalSeconds.toFloat()) * 100f).toInt()
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .size(10.dp)
                                            .clip(CircleShape)
                                            .background(categoryColor(cat))
                                    )
                                    Spacer(modifier = Modifier.width(8.dp))
                                    Text(
                                        text = cat,
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = FontWeight.Medium,
                                        modifier = Modifier.weight(1f),
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Text(
                                        text = "${formatUsageDuration(sec)} · $pct%",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        // Top Apps card
        Card(
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 16.dp)
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Top apps",
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(bottom = 12.dp)
                )

                if (!hasUsagePerm) {
                    Text(
                        text = "Usage access is not enabled yet. Open Parent Settings to grant permission.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                } else if (todayUsage.isEmpty()) {
                    Text(
                        text = if (rangeDays == 1) "No screen time recorded yet today." else "No screen time recorded in the last 7 days.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                } else {
                    val maxSeconds = todayUsage.first().totalSeconds.coerceAtLeast(1)
                    todayUsage.forEach { item ->
                        val catColor = categoryColor(item.category)
                        Column(modifier = Modifier.padding(bottom = 12.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Row(
                                    modifier = Modifier.weight(1f),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    Text(
                                        text = item.displayName,
                                        style = MaterialTheme.typography.bodyMedium,
                                        fontWeight = FontWeight.Medium,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                    Spacer(modifier = Modifier.width(6.dp))
                                    Text(
                                        text = item.category,
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(MaterialTheme.colorScheme.surfaceContainerHighest)
                                            .padding(horizontal = 6.dp, vertical = 2.dp)
                                    )
                                }
                                Text(
                                    text = formatUsageDuration(item.totalSeconds),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.padding(start = 8.dp)
                                )
                            }
                            LinearProgressIndicator(
                                progress = { (item.totalSeconds.toFloat() / maxSeconds.toFloat()).coerceIn(0.04f, 1f) },
                                color = catColor,
                                trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                                drawStopIndicator = {},
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(7.dp)
                                    .padding(top = 4.dp)
                                    .clip(RoundedCornerShape(4.dp))
                            )
                        }
                    }
                }
            }
        }

        // Parent Settings section
        if (!parentUnlocked) {
            Button(
                onClick = {
                    pinInput = ""
                    pinError = null
                    showUnlockDialog = true
                },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Parent Settings")
            }
        } else {
            // 1. Device & Sync card
            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 12.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "Parent Settings",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.SemiBold
                        )
                        if (hasParentPin) {
                            TextButton(onClick = { parentUnlocked = false }) {
                                Text("Lock")
                            }
                        }
                    }

                    FeedbackSettings(storage) { toggle ->
                        if (!storage.hasParentPin) toggle() else {
                            pendingFeedbackToggle = toggle
                            pinInput = ""
                            pinError = null
                            showUnlockDialog = true
                        }
                    }
                    Spacer(modifier = Modifier.height(8.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        OutlinedButton(
                            onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text("Accessibility", maxLines = 1)
                        }
                        OutlinedButton(
                            onClick = { context.startActivity(ScreenTimeTracker.usageAccessSettingsIntent()) },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text("Usage access", maxLines = 1)
                        }
                    }

                    Spacer(modifier = Modifier.height(8.dp))

                    OutlinedButton(
                        onClick = {
                            if (isVpnActive) {
                                SproutVpnService.stop(context)
                                refreshProtectionState()
                            } else {
                                requestWebShieldStart()
                            }
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(if (isVpnActive) "Web Shield active (Tap to pause)" else "Enable Web Shield (VPN)")
                    }

                    Spacer(modifier = Modifier.height(8.dp))

                    Button(
                        onClick = ::manualSync,
                        enabled = !isSyncing,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        if (isSyncing) {
                            CircularProgressIndicator(
                                modifier = Modifier
                                    .size(16.dp)
                                    .padding(end = 8.dp),
                                strokeWidth = 2.dp
                            )
                        }
                        Text("Sync policy & usage now")
                    }

                    syncStatus?.let {
                        Text(
                            text = it,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 8.dp)
                        )
                    }

                    HorizontalDivider(modifier = Modifier.padding(vertical = 12.dp))

                    OutlinedButton(
                        onClick = { scope.launch { checkForUpdates(manual = true) } },
                        enabled = !isCheckingForUpdates && !isUpdating,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        if (isCheckingForUpdates) {
                            CircularProgressIndicator(
                                modifier = Modifier
                                    .size(16.dp)
                                    .padding(end = 8.dp),
                                strokeWidth = 2.dp
                            )
                        }
                        Text("Check for updates")
                    }

                    updateManifest?.let { manifest ->
                        if (manifest.updateAvailable) {
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(bottom = 12.dp)
                            ) {
                                Text(
                                    text = if (manifest.required) {
                                        "Required update available: v${manifest.latestVersion}"
                                    } else {
                                        "Update available: v${manifest.latestVersion}"
                                    },
                                    style = MaterialTheme.typography.titleSmall,
                                    color = if (manifest.required) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
                                    modifier = Modifier.padding(bottom = 6.dp)
                                )
                                Button(
                                    onClick = {
                                        if (!AppUpdater.canRequestPackageInstalls(context)) {
                                            updateStatus = "Enable 'Allow from this source', then tap Update again."
                                            context.startActivity(AppUpdater.installPermissionIntent(context))
                                            return@Button
                                        }
                                        isUpdating = true
                                        updateStatus = "Downloading & verifying v${manifest.latestVersion}…"
                                        scope.launch {
                                            try {
                                                AppUpdater.downloadAndLaunchInstaller(context, manifest)
                                                    .onSuccess { updateStatus = "Installer opened." }
                                                    .onFailure { updateStatus = "Update failed: ${it.localizedMessage}" }
                                            } finally {
                                                isUpdating = false
                                            }
                                        }
                                    },
                                    enabled = !isUpdating && !isCheckingForUpdates,
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    if (isUpdating) {
                                        CircularProgressIndicator(
                                            modifier = Modifier
                                                .size(16.dp)
                                                .padding(end = 8.dp),
                                            strokeWidth = 2.dp
                                        )
                                    }
                                    Text("Download & Install v${manifest.latestVersion}")
                                }
                            }
                        }
                    }

                    updateStatus?.let {
                        Text(
                            text = it,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 4.dp, bottom = 12.dp)
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        OutlinedButton(
                            onClick = {
                                pinInput = ""
                                pinError = null
                                showSetPinDialog = true
                            },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text(if (hasParentPin) "Change PIN" else "Set PIN", maxLines = 1)
                        }
                        OutlinedButton(
                            onClick = onSignOut,
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                            modifier = Modifier.weight(1f)
                        ) {
                            Text("Unpair device", maxLines = 1)
                        }
                    }
                }
            }

            // 2. Collapsible Diagnostics & Testing card (hidden by default for cleaner everyday UX)
            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 16.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "Diagnostics & Testing",
                            style = MaterialTheme.typography.titleSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        TextButton(onClick = { showDiagnostics = !showDiagnostics }) {
                            Text(if (showDiagnostics) "Hide" else "Show")
                        }
                    }

                    if (showDiagnostics) {
                        modelStatus?.let {
                            Text(
                                text = it,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(bottom = 8.dp)
                            )
                        }

                        OutlinedButton(
                            onClick = ::sendTestAlert,
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(bottom = 10.dp)
                        ) {
                            Text("Send test alert")
                        }

                        OutlinedTextField(
                            value = testMessage,
                            onValueChange = { testMessage = it },
                            label = { Text("Sample text to test local model") },
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(bottom = 8.dp)
                        )

                        Button(
                            onClick = ::analyzeTestMessage,
                            enabled = !isAnalyzing,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            if (isAnalyzing) {
                                CircularProgressIndicator(
                                    modifier = Modifier
                                        .size(16.dp)
                                        .padding(end = 8.dp),
                                    strokeWidth = 2.dp
                                )
                            }
                            Text("Analyse message")
                        }

                        riskStatus?.let {
                            Text(
                                text = it,
                                style = MaterialTheme.typography.bodySmall,
                                modifier = Modifier.padding(top = 8.dp)
                            )
                        }
                    }
                }
            }
        }

        // Footer
        Text(
            text = "SproutShield v${BuildConfig.VERSION_NAME}" +
                (lastRefreshedAt?.let { " · Last refreshed at $it" } ?: ""),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 12.dp)
        )
    }

    if (showUnlockDialog) {
        AlertDialog(
            onDismissRequest = { showUnlockDialog = false; pendingFeedbackToggle = null },
            title = { Text("Enter parent PIN") },
            text = {
                Column {
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = {
                            pinInput = it.filter(Char::isDigit).take(8)
                            pinError = null
                        },
                        label = { Text("PIN") },
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                        singleLine = true
                    )
                    pinError?.let {
                        Text(
                            text = it,
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(top = 6.dp)
                        )
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    if (storage.verifyParentPin(pinInput)) {
                        val toggle = pendingFeedbackToggle
                        pendingFeedbackToggle = null
                        if (toggle != null) toggle() else parentUnlocked = true
                        showUnlockDialog = false
                    } else {
                        pinError = "Incorrect PIN"
                    }
                }) {
                    Text("Unlock")
                }
            },
            dismissButton = {
                TextButton(onClick = { showUnlockDialog = false; pendingFeedbackToggle = null }) {
                    Text("Cancel")
                }
            }
        )
    }

    if (showSetPinDialog) {
        val pinRequiredForSetup = !hasParentPin
        AlertDialog(
            onDismissRequest = { if (!pinRequiredForSetup) showSetPinDialog = false },
            properties = DialogProperties(
                dismissOnBackPress = !pinRequiredForSetup,
                dismissOnClickOutside = !pinRequiredForSetup
            ),
            title = { Text(if (hasParentPin) "Change parent PIN" else "Set required parent PIN") },
            text = {
                Column {
                    Text(
                        text = "Enter a 4–8 digit PIN to protect SproutShield controls from being changed or unpaired.",
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(bottom = 8.dp)
                    )
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = {
                            pinInput = it.filter(Char::isDigit).take(8)
                            pinError = null
                        },
                        label = { Text("New PIN (4–8 digits)") },
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                        singleLine = true
                    )
                    pinError?.let {
                        Text(
                            text = it,
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(top = 6.dp)
                        )
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    if (pinInput.length < 4) {
                        pinError = "PIN must be at least 4 digits"
                    } else {
                        storage.setParentPin(pinInput)
                        hasParentPin = true
                        parentUnlocked = false
                        showSetPinDialog = false
                    }
                }) {
                    Text("Save PIN")
                }
            },
            dismissButton = {
                if (!pinRequiredForSetup) {
                    TextButton(onClick = { showSetPinDialog = false }) {
                        Text("Cancel")
                    }
                }
            }
        )
    }
}

private fun formatUsageDuration(totalSeconds: Int): String {
    if (totalSeconds < 60) return "${totalSeconds}s"
    val mins = totalSeconds / 60
    val hours = mins / 60
    val remMins = mins % 60
    return if (hours > 0) "${hours}h ${remMins}m" else "${mins}m"
}

private fun categoryColor(category: String): Color = when (category) {
    "Social & Chat" -> Color(0xFF6366F1)
    "Games" -> Color(0xFFF59E0B)
    "Video & Music" -> Color(0xFFEC4899)
    "Browsing" -> Color(0xFF0EA5E9)
    "Productivity" -> Color(0xFF10B981)
    else -> Color(0xFF94A3B8)
}
