package com.sproutshield.child.ui.home

import android.Manifest
import android.app.Activity
import android.net.VpnService
import android.os.Build
import android.text.format.DateFormat
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.app.ActivityCompat
import androidx.compose.animation.Crossfade
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.sproutshield.child.BuildConfig
import com.sproutshield.child.R
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.remote.model.DeviceTriageRequest
import com.sproutshield.child.data.remote.model.UpdateManifestDto
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.ml.ITextRiskAnalyzer
import com.sproutshield.child.ml.SelectableTextRiskAnalyzer
import com.sproutshield.child.service.AlertReporter
import com.sproutshield.child.service.AppUpdater
import com.sproutshield.child.service.InteractiveFeedback
import com.sproutshield.child.service.LocationTracker
import com.sproutshield.child.service.PendingTimeRequestStore
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.ProtectionMonitor
import com.sproutshield.child.service.ScreenTimeEvaluator
import com.sproutshield.child.service.ScreenTimeTracker
import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.service.SproutWorker
import com.sproutshield.child.service.TextScanDeduplicator
import com.sproutshield.child.service.dns.BlockedSiteEntry
import com.sproutshield.child.service.dns.BlockedSiteTracker
import com.sproutshield.child.ui.components.SproutIconBadge
import com.sproutshield.child.ui.components.SproutRowDivider
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBackground
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutErrorBg
import com.sproutshield.child.ui.theme.SproutErrorFg
import com.sproutshield.child.ui.theme.SproutOnPrimaryContainer
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer
import com.sproutshield.child.ui.theme.SproutSurface
import com.sproutshield.child.ui.theme.SproutSurfaceSubtle
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Main post-pairing experience.
 *
 * Shows a calm child-facing activity & protection overview by default, and opens
 * the dedicated [ParentSettingsScreen] behind the Parent PIN when needed.
 */
