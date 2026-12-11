package com.sproutshield.child

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.data.repository.ChildRepository
import kotlinx.coroutines.launch
import com.sproutshield.child.service.InteractiveFeedback
import com.sproutshield.child.service.PendingTimeRequestStore
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.SproutAccessibilityService
import com.sproutshield.child.service.SproutVpnService
import com.sproutshield.child.service.SproutWorker
import com.sproutshield.child.service.dns.BlockedSiteTracker
import com.sproutshield.child.ui.home.AppBlockedScreen
import com.sproutshield.child.ui.home.HomeScreen
import com.sproutshield.child.ui.pairing.PairingScreen
import com.sproutshield.child.ui.pairing.PairingViewModel
import com.sproutshield.child.ui.theme.SproutShieldTheme

class MainActivity : ComponentActivity() {

    private val secureStorage by lazy { SecureStorage.getInstance(this) }
    private val pairingViewModel: PairingViewModel by viewModels()
    private var feedbackId by mutableStateOf<String?>(null)
    private var pairingUri by mutableStateOf<String?>(null)
    private var blockedPackage by mutableStateOf<String?>(null)
    private var blockedAppLabel by mutableStateOf<String?>(null)
    private var blockedReason by mutableStateOf<String?>(null)
    private var blockedReasonCode by mutableStateOf<String?>(null)

    private fun readBlockedExtras(sourceIntent: Intent?) {
        val pkg = sourceIntent?.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_PACKAGE)
        if (!pkg.isNullOrBlank()) {
            blockedPackage = pkg
            blockedAppLabel = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_APP_LABEL) ?: pkg
            blockedReason = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON)
            blockedReasonCode = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON_CODE)
        }
    }

    private fun clearBlockedNotice() {
        blockedPackage = null
        blockedAppLabel = null
        blockedReason = null
        blockedReasonCode = null
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_PACKAGE)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_APP_LABEL)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON_CODE)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        readBlockedExtras(intent)
        if (intent.action == InteractiveFeedback.ACTION) {
            feedbackId = intent.data?.schemeSpecificPart
        } else if (intent.action == Intent.ACTION_VIEW && intent.data != null) {
            pairingUri = intent.dataString
        }
    }

    private val backgroundLocationLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            SproutWorker.schedule(this)
        }
    }

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        // Best-effort permission handling. If denied, location uploads are skipped
        // gracefully by the worker; the app still pairs and enforces app rules.
        val hasForegroundLocation = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.ACCESS_FINE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED ||
            ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.ACCESS_COARSE_LOCATION
            ) == PackageManager.PERMISSION_GRANTED

        if (hasForegroundLocation || results.entries.any { it.value }) {
            SproutWorker.schedule(this)
        }

        // Android 11+ (API 30+) silently auto-denies background location if requested
        // together with foreground location, so request it in a separate step.
        if (hasForegroundLocation &&
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.ACCESS_BACKGROUND_LOCATION
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            backgroundLocationLauncher.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        readBlockedExtras(intent)
        if (intent.action == InteractiveFeedback.ACTION) feedbackId = intent.data?.schemeSpecificPart
        if (intent.action == Intent.ACTION_VIEW && intent.data != null) pairingUri = intent.dataString
        if (secureStorage.isPaired) {
            PolicyCache.ensureLoaded(this)
            SproutWorker.enqueueVersionCheckInIfNeeded(this)
            SproutVpnService.startIfEnabledAndPrepared(this)
        }

        setContent {
            SproutShieldTheme {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    SproutShieldApp(
                        blockedPackage = blockedPackage,
                        blockedAppLabel = blockedAppLabel,
                        blockedReason = blockedReason,
                        blockedReasonCode = blockedReasonCode,
                        onGoHomeFromBlock = {
                            clearBlockedNotice()
                            val homeIntent = Intent(Intent.ACTION_MAIN).apply {
                                addCategory(Intent.CATEGORY_HOME)
                                flags = Intent.FLAG_ACTIVITY_NEW_TASK
                            }
                            runCatching { startActivity(homeIntent) }
                        },
                        onDismissBlock = { clearBlockedNotice() },
                        feedbackId = feedbackId,
                        pendingPairUri = pairingUri,
                        onPairingUriConsumed = { pairingUri = null },
                        onFeedbackOpened = {
                            feedbackId = null
                            intent.action = null
                        },
                        startPaired = secureStorage.isPaired,
                        onPaired = {
                            requestLocationPermission()
                            SproutWorker.schedule(this)
                        },
                        onSignOut = {
                            SproutVpnService.stop(this)
                            runCatching { com.sproutshield.child.service.GeofenceManager.clear(this) }
                            runCatching { com.sproutshield.child.service.BackgroundLocationManager.stop(this) }
                            PolicyCache.reset()
                            PendingTimeRequestStore.clearAll(this)
                            BlockedSiteTracker.getInstance(this).clear()
                            InteractiveFeedback.setEnabled(this, false)
                            com.sproutshield.child.data.local.AndroidKeyStoreDeviceSigner().deleteKey()
                            secureStorage.clear()
                            recreate()
                        },
                        pairingViewModel = pairingViewModel
                    )
                }
            }
        }
    }

    private fun requestLocationPermission() {
        val foregroundPermissions = mutableListOf(
            Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_FINE_LOCATION
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            foregroundPermissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }

        val toRequest = foregroundPermissions.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }

        if (toRequest.isNotEmpty()) {
            permissionLauncher.launch(toRequest.toTypedArray())
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.ACCESS_BACKGROUND_LOCATION
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            backgroundLocationLauncher.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        } else {
            SproutWorker.schedule(this)
        }
    }
}

