package com.sproutshield.child.ui.pairing

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.TextButton
import androidx.compose.ui.text.font.FontWeight
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import com.sproutshield.child.R

/**
 * Pairing screen where the child or parent enters the 6-character pairing code.
 *
 * Also exposes debug controls for switching to the mock backend and overriding
 * the base URL, so developers can test without a real server.
 */
@Composable
fun PairingScreen(
    viewModel: PairingViewModel,
    onPaired: () -> Unit,
    pendingPairUri: String? = null,
    onPairingUriConsumed: () -> Unit = {},
    modifier: Modifier = Modifier
) {
    val uiState by viewModel.uiState.collectAsState()
    val context = LocalContext.current

    var pairingCode by remember { mutableStateOf("") }
    var deviceName by remember { mutableStateOf(android.os.Build.MODEL ?: "Child device") }
    var useMock by remember { mutableStateOf(false) }
    var customBaseUrl by remember { mutableStateOf("") }
    var showAdvanced by remember { mutableStateOf(false) }
    var scanStatus by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(pendingPairUri) {
        val parsed = PairingUriParser.parse(pendingPairUri) ?: return@LaunchedEffect
        pairingCode = parsed.code
        customBaseUrl = parsed.serverUrl ?: ""
        useMock = false
        scanStatus = null
        onPairingUriConsumed()
        viewModel.pair(
            code = parsed.code,
            deviceName = deviceName,
            useMockBackend = false,
            baseUrl = parsed.serverUrl
        )
    }

    LaunchedEffect(uiState) {
        if (uiState is PairingUiState.Success) {
            onPaired()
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
            text = stringResource(R.string.app_name),
            style = MaterialTheme.typography.headlineLarge
        )

        Text(
            text = "Scan the QR code in your parent dashboard, or enter the pairing code below.",
            style = MaterialTheme.typography.bodyLarge,
            textAlign = TextAlign.Center,
            modifier = Modifier.padding(top = 16.dp, bottom = 24.dp)
        )

        Button(
            onClick = {
                scanStatus = null
                try {
                    GmsBarcodeScanning.getClient(context).startScan()
                        .addOnSuccessListener { barcode ->
                            val raw = barcode.rawValue?.trim().orEmpty()
                            val parsed = PairingUriParser.parse(raw)
                            if (parsed != null) {
                                pairingCode = parsed.code
                                customBaseUrl = parsed.serverUrl ?: ""
                                useMock = false
                                viewModel.pair(
                                    code = parsed.code,
                                    deviceName = deviceName,
                                    useMockBackend = false,
                                    baseUrl = parsed.serverUrl
                                )
                            } else {
                                val cleaned = raw.filter { ch -> ch.isLetterOrDigit() }.uppercase()
                                if (cleaned.length >= 6) {
                                    pairingCode = cleaned.take(16)
                                    viewModel.pair(
                                        code = pairingCode,
                                        deviceName = deviceName,
                                        useMockBackend = useMock,
                                        baseUrl = customBaseUrl.takeIf { it.isNotBlank() }
                                    )
                                } else {
                                    scanStatus = "Unrecognized QR code. Try entering the 6-character code below."
                                }
                            }
                        }
                        .addOnFailureListener {
                            scanStatus = "QR scanner unavailable here. Enter the code manually or open the dashboard setup link on this phone."
                        }
                } catch (_: Exception) {
                    scanStatus = "QR scanner unavailable here. Enter the code manually."
                }
            },
            enabled = uiState != PairingUiState.Loading,
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Scan parent QR code", fontWeight = FontWeight.SemiBold)
        }

        scanStatus?.let {
            Text(
                text = it,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = 8.dp)
            )
        }

        Spacer(modifier = Modifier.height(20.dp))

        OutlinedTextField(
            value = deviceName,
            onValueChange = { deviceName = it },
            label = { Text("Device name") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(16.dp))

        OutlinedTextField(
            value = pairingCode,
            onValueChange = { pairingCode = it.filter { ch -> ch.isLetterOrDigit() }.take(16) },
            label = { Text("Pairing code") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(
                capitalization = KeyboardCapitalization.Characters,
                imeAction = ImeAction.Done
            ),
            modifier = Modifier.fillMaxWidth()
        )

        if (uiState is PairingUiState.Error) {
            Text(
                text = (uiState as PairingUiState.Error).message,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(top = 8.dp)
            )
        }

        Spacer(modifier = Modifier.height(24.dp))

        Button(
            onClick = {
                viewModel.pair(
                    code = pairingCode,
                    deviceName = deviceName,
                    useMockBackend = useMock,
                    baseUrl = customBaseUrl.takeIf { it.isNotBlank() }
                )
            },
            enabled = pairingCode.length >= 6 && uiState != PairingUiState.Loading,
            modifier = Modifier.fillMaxWidth()
        ) {
            if (uiState is PairingUiState.Loading) {
                CircularProgressIndicator(modifier = Modifier.padding(end = 8.dp))
            }
            Text("Pair device")
        }

        Spacer(modifier = Modifier.height(20.dp))

        TextButton(onClick = { showAdvanced = !showAdvanced }) {
            Text(if (showAdvanced) "Hide advanced server options" else "Advanced server options")
        }

        if (showAdvanced) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Use mock backend", modifier = Modifier.weight(1f))
                Switch(checked = useMock, onCheckedChange = { useMock = it })
            }

            if (useMock) {
                Text(
                    text = "The mock backend simulates pairing and returns a sample blocking policy without a real server.",
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(top = 8.dp)
                )
            } else {
                OutlinedTextField(
                    value = customBaseUrl,
                    onValueChange = { customBaseUrl = it },
                    label = { Text("Custom base URL (optional)") },
                    placeholder = { Text("http://10.0.2.2:8000") },
                    singleLine = true,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 8.dp)
                )
            }
        }
    }
}
