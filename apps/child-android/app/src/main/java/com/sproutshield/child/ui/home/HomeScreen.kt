package com.sproutshield.child.ui.home

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.sproutshield.child.data.model.toPolicy
import com.sproutshield.child.data.remote.model.AlertRequest
import com.sproutshield.child.data.repository.ChildRepository
import com.sproutshield.child.ml.CompositeTextRiskAnalyzer
import com.sproutshield.child.ml.ITextRiskAnalyzer
import com.sproutshield.child.service.AlertReporter
import com.sproutshield.child.service.LocationTracker
import com.sproutshield.child.service.PolicyCache
import com.sproutshield.child.service.ScreenTimeTracker
import com.sproutshield.child.service.SproutWorker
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
    onSignOut: () -> Unit,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val repository = remember { ChildRepository.getInstance(context) }
    val alertReporter = remember { AlertReporter.getInstance(context) }
    val screenTimeTracker = remember { ScreenTimeTracker(context) }
    val locationTracker = remember { LocationTracker(context) }

    var analyzer by remember { mutableStateOf<ITextRiskAnalyzer?>(null) }
    var modelStatus by remember { mutableStateOf<String?>("Loading model...") }

    var syncStatus by remember { mutableStateOf<String?>(null) }
    var isSyncing by remember { mutableStateOf(false) }
    var testMessage by remember { mutableStateOf("") }
    var isAnalyzing by remember { mutableStateOf(false) }
    var riskStatus by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        analyzer = withContext(Dispatchers.IO) {
            CompositeTextRiskAnalyzer.create(context)
        }
        modelStatus = null
    }

    fun manualSync() {
        isSyncing = true
        syncStatus = null
        scope.launch {
            val results = mutableListOf<String>()
            repository.syncPolicy().onSuccess { response ->
                val policy = response.toPolicy()
                PolicyCache.update(policy)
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

            repository.checkIn().onSuccess {
                results.add("Checked in")
            }.onFailure {
                results.add("Check-in failed: ${it.localizedMessage}")
            }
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
                    summary = "Manual test alert from child device"
                )
            ).onSuccess {
                syncStatus = "Test alert sent"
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
        if (testMessage.isBlank()) {
            riskStatus = "Enter a message to analyse"
            return
        }
        isAnalyzing = true
        riskStatus = null
        scope.launch {
            val result = currentAnalyzer.analyze(testMessage)
            isAnalyzing = false
            riskStatus = if (result != null) {
                if (result.severity == "high" || result.severity == "review") {
                    alertReporter.report(
                        category = result.category,
                        severity = result.severity,
                        summary = "${result.category.replaceFirstChar { it.uppercase() }} detected via manual test",
                        details = "Confidence: ${"%.1f".format(result.confidence * 100)}%, inference: ${result.ms}ms",
                        confidence = result.confidence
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
            .padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Text(
            text = "SproutShield",
            style = MaterialTheme.typography.headlineLarge
        )

        Text(
            text = "This device is protected by SproutShield.",
            style = MaterialTheme.typography.bodyLarge,
            modifier = Modifier.padding(top = 16.dp, bottom = 32.dp)
        )

        blockedPackage?.let {
            Text(
                text = "\u26a0 $it is blocked by your parent.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(bottom = 16.dp)
            )
        }

        Button(
            onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
            modifier = Modifier.padding(bottom = 8.dp)
        ) {
            Text("Open accessibility settings")
        }

        Button(
            onClick = { context.startActivity(ScreenTimeTracker.usageAccessSettingsIntent()) },
            modifier = Modifier.padding(bottom = 8.dp)
        ) {
            Text("Grant usage access")
        }

        Button(
            onClick = ::manualSync,
            enabled = !isSyncing,
            modifier = Modifier.padding(bottom = 8.dp)
        ) {
            if (isSyncing) {
                CircularProgressIndicator(modifier = Modifier.padding(end = 8.dp))
            }
            Text("Sync now")
        }

        Button(
            onClick = ::sendTestAlert,
            modifier = Modifier.padding(bottom = 8.dp)
        ) {
            Text("Send test alert")
        }

        modelStatus?.let {
            Text(
                text = it,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(vertical = 8.dp)
            )
        }

        OutlinedTextField(
            value = testMessage,
            onValueChange = { testMessage = it },
            label = { Text("Test message") },
            modifier = Modifier.padding(vertical = 8.dp)
        )

        Button(
            onClick = ::analyzeTestMessage,
            enabled = !isAnalyzing,
            modifier = Modifier.padding(bottom = 8.dp)
        ) {
            if (isAnalyzing) {
                CircularProgressIndicator(modifier = Modifier.padding(end = 8.dp))
            }
            Text("Analyse message")
        }

        riskStatus?.let {
            Text(
                text = it,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(bottom = 12.dp)
            )
        }

        syncStatus?.let {
            Text(
                text = it,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(vertical = 12.dp)
            )
        }

        Button(onClick = onSignOut) {
            Text("Sign out / unpair")
        }
    }
}