@Composable
fun HomeScreen(
    blockedPackage: String? = null,
    blockedReason: String? = null,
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
    val blockedSiteTracker = remember { BlockedSiteTracker.getInstance(context) }

    var hasParentPin by remember { mutableStateOf(storage.hasParentPin) }
    var showParentSettings by rememberSaveable { mutableStateOf(false) }
    var showUnlockDialog by remember { mutableStateOf(false) }
    var pendingFeedbackToggle by remember { mutableStateOf<(() -> Unit)?>(null) }
    var showSetPinDialog by remember { mutableStateOf(false) }
    var pinInput by remember { mutableStateOf("") }
    var pinError by remember { mutableStateOf<String?>(null) }

    var analyzer by remember { mutableStateOf<ITextRiskAnalyzer?>(null) }
    var modelStatus by remember { mutableStateOf<String?>("Loading model...") }

    var todayUsage by remember { mutableStateOf<List<ScreenTimeTracker.AppUsageSummary>>(emptyList()) }
    var dailyUsage by remember { mutableStateOf<List<ScreenTimeTracker.DailyUsageSummary>>(emptyList()) }
    var rangeDays by remember { mutableIntStateOf(1) }
    var hasUsagePerm by remember { mutableStateOf(screenTimeTracker.hasUsageStatsPermission()) }
    var isVpnActive by remember { mutableStateOf(SproutVpnService.isRunning) }
    var hasAccessibility by remember { mutableStateOf(ProtectionMonitor.isAccessibilityEnabled(context)) }
    var hasDeviceAdmin by remember { mutableStateOf(ProtectionMonitor.isDeviceAdminEnabled(context)) }
    var hasNotificationAccess by remember { mutableStateOf(ProtectionMonitor.isNotificationListenerEnabled(context)) }
    var hasLocationPerm by remember { mutableStateOf(locationTracker.hasPermission()) }
    var hasFineLocationPerm by remember { mutableStateOf(locationTracker.hasFineLocationPermission()) }
    var hasBackgroundLocationPerm by remember { mutableStateOf(locationTracker.hasBackgroundLocationPermission()) }
    var privateDnsInfo by remember { mutableStateOf(ProtectionMonitor.inspectPrivateDns(context)) }
    val activePolicy by PolicyCache.policy.collectAsState()
    val blockedSites by blockedSiteTracker.entries.collectAsState()
    var lastRefreshedAt by remember { mutableStateOf<String?>(null) }

    fun refreshProtectionState() {
        hasUsagePerm = screenTimeTracker.hasUsageStatsPermission()
        isVpnActive = SproutVpnService.isRunning
        hasAccessibility = ProtectionMonitor.isAccessibilityEnabled(context)
        hasDeviceAdmin = ProtectionMonitor.isDeviceAdminEnabled(context)
        hasNotificationAccess = ProtectionMonitor.isNotificationListenerEnabled(context)
        hasLocationPerm = locationTracker.hasPermission()
        hasFineLocationPerm = locationTracker.hasFineLocationPermission()
        hasBackgroundLocationPerm = locationTracker.hasBackgroundLocationPermission()
        privateDnsInfo = ProtectionMonitor.inspectPrivateDns(context)
        hasParentPin = storage.hasParentPin
    }

    val backgroundLocationLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        refreshProtectionState()
    }

    val foregroundLocationLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        refreshProtectionState()
        val hasFg = locationTracker.hasPermission()
        if (hasFg &&
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            !locationTracker.hasBackgroundLocationPermission()
        ) {
            backgroundLocationLauncher.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        } else if (!hasFg) {
            val activity = context as? Activity
            val canAskAgain = activity != null &&
                ActivityCompat.shouldShowRequestPermissionRationale(
                    activity,
                    Manifest.permission.ACCESS_FINE_LOCATION
                )
            if (!canAskAgain) {
                ProtectionIntents.openAppLocationSettings(context)
            }
        }
    }

    fun requestOrManageLocationPermission() {
        when {
            !locationTracker.hasPermission() || !locationTracker.hasFineLocationPermission() -> {
                foregroundLocationLauncher.launch(
                    arrayOf(
                        Manifest.permission.ACCESS_FINE_LOCATION,
                        Manifest.permission.ACCESS_COARSE_LOCATION
                    )
                )
            }
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && !locationTracker.hasBackgroundLocationPermission() -> {
                backgroundLocationLauncher.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
            }
            else -> {
                ProtectionIntents.openAppLocationSettings(context)
            }
        }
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

    var updateManifest by remember { mutableStateOf<UpdateManifestDto?>(null) }
    var isCheckingForUpdates by remember { mutableStateOf(false) }
    var isUpdating by remember { mutableStateOf(false) }
    var updateStatus by remember { mutableStateOf<String?>(null) }

    var syncStatus by remember { mutableStateOf<String?>(null) }
    var isSyncing by remember { mutableStateOf(false) }
    var isCheckingIn by remember { mutableStateOf(false) }
    var checkInStatus by remember { mutableStateOf<String?>(null) }
    var isRequestingTime by remember { mutableStateOf(false) }
    var timeRequestStatus by remember { mutableStateOf<String?>(null) }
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
            dailyUsage = withContext(Dispatchers.IO) {
                screenTimeTracker.getDailyUsageSummary(days = days, limit = 8)
            }
            lastRefreshedAt = if (hasUsagePerm) DateFormat.getTimeFormat(context).format(Date()) else null
        }
    }

    suspend fun checkForUpdates(manual: Boolean) {
        isCheckingForUpdates = true
        updateManifest = null
        updateStatus = if (manual) "Checking for updates..." else null
        try {
            repository.getLatestUpdate(forceRefresh = manual)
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

    fun downloadAndInstallUpdate(manifest: UpdateManifestDto) {
        if (!AppUpdater.canRequestPackageInstalls(context)) {
            updateStatus = "Enable 'Allow from this source', then tap Install again."
            context.startActivity(AppUpdater.installPermissionIntent(context))
            return
        }
        isUpdating = true
        updateStatus = "Downloading & verifying v${manifest.latestVersion}..."
        scope.launch {
            try {
                AppUpdater.downloadAndLaunchInstaller(context, manifest)
                    .onSuccess { updateStatus = "Installing update... Follow the prompt if shown." }
                    .onFailure { err ->
                        if (err.message?.contains("HTTP 404") == true) {
                            val fresh = repository.getLatestUpdate(forceRefresh = true).getOrNull()
                            if (
                                fresh != null &&
                                fresh.updateAvailable &&
                                (fresh.latestVersion != manifest.latestVersion || fresh.downloadUrl != manifest.downloadUrl)
                            ) {
                                updateManifest = fresh
                                updateStatus = "Found newer release v${fresh.latestVersion}. Tap Download & install again."
                            } else {
                                updateStatus = "Update failed: ${err.localizedMessage}"
                            }
                        } else {
                            updateStatus = "Update failed: ${err.localizedMessage}"
                        }
                    }
            } finally {
                isUpdating = false
            }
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
        analyzer = SelectableTextRiskAnalyzer.getShared(context)
        modelStatus = null
    }

    fun manualSync() {
        isSyncing = true
        syncStatus = null
        scope.launch {
            val results = mutableListOf<String>()
            repository.syncPolicy().onSuccess { response ->
                val policy = PolicyCache.persistAndUpdate(context, response)
                if (policy.shouldRunWebShield()) {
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
                val fix = withContext(Dispatchers.IO) { locationTracker.getCurrentOrLastLocationFix(preferFresh = true) }
                if (fix != null) {
                    repository.postLocation(
                        latitude = fix.latitude,
                        longitude = fix.longitude,
                        accuracyMeters = fix.accuracyMeters,
                        source = fix.source,
                        precision = fix.precision
                    ).onSuccess {
                        SproutWorker.recordUploadedLocation(context, fix.latitude, fix.longitude)
                        results.add("Location updated")
                    }.onFailure {
                        results.add("Location failed: ${it.localizedMessage}")
                    }
                } else {
                    results.add("GPS fix unavailable")
                }
            } else {
                results.add("Location permission not granted")
            }

            repository.checkIn(ProtectionMonitor.collectStatus(context)).onSuccess {
                results.add("Checked in")
            }.onFailure {
                results.add("Check-in failed: ${it.localizedMessage}")
            }
            refreshProtectionState()
            syncStatus = results.joinToString(" · ")
            isSyncing = false
        }
    }

    fun sendFamilyCheckIn(note: String?) {
        isCheckingIn = true
        checkInStatus = null
        scope.launch {
            val fix = if (locationTracker.hasPermission()) {
                withContext(Dispatchers.IO) {
                    runCatching { locationTracker.getCurrentOrLastLocationFix(preferFresh = true) }.getOrNull()
                }
            } else {
                null
            }
            repository.postLocationCheckIn(
                latitude = fix?.latitude,
                longitude = fix?.longitude,
                note = note,
                accuracyMeters = fix?.accuracyMeters,
                source = fix?.source,
                precision = fix?.precision
            )
                .onSuccess { res ->
                    if (fix != null) {
                        SproutWorker.recordUploadedLocation(context, fix.latitude, fix.longitude)
                    }
                    checkInStatus = res.summary ?: "Check-in sent to your family!"
                }
                .onFailure { err ->
                    checkInStatus = "Check-in failed: ${err.localizedMessage}"
                }
            isCheckingIn = false
        }
    }

    fun sendTimeRequest(minutes: Int, reqScope: String, reqTarget: String?, reason: String?) {
        isRequestingTime = true
        timeRequestStatus = null
        scope.launch {
            repository.requestMoreTime(
                requestedMinutes = minutes,
                scope = reqScope,
                target = reqTarget,
                reason = reason
            )
                .onSuccess { req ->
                    PendingTimeRequestStore.savePending(context, reqScope, reqTarget, req.requestedMinutes)
                    val forLabel = reqTarget?.let { " for $it" } ?: ""
                    timeRequestStatus = "Asked parent for +${req.requestedMinutes}m$forLabel (pending)"
                }
                .onFailure { err ->
                    timeRequestStatus = "Request failed: ${err.localizedMessage ?: "Try again"}"
                }
            isRequestingTime = false
        }
    }

    fun checkTimeRequestStatus() {
        isRequestingTime = true
        scope.launch {
            // Pull latest policy so newly approved bonus time activates immediately on demand.
            manualSync()
            repository.getRecentTimeRequests()
                .onSuccess { list ->
                    val latest = list.firstOrNull()
                    timeRequestStatus = when (latest?.status) {
                        "approved" -> "Approved! +${latest.grantedMinutes ?: latest.requestedMinutes}m added"
                        "denied" -> latest.parentNote?.let { "Not this time: $it" } ?: "Parent declined this request"
                        "pending" -> "Still waiting for parent (+${latest.requestedMinutes}m)"
                        else -> "No recent time requests"
                    }
                }
                .onFailure { err ->
                    timeRequestStatus = "Could not check status: ${err.localizedMessage ?: "Try again"}"
                }
            isRequestingTime = false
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
            val ml = PolicyCache.current().mlSettings
            val preScreenThreshold = if (ml.llmAnalysisEnabled) ml.minPreScreenThreshold() else ml.riskThreshold
            val result = withContext(Dispatchers.IO) {
                if (currentAnalyzer is SelectableTextRiskAnalyzer) {
                    currentAnalyzer.analyzeConfigured(
                        text = input,
                        profileId = ml.mlModel,
                        alertThreshold = ml.riskThreshold,
                        categorySettings = ml.categorySettings,
                        minRisk = preScreenThreshold
                    )
                } else {
                    currentAnalyzer.minRisk = preScreenThreshold
                    currentAnalyzer.analyze(input)
                }
            }
            var finalStatus: String
            if (result != null && (result.severity == "high" || result.severity == "review") && ml.isCategoryEnabled(result.category)) {
                val triage = if (ml.llmAnalysisEnabled && storage.isPaired) {
                    withContext(Dispatchers.IO) {
                        repository.postTriage(
                            DeviceTriageRequest(
                                text = input,
                                source = "manual_test",
                                domain = null,
                                localCategory = result.category,
                                localSeverity = result.severity,
                                localConfidence = result.confidence,
                                fingerprint = TextScanDeduplicator.fingerprint(input)
                            )
                        ).getOrNull()
                    }
                } else {
                    null
                }
                if (triage != null && triage.triaged) {
                    InteractiveFeedback.captureLlmVerdict(
                        context = context,
                        localCategory = result.category,
                        localSeverity = result.severity,
                        text = input,
                        alertCreated = triage.alertCreated,
                        llmCategory = triage.category,
                        llmSeverity = triage.severity,
                        alertId = triage.alertId
                    )
                    if (triage.alertCreated) {
                        InteractiveFeedback.capture(
                            context = context,
                            category = triage.category ?: result.category,
                            severity = triage.severity ?: result.severity,
                            text = input,
                            alertId = triage.alertId
                        )
                        finalStatus = "AI confirmed: ${triage.category ?: result.category} — ${triage.severity ?: result.severity} (local ${"%.1f".format(result.confidence * 100)}% in ${result.ms}ms)"
                    } else {
                        finalStatus = "Suppressed by AI review (local: ${result.category} ${"%.1f".format(result.confidence * 100)}% in ${result.ms}ms)"
                    }
                } else {
                    if (result.risk >= ml.effectiveThreshold(result.category)) {
                        alertReporter.report(
                            category = result.category,
                            severity = result.severity,
                            summary = "${result.category.replaceFirstChar { it.uppercase() }} detected via manual test",
                            details = "Confidence: ${"%.1f".format(result.confidence * 100)}%, inference: ${result.ms}ms",
                            confidence = result.confidence,
                            feedbackText = input
                        )
                    }
                    finalStatus = "${result.category} — ${result.severity} (${"%.1f".format(result.confidence * 100)}%) in ${result.ms}ms"
                }
            } else if (result != null) {
                finalStatus = "${result.category} — ${result.severity} (${"%.1f".format(result.confidence * 100)}%) in ${result.ms}ms"
            } else {
                finalStatus = "No risk detected"
            }
            isAnalyzing = false
            riskStatus = finalStatus
        }
    }

    fun openParentSettings() {
        if (hasParentPin) {
            pinInput = ""
            pinError = null
            pendingFeedbackToggle = null
            showUnlockDialog = true
        } else {
            showParentSettings = true
        }
    }

    fun openSetPinDialog() {
        pinInput = ""
        pinError = null
        showSetPinDialog = true
    }

    Crossfade(
        targetState = showParentSettings,
        modifier = modifier.fillMaxSize(),
        label = "HomeToParentSettings"
    ) { inSettings ->
        if (inSettings) {
            ParentSettingsScreen(
                storage = storage,
                hasParentPin = hasParentPin,
                isVpnActive = isVpnActive,
                hasAccessibility = hasAccessibility,
                hasUsagePerm = hasUsagePerm,
                hasDeviceAdmin = hasDeviceAdmin,
                hasNotificationAccess = hasNotificationAccess,
                hasLocationPerm = hasLocationPerm,
                hasFineLocationPerm = hasFineLocationPerm,
                hasBackgroundLocationPerm = hasBackgroundLocationPerm,
                privateDnsInfo = privateDnsInfo,
                isSyncing = isSyncing,
                syncStatus = syncStatus,
                updateManifest = updateManifest,
                isCheckingForUpdates = isCheckingForUpdates,
                isUpdating = isUpdating,
                updateStatus = updateStatus,
                modelStatus = modelStatus,
                testMessage = testMessage,
                isAnalyzing = isAnalyzing,
                riskStatus = riskStatus,
                onTestMessageChange = { testMessage = it },
                onToggleWebShield = { enable ->
                    if (enable) {
                        requestWebShieldStart()
                    } else {
                        SproutVpnService.stop(context)
                        refreshProtectionState()
                    }
                },
                onRequestLocationPermission = ::requestOrManageLocationPermission,
                onManualSync = ::manualSync,
                onCheckForUpdates = { scope.launch { checkForUpdates(manual = true) } },
                onDownloadAndInstallUpdate = ::downloadAndInstallUpdate,
                onOpenSetPin = ::openSetPinDialog,
                onSignOut = {
                    showParentSettings = false
                    onSignOut()
                },
                onSendTestAlert = ::sendTestAlert,
                onAnalyzeTestMessage = ::analyzeTestMessage,
                authorizeFeedbackToggle = { toggle ->
                    if (showParentSettings || !storage.hasParentPin) {
                        toggle()
                    } else {
                        pendingFeedbackToggle = toggle
                        pinInput = ""
                        pinError = null
                        showUnlockDialog = true
                    }
                },
                onCloseAndLock = { showParentSettings = false }
            )
        } else {
            ChildActivityHome(
                repository = repository,
                blockedPackage = blockedPackage,
                blockedReason = blockedReason,
                internetPaused = ScreenTimeEvaluator.isInternetPaused(activePolicy.screenTime),
                isCheckingIn = isCheckingIn,
                checkInStatus = checkInStatus,
                onSendCheckIn = ::sendFamilyCheckIn,
                allowTimeRequests = activePolicy.screenTime.allowTimeRequests,
                limitedAppTargets = activePolicy.screenTime.appLimits.map { it.target },
                isRequestingTime = isRequestingTime,
                timeRequestStatus = timeRequestStatus,
                onRequestMoreTime = ::sendTimeRequest,
                onCheckTimeRequestStatus = ::checkTimeRequestStatus,
                updateManifest = updateManifest,
                webFilteringEnabled = activePolicy.shouldRunWebShield(),
                isVpnActive = isVpnActive,
                hasAccessibility = hasAccessibility,
                hasUsagePerm = hasUsagePerm,
                hasParentPin = hasParentPin,
                hasDeviceAdmin = hasDeviceAdmin,
                hasNotificationAccess = hasNotificationAccess,
                privateDnsInfo = privateDnsInfo,
                rangeDays = rangeDays,
                todayUsage = todayUsage,
                dailyUsage = dailyUsage,
                blockedSites = blockedSites,
                lastRefreshedAt = lastRefreshedAt,
                onRangeSelected = { days ->
                    rangeDays = days
                    refreshUsage(days)
                },
                onClearBlockedSites = { blockedSiteTracker.clear() },
                onRefresh = { refreshUsage() },
                onEnableWebShield = ::requestWebShieldStart,
                onSetPin = ::openSetPinDialog,
                onOpenParentSettings = ::openParentSettings
            )
        }
    }

    if (showUnlockDialog) {
        fun submitPinUnlock() {
            if (storage.verifyParentPin(pinInput)) {
                val toggle = pendingFeedbackToggle
                pendingFeedbackToggle = null
                showUnlockDialog = false
                if (toggle != null) toggle() else showParentSettings = true
            } else {
                pinError = "Incorrect PIN"
            }
        }

        AlertDialog(
            onDismissRequest = {
                showUnlockDialog = false
                pendingFeedbackToggle = null
            },
            title = { Text("Enter parent PIN") },
            text = {
                Column {
                    Text(
                        text = "Enter your PIN to access Parent Settings.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(bottom = 12.dp)
                    )
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = {
                            pinInput = it.filter(Char::isDigit).take(8)
                            pinError = null
                        },
                        label = { Text("PIN") },
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(
                            keyboardType = KeyboardType.NumberPassword,
                            imeAction = ImeAction.Done
                        ),
                        keyboardActions = KeyboardActions(onDone = { submitPinUnlock() }),
                        singleLine = true,
                        shape = RoundedCornerShape(12.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = SproutPrimary,
                            unfocusedBorderColor = SproutBorder
                        ),
                        modifier = Modifier.fillMaxWidth()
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
                Button(
                    onClick = ::submitPinUnlock,
                    shape = RoundedCornerShape(10.dp)
                ) {
                    Text("Unlock")
                }
            },
            dismissButton = {
                TextButton(onClick = {
                    showUnlockDialog = false
                    pendingFeedbackToggle = null
                }) {
                    Text("Cancel")
                }
            }
        )
    }

    if (showSetPinDialog) {
        val pinRequiredForSetup = !hasParentPin
        fun submitNewPin() {
            if (pinInput.length < 4) {
                pinError = "PIN must be at least 4 digits"
            } else {
                storage.setParentPin(pinInput)
                hasParentPin = true
                showSetPinDialog = false
            }
        }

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
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(bottom = 12.dp)
                    )
                    OutlinedTextField(
                        value = pinInput,
                        onValueChange = {
                            pinInput = it.filter(Char::isDigit).take(8)
                            pinError = null
                        },
                        label = { Text("New PIN (4–8 digits)") },
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(
                            keyboardType = KeyboardType.NumberPassword,
                            imeAction = ImeAction.Done
                        ),
                        keyboardActions = KeyboardActions(onDone = { submitNewPin() }),
                        singleLine = true,
                        shape = RoundedCornerShape(12.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = SproutPrimary,
                            unfocusedBorderColor = SproutBorder
                        ),
                        modifier = Modifier.fillMaxWidth()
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
                Button(
                    onClick = ::submitNewPin,
                    shape = RoundedCornerShape(10.dp)
                ) {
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

@Composable
private fun ChildActivityHome(
    repository: ChildRepository,
    blockedPackage: String?,
    blockedReason: String? = null,
    internetPaused: Boolean = false,
    isCheckingIn: Boolean = false,
    checkInStatus: String? = null,
    onSendCheckIn: (String?) -> Unit = {},
    allowTimeRequests: Boolean = true,
    limitedAppTargets: List<String> = emptyList(),
    isRequestingTime: Boolean = false,
    timeRequestStatus: String? = null,
    onRequestMoreTime: (Int, String, String?, String?) -> Unit = { _, _, _, _ -> },
    onCheckTimeRequestStatus: () -> Unit = {},
    updateManifest: UpdateManifestDto?,
    webFilteringEnabled: Boolean,
    isVpnActive: Boolean,
    hasAccessibility: Boolean,
    hasUsagePerm: Boolean,
    hasParentPin: Boolean,
    hasDeviceAdmin: Boolean,
    hasNotificationAccess: Boolean,
    privateDnsInfo: com.sproutshield.child.service.PrivateDnsInfo,
    rangeDays: Int,
    todayUsage: List<ScreenTimeTracker.AppUsageSummary>,
    dailyUsage: List<ScreenTimeTracker.DailyUsageSummary>,
    blockedSites: List<BlockedSiteEntry>,
    lastRefreshedAt: String?,
    onRangeSelected: (Int) -> Unit,
    onClearBlockedSites: () -> Unit,
    onRefresh: () -> Unit,
    onEnableWebShield: () -> Unit,
    onSetPin: () -> Unit,
    onOpenParentSettings: () -> Unit
) {
    val allCoreReady = (!webFilteringEnabled || isVpnActive) &&
        hasAccessibility && hasUsagePerm && hasParentPin && !privateDnsInfo.conflict
    var showCheckInDialog by rememberSaveable { mutableStateOf(false) }
    var activityTab by rememberSaveable { mutableIntStateOf(0) } // 0 = Screen Time, 1 = My Location

    Scaffold(
        modifier = Modifier.fillMaxSize(),
        containerColor = SproutBackground,
        topBar = {
            Surface(color = SproutSurface) {
                Column(modifier = Modifier.statusBarsPadding()) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            SproutIconBadge(
                                iconRes = R.drawable.ic_shield_check,
                                contentDescription = null,
                                tone = StatusTone.Primary,
                                size = 38.dp,
                                iconSize = 20.dp
                            )
                            Spacer(modifier = Modifier.width(10.dp))
                            Column {
                                Text(
                                    text = "SproutShield",
                                    style = MaterialTheme.typography.titleLarge,
                                    color = MaterialTheme.colorScheme.onSurface
                                )
                                Text(
                                    text = "My activity",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }

                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconButton(
                                onClick = onRefresh,
                                modifier = Modifier.size(38.dp)
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_refresh),
                                    contentDescription = "Refresh activity",
                                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.size(19.dp)
                                )
                            }
                            Spacer(modifier = Modifier.width(4.dp))
                            FilledTonalButton(
                                onClick = onOpenParentSettings,
                                shape = RoundedCornerShape(10.dp),
                                colors = ButtonDefaults.filledTonalButtonColors(
                                    containerColor = SproutSurfaceSubtle,
                                    contentColor = MaterialTheme.colorScheme.onSurface
                                ),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier.height(36.dp)
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_lock),
                                    contentDescription = null,
                                    modifier = Modifier.size(14.dp)
                                )
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("Parent", style = MaterialTheme.typography.labelMedium)
                            }
                        }
                    }
                    HorizontalDivider(color = SproutBorder, thickness = 0.8.dp)
                }
            }
        },
        bottomBar = {
            Column(modifier = Modifier.background(SproutSurface)) {
                HorizontalDivider(color = SproutBorder, thickness = 0.8.dp)
                NavigationBar(
                    containerColor = SproutSurface,
                    tonalElevation = 0.dp
                ) {
                    NavigationBarItem(
                        selected = activityTab == 0,
                        onClick = { activityTab = 0 },
                        icon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_clock),
                                contentDescription = "Screen Time",
                                modifier = Modifier.size(20.dp)
                            )
                        },
                        label = { Text("Screen Time") },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = SproutPrimary,
                            selectedTextColor = SproutPrimary,
                            indicatorColor = SproutPrimaryContainer,
                            unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    )
                    NavigationBarItem(
                        selected = activityTab == 1,
                        onClick = { activityTab = 1 },
                        icon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_map_pin),
                                contentDescription = "My Location",
                                modifier = Modifier.size(20.dp)
                            )
                        },
                        label = { Text("My Location") },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = SproutPrimary,
                            selectedTextColor = SproutPrimary,
                            indicatorColor = SproutPrimaryContainer,
                            unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    )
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
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            if (internetPaused) {
                SproutSectionCard(
                    containerColor = SproutErrorBg,
                    borderColor = Color(0xFFFCA5A5),
                    contentPadding = PaddingValues(14.dp),
                    modifier = Modifier.padding(bottom = 12.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            painter = painterResource(R.drawable.ic_alert_triangle),
                            contentDescription = null,
                            tint = SproutErrorFg,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Text(
                            text = "Internet access is currently paused by your family.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = SproutErrorFg
                        )
                    }
                }
            }

            blockedPackage?.let { pkg ->
                SproutSectionCard(
                    containerColor = SproutErrorBg,
                    borderColor = Color(0xFFFCA5A5),
                    contentPadding = PaddingValues(14.dp),
                    modifier = Modifier.padding(bottom = 12.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            painter = painterResource(R.drawable.ic_alert_triangle),
                            contentDescription = null,
                            tint = SproutErrorFg,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Text(
                            text = blockedReason ?: "$pkg is blocked by your family policy.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = SproutErrorFg
                        )
                    }
                }
            }

            if (updateManifest?.required == true) {
                SproutSectionCard(
                    containerColor = SproutErrorBg,
                    borderColor = Color(0xFFFCA5A5),
                    contentPadding = PaddingValues(14.dp),
                    modifier = Modifier.padding(bottom = 12.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Update required (v${updateManifest.latestVersion})",
                                style = MaterialTheme.typography.titleSmall,
                                color = SproutErrorFg
                            )
                            Text(
                                text = "Open Parent Settings to install this update.",
                                style = MaterialTheme.typography.bodySmall,
                                color = SproutErrorFg
                            )
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        OutlinedButton(
                            onClick = onOpenParentSettings,
                            shape = RoundedCornerShape(10.dp),
                            border = BorderStroke(1.dp, SproutErrorFg.copy(alpha = 0.4f)),
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = SproutErrorFg),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                            modifier = Modifier.height(34.dp)
                        ) {
                            Text("Settings", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }

            ProtectionSetupCard(
                webFilteringEnabled = webFilteringEnabled,
                isVpnActive = isVpnActive,
                hasAccessibility = hasAccessibility,
                hasUsagePerm = hasUsagePerm,
                hasParentPin = hasParentPin,
                hasDeviceAdmin = hasDeviceAdmin,
                hasNotificationAccess = hasNotificationAccess,
                privateDnsInfo = privateDnsInfo,
                onEnableWebShield = onEnableWebShield,
                onSetPin = onSetPin
            )

            if (activityTab == 1) {
                LocationHistorySection(repository = repository)
                Spacer(modifier = Modifier.height(16.dp))
                return@Column
            }

            SproutSectionCard(
                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                modifier = Modifier.padding(bottom = 14.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Row(
                        modifier = Modifier.weight(1f),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        SproutStatusPill(
                            text = if (allCoreReady) "Protected" else "Setup needed",
                            tone = if (allCoreReady) StatusTone.Success else StatusTone.Warning,
                            iconRes = if (allCoreReady) R.drawable.ic_check else R.drawable.ic_alert_triangle
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        val statusSubtitle = when {
                            isCheckingIn -> "Sending check-in…"
                            checkInStatus != null -> checkInStatus
                            allCoreReady -> if (webFilteringEnabled) "Web, app & time rules on" else "App & time rules on"
                            else -> "Finish setup above"
                        }
                        val statusColor = if (isCheckingIn || checkInStatus != null) {
                            SproutPrimary
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        }
                        Text(
                            text = statusSubtitle,
                            style = MaterialTheme.typography.bodySmall,
                            color = statusColor,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }

                    Spacer(modifier = Modifier.width(8.dp))

                    FilledTonalButton(
                        onClick = { showCheckInDialog = true },
                        enabled = !isCheckingIn,
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.filledTonalButtonColors(
                            containerColor = SproutPrimaryContainer,
                            contentColor = SproutOnPrimaryContainer
                        ),
                        contentPadding = PaddingValues(horizontal = 11.dp, vertical = 5.dp),
                        modifier = Modifier.height(32.dp)
                    ) {
                        Icon(
                            painter = painterResource(R.drawable.ic_map_pin),
                            contentDescription = null,
                            modifier = Modifier.size(14.dp)
                        )
                        Spacer(modifier = Modifier.width(5.dp))
                        Text(
                            text = if (isCheckingIn) "Sending…" else "Check in",
                            style = MaterialTheme.typography.labelMedium
                        )
                    }
                }
            }

            if (showCheckInDialog) {
                FamilyCheckInDialog(
                    isCheckingIn = isCheckingIn,
                    onDismiss = { showCheckInDialog = false },
                    onSend = { note ->
                        showCheckInDialog = false
                        onSendCheckIn(note)
                    }
                )
            }

            if (allowTimeRequests) {
                var showTimeRequestDialog by rememberSaveable { mutableStateOf(false) }
                SproutSectionCard(
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
                    modifier = Modifier.padding(bottom = 12.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Need more time?",
                                style = MaterialTheme.typography.titleSmall,
                                color = MaterialTheme.colorScheme.onSurface
                            )
                            Text(
                                text = timeRequestStatus ?: "Ask a parent for extra minutes today",
                                style = MaterialTheme.typography.bodySmall,
                                color = if (timeRequestStatus != null) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            if (timeRequestStatus != null) {
                                TextButton(
                                    onClick = onCheckTimeRequestStatus,
                                    enabled = !isRequestingTime,
                                    contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                                    modifier = Modifier.height(32.dp)
                                ) {
                                    Text("Check", style = MaterialTheme.typography.labelMedium)
                                }
                            }
                            FilledTonalButton(
                                onClick = { showTimeRequestDialog = true },
                                enabled = !isRequestingTime,
                                shape = RoundedCornerShape(10.dp),
                                colors = ButtonDefaults.filledTonalButtonColors(
                                    containerColor = SproutPrimaryContainer,
                                    contentColor = SproutOnPrimaryContainer
                                ),
                                contentPadding = PaddingValues(horizontal = 11.dp, vertical = 5.dp),
                                modifier = Modifier.height(32.dp)
                            ) {
                                Text(
                                    text = if (isRequestingTime) "Sending…" else "Ask",
                                    style = MaterialTheme.typography.labelMedium
                                )
                            }
                        }
                    }
                }
                if (showTimeRequestDialog) {
                    RequestMoreTimeDialog(
                        isSubmitting = isRequestingTime,
                        limitedAppTargets = limitedAppTargets,
                        onDismiss = { showTimeRequestDialog = false },
                        onSend = { mins, reqScope, reqTarget, reason ->
                            showTimeRequestDialog = false
                            onRequestMoreTime(mins, reqScope, reqTarget, reason)
                        }
                    )
                }
            }

            // Screen Time section header + segmented toggle
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 10.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "Screen Time",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = SproutSurfaceSubtle,
                    border = BorderStroke(1.dp, SproutBorder)
                ) {
                    Row(modifier = Modifier.padding(3.dp)) {
                        RangeSegmentPill(
                            label = "Today",
                            selected = rangeDays == 1,
                            onClick = { onRangeSelected(1) }
                        )
                        RangeSegmentPill(
                            label = "7d",
                            selected = rangeDays == 7,
                            onClick = { onRangeSelected(7) }
                        )
                        RangeSegmentPill(
                            label = "14d",
                            selected = rangeDays == 14,
                            onClick = { onRangeSelected(14) }
                        )
                        RangeSegmentPill(
                            label = "30d",
                            selected = rangeDays == 30,
                            onClick = { onRangeSelected(30) }
                        )
                    }
                }
            }

            val totalSeconds = todayUsage.sumOf { it.totalSeconds }

            // Summary metric cards
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                SproutSectionCard(
                    modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(16.dp)
                ) {
                    Text(
                        text = "Total screen time",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = if (hasUsagePerm) formatUsageDuration(totalSeconds) else "—",
                        style = MaterialTheme.typography.headlineMedium,
                        color = SproutPrimary
                    )
                }

                SproutSectionCard(
                    modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(16.dp)
                ) {
                    Text(
                        text = "Apps used",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Text(
                        text = if (hasUsagePerm) todayUsage.size.toString() else "—",
                        style = MaterialTheme.typography.headlineMedium,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                }
            }

            // Category Donut Chart card
            if (hasUsagePerm && todayUsage.isNotEmpty() && totalSeconds > 0) {
                val categoryTotals = todayUsage
                    .groupBy { it.category }
                    .map { (cat, list) -> cat to list.sumOf { it.totalSeconds } }
                    .sortedByDescending { it.second }

                SproutSectionCard(
                    modifier = Modifier.padding(bottom = 12.dp),
                    contentPadding = PaddingValues(16.dp)
                ) {
                    Text(
                        text = "Time by category",
                        style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.padding(bottom = 12.dp)
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Canvas(
                            modifier = Modifier
                                .size(112.dp)
                                .padding(6.dp)
                        ) {
                            var startAngle = -90f
                            val strokeWidth = 20.dp.toPx()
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
                            verticalArrangement = Arrangement.spacedBy(7.dp)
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

            // Daily usage card
            if (hasUsagePerm && dailyUsage.isNotEmpty()) {
                DailyUsageCard(
                    dailyUsage = dailyUsage,
                    modifier = Modifier.padding(bottom = 12.dp)
                )
            }

            // Top Apps card
            SproutSectionCard(
                modifier = Modifier.padding(bottom = if (blockedSites.isNotEmpty()) 12.dp else 16.dp),
                contentPadding = PaddingValues(16.dp)
            ) {
                Text(
                    text = "Top apps",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.padding(bottom = 12.dp)
                )

                if (!hasUsagePerm) {
                    Text(
                        text = "Usage access is not enabled yet. Open Parent Settings to grant permission.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    OutlinedButton(
                        onClick = onOpenParentSettings,
                        shape = RoundedCornerShape(10.dp),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
                        modifier = Modifier.height(36.dp)
                    ) {
                        Text("Open Parent Settings", style = MaterialTheme.typography.labelMedium)
                    }
                } else if (todayUsage.isEmpty()) {
                    Text(
                        text = if (rangeDays == 1) {
                            "No screen time recorded yet today."
                        } else {
                            "No screen time recorded in the last $rangeDays days."
                        },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                } else {
                    val maxSeconds = todayUsage.first().totalSeconds.coerceAtLeast(1)
                    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        todayUsage.forEach { item ->
                            val catColor = categoryColor(item.category)
                            Column(modifier = Modifier.fillMaxWidth()) {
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
                                                .clip(RoundedCornerShape(6.dp))
                                                .background(SproutSurfaceSubtle)
                                                .padding(horizontal = 6.dp, vertical = 2.dp)
                                        )
                                    }
                                    Text(
                                        text = formatUsageDuration(item.totalSeconds),
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = FontWeight.Medium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.padding(start = 8.dp)
                                    )
                                }
                                Spacer(modifier = Modifier.height(5.dp))
                                LinearProgressIndicator(
                                    progress = { (item.totalSeconds.toFloat() / maxSeconds.toFloat()).coerceIn(0.04f, 1f) },
                                    color = catColor,
                                    trackColor = SproutSurfaceSubtle,
                                    drawStopIndicator = {},
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(6.dp)
                                        .clip(CircleShape)
                                )
                            }
                        }
                    }
                }
            }

            if (blockedSites.isNotEmpty()) {
                BlockedSitesCard(
                    blockedSites = blockedSites,
                    onClear = onClearBlockedSites,
                    modifier = Modifier.padding(bottom = 16.dp)
                )
            }

            // Quiet Footer
            Text(
                text = "SproutShield v${BuildConfig.VERSION_NAME}" +
                    (lastRefreshedAt?.let { " · Updated $it" } ?: ""),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(vertical = 8.dp)
            )
        }
    }
}

