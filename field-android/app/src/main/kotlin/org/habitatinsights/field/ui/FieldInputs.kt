package org.habitatinsights.field.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import org.habitatinsights.core.FieldDef
import org.habitatinsights.core.checkValue

/** Raw text the surveyor typed per field, converted to JSON only when the record is built. */
class FormState {
    val text: SnapshotStateMap<String, String> = mutableStateMapOf()
    val selected: SnapshotStateMap<String, Set<String>> = mutableStateMapOf()
    val flags: SnapshotStateMap<String, Boolean> = mutableStateMapOf()

    fun value(f: FieldDef): JsonElement? = when (f.type) {
        "number" -> text[f.id]?.trim()?.replace(',', '.')?.takeIf { it.isNotEmpty() }?.let { t -> t.toDoubleOrNull()?.let(::JsonPrimitive) ?: JsonPrimitive(t) }
        "integer" -> text[f.id]?.trim()?.takeIf { it.isNotEmpty() }?.let { t -> t.toLongOrNull()?.let(::JsonPrimitive) ?: JsonPrimitive(t) }
        "choice" -> selected[f.id]?.firstOrNull()?.let(::JsonPrimitive)
        "multi_choice" -> selected[f.id]?.takeIf { it.isNotEmpty() }?.let { s -> JsonArray(s.sorted().map(::JsonPrimitive)) }
        "boolean" -> flags[f.id]?.let(::JsonPrimitive)
        "text", "date" -> text[f.id]?.trim()?.takeIf { it.isNotEmpty() }?.let(::JsonPrimitive)
        else -> null // photos are taken with the camera buttons
    }

    fun values(fields: List<FieldDef>): Map<String, JsonElement> =
        fields.mapNotNull { f -> value(f)?.let { f.id to it } }.toMap()

    /** Problems per field, using the same rules as the server. */
    fun problems(fields: List<FieldDef>): List<String> = fields.mapNotNull { f ->
        val v = value(f)
        when {
            v == null && f.required && f.type != "photo" -> "${f.label} is required"
            v != null -> checkValue(f, v)?.let { "${f.label}: $it" }
            else -> null
        }
    }

    fun clear() { text.clear(); selected.clear(); flags.clear() }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FieldInput(f: FieldDef, state: FormState) {
    val label = buildString {
        append(f.label)
        f.unit?.takeIf { it != "count" }?.let { append(" ($it)") }
        if (f.required) append(" *")
    }
    val problem = state.value(f)?.let { checkValue(f, it) }
    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        when (f.type) {
            "number", "integer", "text", "date" -> OutlinedTextField(
                value = state.text[f.id] ?: "",
                onValueChange = { state.text[f.id] = it },
                label = { Text(label) },
                isError = problem != null,
                supportingText = { Text(problem ?: f.help ?: rangeHint(f)) },
                singleLine = f.type != "text",
                keyboardOptions = KeyboardOptions(
                    keyboardType = when (f.type) {
                        "number" -> KeyboardType.Decimal
                        "integer" -> KeyboardType.Number
                        else -> KeyboardType.Text
                    },
                ),
                modifier = Modifier.fillMaxWidth(),
            )
            "choice", "multi_choice" -> {
                Text(label, style = MaterialTheme.typography.labelLarge)
                FlowRow {
                    f.choices.forEach { c ->
                        val current = state.selected[f.id].orEmpty()
                        FilterChip(
                            selected = c.value in current,
                            onClick = {
                                state.selected[f.id] = when {
                                    f.type == "choice" -> if (c.value in current) emptySet() else setOf(c.value)
                                    c.value in current -> current - c.value
                                    else -> current + c.value
                                }
                            },
                            label = { Text(c.label) },
                            modifier = Modifier.padding(end = 6.dp),
                        )
                    }
                }
            }
            "boolean" -> Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = state.flags[f.id] == true, onCheckedChange = { state.flags[f.id] = it })
                Spacer(Modifier.width(12.dp))
                Text(label)
            }
        }
    }
}

private fun rangeHint(f: FieldDef): String = when {
    f.min != null && f.max != null -> "${num(f.min!!)} to ${num(f.max!!)}"
    f.min != null -> "at least ${num(f.min!!)}"
    f.max != null -> "at most ${num(f.max!!)}"
    else -> ""
}

private fun num(v: Double) = if (v == Math.floor(v)) v.toLong().toString() else v.toString()
