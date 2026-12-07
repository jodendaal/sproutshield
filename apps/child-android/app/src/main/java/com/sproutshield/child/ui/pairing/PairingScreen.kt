package com.sproutshield.child.ui.pairing

import android.os.Build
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
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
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
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import com.sproutshield.child.R
import com.sproutshield.child.ui.components.SproutIconBadge
import com.sproutshield.child.ui.components.SproutSectionCard
import com.sproutshield.child.ui.components.SproutStatusPill
import com.sproutshield.child.ui.components.StatusTone
import com.sproutshield.child.ui.theme.SproutBackground
import com.sproutshield.child.ui.theme.SproutBorder
import com.sproutshield.child.ui.theme.SproutErrorBg
import com.sproutshield.child.ui.theme.SproutErrorFg
import com.sproutshield.child.ui.theme.SproutPrimary
import com.sproutshield.child.ui.theme.SproutPrimaryContainer

/**
 * Pairing screen where a parent connects this Android device via QR scan or 6-character code.
 *
 * Also exposes collapsible connection options for custom server URLs and the local mock backend.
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
    var deviceName by remember { mutableStateOf(Build.MODEL ?: "Child device") }
    var useMock by remember { mutableStateOf(false) }
    var customBaseUrl by remember { mutableStateOf("") }
    var showAdvanced by remember { mutableStateOf(false) }
    var scanStatus by remember { mutableStateOf<String?>(null) }

    val isLoading = uiState is PairingUiState.Loading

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

    fun submitManualPair() {
        if (pairingCode.length >= 6 && !isLoading) {
            viewModel.pair(
                code = pairingCode,
                deviceName = deviceName,
                useMockBackend = useMock,
                baseUrl = customBaseUrl.takeIf { it.isNotBlank() }
            )
        }
    }

    Scaffold(
        modifier = modifier.fillMaxSize(),
        containerColor = SproutBackground
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Spacer(modifier = Modifier.height(12.dp))

            // Brand header
            SproutIconBadge(
                iconRes = R.drawable.ic_shield_check,
                contentDescription = stringResource(R.string.app_name),
                tone = StatusTone.Primary,
                size = 64.dp,
                iconSize = 34.dp
            )

            Spacer(modifier = Modifier.height(14.dp))

            Text(
                text = stringResource(R.string.app_name),
                style = MaterialTheme.typography.headlineLarge,
                color = MaterialTheme.colorScheme.onBackground
            )

            Text(
                text = "Set up this device to protect browsing, screen time, and app safety.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = 6.dp, bottom = 22.dp, start = 12.dp, end = 12.dp)
            )

            // Option 1: QR quick setup card
            SproutSectionCard(
                containerColor = Color(0xFFF3FBF6),
                borderColor = SproutPrimaryContainer,
                contentPadding = PaddingValues(18.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    SproutStatusPill(
                        text = "Quick setup",
                        tone = StatusTone.Primary,
                        iconRes = R.drawable.ic_qr_code
                    )
                }

                Spacer(modifier = Modifier.height(10.dp))

                Text(
                    text = "Scan QR code from Parent Portal",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface
                )

                Text(
                    text = "Open Devices → Pair device in your Parent Portal, then scan the QR code shown.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 4.dp, bottom = 14.dp)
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
                                            scanStatus = "Unrecognized QR code. Enter the 6-character pairing code below instead."
                                        }
                                    }
                                }
                                .addOnFailureListener {
                                    scanStatus = "QR scanner unavailable on this device. Enter the code manually below."
                                }
                        } catch (_: Exception) {
                            scanStatus = "QR scanner unavailable on this device. Enter the code manually below."
                        }
                    },
                    enabled = !isLoading,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(48.dp)
                ) {
                    Icon(
                        painter = painterResource(R.drawable.ic_qr_code),
                        contentDescription = null,
                        modifier = Modifier.size(18.dp)
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text("Scan parent QR code", fontWeight = FontWeight.SemiBold)
                }

                scanStatus?.let { statusMsg ->
                    Text(
                        text = statusMsg,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(top = 10.dp)
                    )
                }
            }

            // Divider label
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 18.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                HorizontalDivider(modifier = Modifier.weight(1f), color = SproutBorder)
                Text(
                    text = "OR ENTER CODE MANUALLY",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = 12.dp)
                )
                HorizontalDivider(modifier = Modifier.weight(1f), color = SproutBorder)
            }

            // Option 2: Manual code card
            SproutSectionCard(contentPadding = PaddingValues(18.dp)) {
                Text(
                    text = "Pair with code",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface
                )

                Text(
                    text = "Choose a device name and enter the pairing code.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 2.dp, bottom = 14.dp)
                )

                OutlinedTextField(
                    value = deviceName,
                    onValueChange = { deviceName = it },
                    label = { Text("Device name") },
                    leadingIcon = {
                        Icon(
                            painter = painterResource(R.drawable.ic_smartphone),
                            contentDescription = null,
                            modifier = Modifier.size(18.dp)
                        )
                    },
                    singleLine = true,
                    shape = RoundedCornerShape(12.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = SproutPrimary,
                        unfocusedBorderColor = SproutBorder
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                Spacer(modifier = Modifier.height(12.dp))

                OutlinedTextField(
                    value = pairingCode,
                    onValueChange = {
                        pairingCode = it.filter { ch -> ch.isLetterOrDigit() }.uppercase().take(16)
                        viewModel.resetError()
                    },
                    label = { Text("Pairing code") },
                    placeholder = { Text("e.g. A7K9P2") },
                    leadingIcon = {
                        Icon(
                            painter = painterResource(R.drawable.ic_key),
                            contentDescription = null,
                            modifier = Modifier.size(18.dp)
                        )
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(
                        capitalization = KeyboardCapitalization.Characters,
                        imeAction = ImeAction.Done
                    ),
                    keyboardActions = KeyboardActions(onDone = { submitManualPair() }),
                    shape = RoundedCornerShape(12.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = SproutPrimary,
                        unfocusedBorderColor = SproutBorder
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                if (uiState is PairingUiState.Error) {
                    Surface(
                        color = SproutErrorBg,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 12.dp)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(
                                painter = painterResource(R.drawable.ic_alert_triangle),
                                contentDescription = null,
                                tint = SproutErrorFg,
                                modifier = Modifier.size(16.dp)
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                            Text(
                                text = (uiState as PairingUiState.Error).message,
                                style = MaterialTheme.typography.bodySmall,
                                color = SproutErrorFg
                            )
                        }
                    }
                }

                Spacer(modifier = Modifier.height(16.dp))

                FilledTonalButton(
                    onClick = ::submitManualPair,
                    enabled = pairingCode.length >= 6 && !isLoading,
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.filledTonalButtonColors(
                        containerColor = SproutPrimary,
                        contentColor = Color.White,
                        disabledContainerColor = SproutBorder,
                        disabledContentColor = MaterialTheme.colorScheme.onSurfaceVariant
                    ),
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(48.dp)
                ) {
                    if (isLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = Color.White
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                    }
                    Text(
                        text = if (isLoading) "Connecting…" else "Pair device",
                        fontWeight = FontWeight.SemiBold
                    )
                }
            }

            Spacer(modifier = Modifier.height(14.dp))

            // Collapsible connection options
            SproutSectionCard {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { showAdvanced = !showAdvanced }
                        .padding(horizontal = 16.dp, vertical = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            painter = painterResource(R.drawable.ic_sliders),
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(10.dp))
                        Text(
                            text = "Connection options",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Icon(
                        painter = painterResource(R.drawable.ic_chevron_down),
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier
                            .size(18.dp)
                            .rotate(if (showAdvanced) 180f else 0f)
                    )
                }

                AnimatedVisibility(visible = showAdvanced) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 16.dp, end = 16.dp, bottom = 16.dp)
                    ) {
                        HorizontalDivider(
                            color = SproutBorder,
                            thickness = 0.8.dp,
                            modifier = Modifier.padding(bottom = 12.dp)
                        )

                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { useMock = !useMock }
                                .padding(vertical = 4.dp)
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = "Use mock backend",
                                    style = MaterialTheme.typography.bodyMedium,
                                    fontWeight = FontWeight.Medium
                                )
                                Text(
                                    text = "Test locally with a simulated family policy",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                            Spacer(modifier = Modifier.width(12.dp))
                            Switch(
                                checked = useMock,
                                onCheckedChange = { useMock = it },
                                colors = SwitchDefaults.colors(
                                    checkedThumbColor = Color.White,
                                    checkedTrackColor = SproutPrimary,
                                    uncheckedThumbColor = Color.White,
                                    uncheckedTrackColor = Color(0xFFCBD5E1),
                                    uncheckedBorderColor = Color.Transparent
                                )
                            )
                        }

                        if (!useMock) {
                            OutlinedTextField(
                                value = customBaseUrl,
                                onValueChange = { customBaseUrl = it },
                                label = { Text("Custom server URL (optional)") },
                                placeholder = { Text("http://10.0.2.2:8000") },
                                singleLine = true,
                                shape = RoundedCornerShape(12.dp),
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = SproutPrimary,
                                    unfocusedBorderColor = SproutBorder
                                ),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(top = 12.dp)
                            )
                        }
                    }
                }
            }

            Spacer(modifier = Modifier.height(16.dp))
        }
    }
}