@Composable
private fun RangeSegmentPill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit
) {
    Surface(
        shape = RoundedCornerShape(9.dp),
        color = if (selected) SproutSurface else Color.Transparent,
        shadowElevation = if (selected) 1.dp else 0.dp,
        modifier = Modifier
            .clip(RoundedCornerShape(9.dp))
            .clickable(onClick = onClick)
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
            color = if (selected) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
        )
    }
}

@Composable
private fun BlockedSitesCard(
    blockedSites: List<BlockedSiteEntry>,
    onClear: () -> Unit,
    modifier: Modifier = Modifier
) {
    var expanded by rememberSaveable { mutableStateOf(false) }
    var nowMs by remember { mutableStateOf(System.currentTimeMillis()) }

    LaunchedEffect(blockedSites) {
        nowMs = System.currentTimeMillis()
        while (blockedSites.isNotEmpty()) {
            delay(30_000L)
            nowMs = System.currentTimeMillis()
        }
    }

    val visibleEntries = if (expanded || blockedSites.size <= 5) {
        blockedSites
    } else {
        blockedSites.take(5)
    }

    SproutSectionCard(
        modifier = modifier,
        contentPadding = PaddingValues(vertical = 14.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Blocked sites",
                    style = MaterialTheme.typography.titleMedium
                )
                Text(
                    text = "Recent blocks in the last 24 hours",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            TextButton(
                onClick = onClear,
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
            ) {
                Text("Clear", style = MaterialTheme.typography.labelMedium)
            }
        }

        Spacer(modifier = Modifier.height(6.dp))

        visibleEntries.forEachIndexed { index, entry ->
            if (index > 0) {
                SproutRowDivider()
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                SproutIconBadge(
                    iconRes = R.drawable.ic_globe,
                    contentDescription = null,
                    tone = StatusTone.Warning,
                    size = 36.dp,
                    iconSize = 18.dp
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = entry.displayDomain,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Text(
                        text = "${BlockedSiteTracker.formatReasonLabel(entry.reason)} · ${formatRelativeTime(entry.lastBlockedAtMs, nowMs)}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                Spacer(modifier = Modifier.width(8.dp))
                SproutStatusPill(
                    text = if (entry.hitCount > 1) "${entry.hitCount}×" else "Blocked",
                    tone = StatusTone.Warning
                )
            }
        }

        if (blockedSites.size > 5) {
            TextButton(
                onClick = { expanded = !expanded },
                modifier = Modifier
                    .align(Alignment.CenterHorizontally)
                    .padding(top = 4.dp)
            ) {
                Text(
                    text = if (expanded) "Show fewer" else "Show all (${blockedSites.size})",
                    style = MaterialTheme.typography.labelMedium
                )
            }
        }
    }
}

private fun formatRelativeTime(timestampMs: Long, nowMs: Long): String {
    val diffMs = (nowMs - timestampMs).coerceAtLeast(0L)
    if (diffMs < 60_000L) return "Just now"
    val mins = diffMs / 60_000L
    if (mins < 60L) return "${mins}m ago"
    val hours = mins / 60L
    return "${hours}h ago"
}

@Composable
private fun FamilyCheckInDialog(
    isCheckingIn: Boolean,
    onDismiss: () -> Unit,
    onSend: (String) -> Unit
) {
    var selectedPreset by rememberSaveable { mutableStateOf("I'm safe") }
    var customNote by rememberSaveable { mutableStateOf("") }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SproutSurface,
        shape = RoundedCornerShape(18.dp),
        title = {
            Text(
                text = "Family Check-In",
                style = MaterialTheme.typography.titleMedium
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "Let your family know where you are with one tap.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(
                        listOf("I'm safe", "Home"),
                        listOf("At school", "On my way")
                    ).forEach { rowPresets ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            rowPresets.forEach { preset ->
                                val active = customNote.isBlank() && selectedPreset == preset
                                OutlinedButton(
                                    onClick = {
                                        selectedPreset = preset
                                        customNote = ""
                                    },
                                    shape = RoundedCornerShape(10.dp),
                                    border = BorderStroke(1.dp, if (active) SproutPrimary else SproutBorder),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(36.dp)
                                ) {
                                    Text(
                                        text = preset,
                                        style = MaterialTheme.typography.labelMedium,
                                        color = if (active) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                        }
                    }
                }

                OutlinedTextField(
                    value = customNote,
                    onValueChange = { if (it.length <= 60) customNote = it },
                    singleLine = true,
                    placeholder = { Text("Or type a short note (optional)") },
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth()
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val finalNote = customNote.trim().ifEmpty { selectedPreset }
                    onSend(finalNote)
                },
                enabled = !isCheckingIn,
                shape = RoundedCornerShape(10.dp)
            ) {
                Text("Check In")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

@Composable
private fun RequestMoreTimeDialog(
    isSubmitting: Boolean,
    limitedAppTargets: List<String> = emptyList(),
    onDismiss: () -> Unit,
    onSend: (Int, String, String?, String?) -> Unit
) {
    val context = LocalContext.current
    var selectedMinutes by rememberSaveable { mutableIntStateOf(15) }
    var selectedTarget by rememberSaveable { mutableStateOf("__device__") }
    var reason by rememberSaveable { mutableStateOf("") }

    fun friendlyTargetLabel(raw: String): String {
        if (raw == "__device__") return "All screen time"
        return runCatching {
            val info = context.packageManager.getApplicationInfo(raw, 0)
            context.packageManager.getApplicationLabel(info).toString().takeIf { it.isNotBlank() }
        }.getOrNull() ?: raw.substringAfterLast('.').replaceFirstChar { it.uppercase() }
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SproutSurface,
        shape = RoundedCornerShape(18.dp),
        title = {
            Text(
                text = "Request More Time",
                style = MaterialTheme.typography.titleMedium
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (limitedAppTargets.isNotEmpty()) {
                    Text(
                        text = "What do you need more time for?",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        (listOf("__device__") + limitedAppTargets).forEach { target ->
                            val selected = selectedTarget == target
                            OutlinedButton(
                                onClick = { selectedTarget = target },
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, if (selected) SproutPrimary else SproutBorder),
                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(36.dp)
                            ) {
                                Text(
                                    text = friendlyTargetLabel(target),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (selected) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                }
                Text(
                    text = "How much extra time do you need?",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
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
                                color = if (selected) SproutPrimary else MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                }
                OutlinedTextField(
                    value = reason,
                    onValueChange = { if (it.length <= 120) reason = it },
                    label = { Text("Reason (optional)") },
                    placeholder = { Text("e.g. Finishing homework") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val reqScope = if (selectedTarget == "__device__") "device" else "app"
                    val reqTarget = if (selectedTarget == "__device__") null else selectedTarget
                    onSend(selectedMinutes, reqScope, reqTarget, reason.trim().takeIf { it.isNotEmpty() })
                },
                enabled = !isSubmitting,
                shape = RoundedCornerShape(10.dp)
            ) {
                Text("Send Request")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

private fun formatUsageDuration(totalSeconds: Int): String {
    if (totalSeconds < 60) return "${totalSeconds}s"
    val mins = totalSeconds / 60
    val hours = mins / 60
    val remMins = mins % 60
    return if (hours > 0) "${hours}h ${remMins}m" else "${mins}m"
}

@Composable
private fun DailyUsageCard(
    dailyUsage: List<ScreenTimeTracker.DailyUsageSummary>,
    modifier: Modifier = Modifier
) {
    if (dailyUsage.isEmpty() || dailyUsage.all { it.totalSeconds == 0 }) return

    val topApps = remember(dailyUsage) {
        val totals = mutableMapOf<String, Pair<String, Int>>()
        for (day in dailyUsage) {
            for (app in day.apps) {
                val current = totals[app.packageName]
                totals[app.packageName] = (current?.first ?: app.displayName) to
                    ((current?.second ?: 0) + app.totalSeconds)
            }
        }
        totals.entries
            .sortedByDescending { it.value.second }
            .take(6)
            .map { it.key to it.value.first }
    }

    val appColors = remember(topApps) {
        val palette = listOf(
            Color(0xFF6366F1), Color(0xFFEC4899), Color(0xFFF59E0B),
            Color(0xFF10B981), Color(0xFF0EA5E9), Color(0xFF8B5CF6),
            Color(0xFFEF4444), Color(0xFF14B8A6)
        )
        topApps.mapIndexed { index, (pkg, _) ->
            pkg to palette[index % palette.size]
        }.toMap()
    }

    val otherColor = Color(0xFF94A3B8)
    val todayStart = remember { startOfTodayMs() }
    val labelFormatter = remember { SimpleDateFormat("EEE", Locale.getDefault()) }

    SproutSectionCard(
        modifier = modifier,
        contentPadding = PaddingValues(16.dp)
    ) {
        Text(
            text = "Daily usage",
            style = MaterialTheme.typography.titleMedium,
            modifier = Modifier.padding(bottom = 12.dp)
        )

        val maxDaySeconds = dailyUsage.maxOfOrNull { it.totalSeconds }?.coerceAtLeast(1) ?: 1
        val barCount = dailyUsage.size
        val chartHeight = 160.dp

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(chartHeight)
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val canvasWidth = size.width
                val canvasHeight = size.height
                val gap = 4.dp.toPx()
                val barWidth = (canvasWidth - gap * (barCount - 1)) / barCount

                dailyUsage.forEachIndexed { index, day ->
                    val barLeft = index * (barWidth + gap)
                    var currentTop = canvasHeight

                    for (app in day.apps.filter { it.packageName in appColors }) {
                        val segmentHeight = (app.totalSeconds.toFloat() / maxDaySeconds) * canvasHeight
                        val top = currentTop - segmentHeight
                        drawRect(
                            color = appColors[app.packageName] ?: otherColor,
                            topLeft = Offset(barLeft, top),
                            size = Size(barWidth, segmentHeight)
                        )
                        currentTop = top
                    }

                    val trackedSeconds = day.apps
                        .filter { it.packageName in appColors }
                        .sumOf { it.totalSeconds }
                    val otherSeconds = day.totalSeconds - trackedSeconds
                    if (otherSeconds > 0) {
                        val segmentHeight = (otherSeconds.toFloat() / maxDaySeconds) * canvasHeight
                        val top = currentTop - segmentHeight
                        drawRect(
                            color = otherColor,
                            topLeft = Offset(barLeft, top),
                            size = Size(barWidth, segmentHeight)
                        )
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            dailyUsage.forEach { day ->
                val label = if (day.dayStartMs == todayStart) {
                    "Today"
                } else {
                    labelFormatter.format(Date(day.dayStartMs))
                }
                Text(
                    text = label,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            topApps.chunked(3).forEach { row ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    row.forEach { (pkg, name) ->
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.weight(1f)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(10.dp)
                                    .clip(CircleShape)
                                    .background(appColors[pkg] ?: otherColor)
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = name,
                                style = MaterialTheme.typography.bodySmall,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f)
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun startOfTodayMs(): Long {
    val cal = Calendar.getInstance()
    cal.set(Calendar.HOUR_OF_DAY, 0)
    cal.set(Calendar.MINUTE, 0)
    cal.set(Calendar.SECOND, 0)
    cal.set(Calendar.MILLISECOND, 0)
    return cal.timeInMillis
}

private fun categoryColor(category: String): Color = when (category) {
    "Social & Chat" -> Color(0xFF6366F1)
    "Games" -> Color(0xFFF59E0B)
    "Video & Music" -> Color(0xFFEC4899)
    "Browsing" -> Color(0xFF0EA5E9)
    "Productivity" -> Color(0xFF10B981)
    else -> Color(0xFF94A3B8)
}