@Composable
private fun SproutShieldApp(
    blockedPackage: String?,
    blockedAppLabel: String?,
    blockedReason: String?,
    blockedReasonCode: String?,
    onGoHomeFromBlock: () -> Unit,
    onDismissBlock: () -> Unit,
    feedbackId: String?,
    pendingPairUri: String?,
    onPairingUriConsumed: () -> Unit,
    onFeedbackOpened: () -> Unit,
    startPaired: Boolean,
    onPaired: () -> Unit,
    onSignOut: () -> Unit,
    pairingViewModel: PairingViewModel
) {
    var showHome by remember { mutableStateOf(startPaired) }
    var justPaired by remember { mutableStateOf(false) }

    if (showHome) {
        if (blockedPackage != null) {
            val context = LocalContext.current
            val coroutineScope = rememberCoroutineScope()
            val repository = remember(context) { ChildRepository.getInstance(context) }
            val allowTimeRequests = PolicyCache.current().screenTime.allowTimeRequests
            val requestScopeAndTarget: Pair<String, String?> = when {
                blockedReasonCode?.startsWith("daily_app_limit:", ignoreCase = true) == true -> {
                    val target = blockedReasonCode.removePrefix("daily_app_limit:").trim()
                        .ifEmpty { blockedPackage }
                    "app" to target
                }
                blockedReasonCode?.startsWith("schedule:", ignoreCase = true) == true -> {
                    val sched = blockedReasonCode.removePrefix("schedule:").trim().ifEmpty { null }
                    "schedule" to sched
                }
                else -> "device" to null
            }

            val (initScope, initTarget) = requestScopeAndTarget
            val existingPending = remember(blockedPackage, blockedReasonCode) {
                PendingTimeRequestStore.findPending(context, initScope, initTarget)
            }
            var hasPendingRequest by remember(blockedPackage, blockedReasonCode) {
                mutableStateOf(existingPending != null)
            }
            var isRequestingTime by remember(blockedPackage, blockedReasonCode) { mutableStateOf(false) }
            var timeRequestStatus by remember(blockedPackage, blockedReasonCode) {
                mutableStateOf(
                    existingPending?.let { pending ->
                        val subject = when (initScope) {
                            "app" -> "for ${blockedAppLabel ?: blockedPackage}"
                            "schedule" -> if (!initTarget.isNullOrBlank()) "for \"$initTarget\"" else "for this schedule"
                            else -> "of screen time"
                        }
                        "Waiting for parent approval (+${pending.requestedMinutes}m $subject)."
                    }
                )
            }

            AppBlockedScreen(
                appName = blockedAppLabel ?: blockedPackage,
                reasonCode = blockedReasonCode,
                reasonMessage = blockedReason,
                isWeb = false,
                allowTimeRequests = allowTimeRequests,
                hasPendingRequest = hasPendingRequest,
                isRequestingTime = isRequestingTime,
                timeRequestStatus = timeRequestStatus,
                onRequestMoreTime = { minutes, reason ->
                    isRequestingTime = true
                    timeRequestStatus = null
                    coroutineScope.launch {
                        val (reqScope, reqTarget) = requestScopeAndTarget
                        repository.requestMoreTime(
                            requestedMinutes = minutes,
                            scope = reqScope,
                            target = reqTarget,
                            reason = reason
                        ).onSuccess { req ->
                            PendingTimeRequestStore.savePending(context, reqScope, reqTarget, req.requestedMinutes)
                            hasPendingRequest = true
                            val subject = when (reqScope) {
                                "app" -> "for ${blockedAppLabel ?: blockedPackage}"
                                "schedule" -> if (!reqTarget.isNullOrBlank()) "for \"$reqTarget\"" else "for this schedule"
                                else -> "of screen time"
                            }
                            timeRequestStatus = "Asked parent for +${req.requestedMinutes}m $subject (pending)."
                        }.onFailure { err ->
                            timeRequestStatus = "Request failed: ${err.localizedMessage ?: "Try again"}"
                        }
                        isRequestingTime = false
                    }
                },
                onCheckApproval = {
                    isRequestingTime = true
                    coroutineScope.launch {
                        val (reqScope, reqTarget) = requestScopeAndTarget
                        repository.syncPolicy().onSuccess { resp ->
                            PolicyCache.persistAndUpdate(context, resp)
                            SproutVpnService.startIfEnabledAndPrepared(context)
                        }
                        repository.getRecentTimeRequests().onSuccess { list ->
                            val matching = list.firstOrNull {
                                it.scope.equals(reqScope, ignoreCase = true) &&
                                    (it.target?.trim()?.lowercase() ?: "") == (reqTarget?.trim()?.lowercase() ?: "")
                            } ?: list.firstOrNull()
                            when (matching?.status) {
                                "approved" -> {
                                    PendingTimeRequestStore.clearPending(context, reqScope, reqTarget)
                                    hasPendingRequest = false
                                    timeRequestStatus = "Approved! +${matching.grantedMinutes ?: matching.requestedMinutes}m added."
                                    onDismissBlock()
                                    val relaunch = context.packageManager.getLaunchIntentForPackage(blockedPackage)
                                    if (relaunch != null) {
                                        relaunch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                        runCatching { context.startActivity(relaunch) }
                                    }
                                }
                                "denied" -> {
                                    PendingTimeRequestStore.clearPending(context, reqScope, reqTarget)
                                    hasPendingRequest = false
                                    timeRequestStatus = matching.parentNote?.let { "Not this time: $it" }
                                        ?: "Parent declined this request."
                                }
                                "pending" -> {
                                    PendingTimeRequestStore.savePending(context, reqScope, reqTarget, matching.requestedMinutes)
                                    hasPendingRequest = true
                                    timeRequestStatus = "Still waiting for parent (+${matching.requestedMinutes}m)."
                                }
                                else -> {
                                    PendingTimeRequestStore.clearPending(context, reqScope, reqTarget)
                                    hasPendingRequest = false
                                    timeRequestStatus = "No pending request found — you can send a new one."
                                }
                            }
                        }.onFailure { err ->
                            timeRequestStatus = "Could not check status: ${err.localizedMessage ?: "Try again"}"
                        }
                        isRequestingTime = false
                    }
                },
                onGoHome = onGoHomeFromBlock,
                onOpenDashboard = onDismissBlock
            )
        } else {
            HomeScreen(
                blockedPackage = null,
                blockedReason = null,
                feedbackId = feedbackId,
                justPaired = justPaired,
                onSetupAcknowledge = { justPaired = false },
                onFeedbackOpened = onFeedbackOpened,
                onSignOut = {
                    justPaired = false
                    onSignOut()
                    showHome = false
                }
            )
        }
    } else {
        PairingScreen(
            viewModel = pairingViewModel,
            pendingPairUri = pendingPairUri,
            onPairingUriConsumed = onPairingUriConsumed,
            onPaired = {
                justPaired = true
                showHome = true
                onPaired()
            }
        )
    }
}
