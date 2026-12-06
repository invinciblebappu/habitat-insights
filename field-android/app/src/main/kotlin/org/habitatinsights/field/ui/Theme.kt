package org.habitatinsights.field.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val Colors = lightColorScheme(
    primary = Color(0xFF2F5D3A),
    onPrimary = Color.White,
    secondary = Color(0xFF7A6A3A),
    error = Color(0xFF9B1C1C),
    background = Color(0xFFFBFAF7),
    surface = Color(0xFFFBFAF7),
)

/** High-contrast light theme: readable in direct sunlight. */
@Composable
fun FieldTheme(content: @Composable () -> Unit) = MaterialTheme(colorScheme = Colors, content = content)
