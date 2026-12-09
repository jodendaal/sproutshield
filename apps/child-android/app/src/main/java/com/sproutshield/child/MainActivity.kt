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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.content.ContextCompat
import com.sproutshield.child.data.local.SecureStorage
import com.sproutshield.child.service.InteractiveFeedback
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
    private var blockedIsWeb by mutableStateOf(false)

    private fun readBlockedExtras(sourceIntent: Intent?) {
        val pkg = sourceIntent?.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_PACKAGE)
        if (!pkg.isNullOrBlank()) {
            blockedPackage = pkg
            blockedAppLabel = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_APP_LABEL) ?: pkg
            blockedReason = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON)
            blockedReasonCode = sourceIntent.getStringExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON_CODE)
            blockedIsWeb = sourceIntent.getBooleanExtra(SproutAccessibilityService.EXTRA_BLOCKED_IS_WEB, false)
        }
    }

    private fun clearBlockedNotice() {
        blockedPackage = null
        blockedAppLabel = null
        blockedReason = null
        blockedReasonCode = null
        blockedIsWeb = false
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_PACKAGE)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_APP_LABEL)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_REASON_CODE)
        intent?.removeExtra(SproutAccessibilityService.EXTRA_BLOCKED_IS_WEB)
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
                        blockedIsWeb = blockedIsWeb,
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
                            PolicyCache.reset()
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
    blockedIsWeb: Boolean,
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
            AppBlockedScreen(
                appName = blockedAppLabel ?: blockedPackage,
                reasonCode = blockedReasonCode,
                reasonMessage = blockedReason,
                isWeb = blockedIsWeb,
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
