package com.sproutshield.child.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

private val LightColors = lightColorScheme(
    primary = SproutPrimary,
    onPrimary = Color.White,
    primaryContainer = SproutPrimaryContainer,
    onPrimaryContainer = SproutOnPrimaryContainer,
    secondary = SproutTeal,
    onSecondary = Color.White,
    secondaryContainer = SproutTealContainer,
    onSecondaryContainer = Color(0xFF115E59),
    tertiary = SproutPrimaryContainer,
    onTertiary = SproutOnPrimaryContainer,
    background = SproutBackground,
    onBackground = SproutTextPrimary,
    surface = SproutSurface,
    onSurface = SproutTextPrimary,
    surfaceVariant = SproutSurfaceSubtle,
    onSurfaceVariant = SproutTextSecondary,
    surfaceContainerLowest = SproutSurface,
    surfaceContainerLow = SproutSurface,
    surfaceContainer = SproutSurfaceSubtle,
    surfaceContainerHigh = SproutSurfaceHighest,
    surfaceContainerHighest = SproutSurfaceHighest,
    outline = Color(0xFFCBD5E1),
    outlineVariant = SproutBorder,
    error = SproutError,
    onError = Color.White,
    errorContainer = SproutErrorBg,
    onErrorContainer = SproutErrorFg
)

private val SproutShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(14.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(24.dp)
)

@Composable
fun SproutShieldTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = LightColors,
        typography = Typography,
        shapes = SproutShapes,
        content = content
    )
}
