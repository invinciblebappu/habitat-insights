package org.habitatinsights.field.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.habitatinsights.core.FieldDef
import org.habitatinsights.core.Geo
import org.habitatinsights.core.QcFinding
import org.habitatinsights.core.Taxon
import java.time.Instant

/** Camera button: takes one photo into app storage and reports it once it is safely written. */
@Composable
fun rememberCamera(vm: FieldViewModel, onTaken: (TakenPhoto) -> Unit): (String) -> Unit {
    var pending by remember { mutableStateOf<Pair<String, org.habitatinsights.field.data.PhotoStore.Pending>?>(null) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val (role, p) = pending ?: return@rememberLauncherForActivityResult
        pending = null
        if (ok && p.file.length() > 0) onTaken(TakenPhoto(p.photoId, role, p.file, vm.photos.hash(p.file), Instant.now(), vm.gps.value))
        else vm.say("No photo was taken.")
    }
    return { role ->
        val p = vm.photos.newPhoto()
        pending = role to p
        launcher.launch(p.uri)
    }
}

@Composable
fun EventScreen(vm: FieldViewModel, s: Screen.Event) {
    val pkg = vm.pkg ?: return
    val fix by vm.gps.collectAsStateWithLifecycle()
    val form = remember(s.plot.id) { FormState() }
    val photos = remember(s.plot.id) { mutableStateListOf<TakenPhoto>() }
    val startedAt = remember(s.plot.id) { Instant.now() }
    var noVegetation by remember { mutableStateOf(false) }
    var notes by remember { mutableStateOf("") }
    var problems by remember { mutableStateOf<List<String>>(emptyList()) }
    var askAck by remember { mutableStateOf<List<QcFinding>?>(null) }
    val scope = rememberCoroutineScope()
    val camera = rememberCamera(vm) { photos += it }
    val fields = pkg.protocol.eventFields
    val subunit = pkg.protocol.samplingUnit.subunits.first()

    fun save(ack: String?) = scope.launch {
        problems = form.problems(fields)
        if (problems.isNotEmpty()) return@launch
        val (outcome, eventId) = vm.saveEvent(s.plot, startedAt, fix, form.values(fields), photos.toList(), noVegetation, notes, ack)
        when (outcome) {
            is SaveOutcome.Saved -> vm.screen = Screen.Species(eventId!!, s.plot, subunit.id)
            is SaveOutcome.Problems -> problems = outcome.problems
            is SaveOutcome.NeedsAcknowledgement -> askAck = outcome.findings
        }
    }

    Column(Modifier.padding(16.dp).verticalScroll(rememberScrollState())) {
        GpsLine(fix)
        fix?.let { f ->
            val d = Geo.distanceM(f.lat, f.lon, s.plot.location.lat, s.plot.location.lon)
            val b = Geo.bearingDeg(f.lat, f.lon, s.plot.location.lat, s.plot.location.lon)
            Text("${formatDistance(d)} to the plot, bearing ${"%.0f".format(b)}° from north",
                style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(vertical = 8.dp))
            vm.eventQc(s.plot, f).forEach { Text("• ${it.message}", color = MaterialTheme.colorScheme.error) }
        }
        Text("${pkg.protocol.name}: ${subunit.label ?: subunit.id}, ${subunit.areaM2} m²", style = MaterialTheme.typography.bodySmall)
        HorizontalDivider(Modifier.padding(vertical = 8.dp))
        fields.forEach { FieldInput(it, form) }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(noVegetation, { noVegetation = it })
            Text("No target plants in this quadrat", Modifier.padding(start = 10.dp))
        }
        OutlinedTextField(notes, { notes = it }, label = { Text("Notes") }, modifier = Modifier.fillMaxWidth())
        OutlinedButton(onClick = { camera("quadrat_overview") }, modifier = Modifier.padding(vertical = 8.dp)) {
            Icon(Icons.Filled.CameraAlt, null); Text("  Quadrat photo (${photos.size})")
        }
        problems.forEach { Text("• $it", color = MaterialTheme.colorScheme.error) }
        Button(onClick = { save(null) }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
            Text(if (noVegetation) "Save empty quadrat" else "Save and record species")
        }
    }

    askAck?.let { findings ->
        var note by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { askAck = null },
            title = { Text("Check before saving") },
            text = {
                Column {
                    findings.forEach { Text("• ${it.message}") }
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(note, { note = it }, label = { Text("Why is it acceptable here?") })
                }
            },
            confirmButton = { TextButton(onClick = { askAck = null; save(note.trim()) }, enabled = note.trim().length >= 3) { Text("Save with note") } },
            dismissButton = { TextButton(onClick = { askAck = null }) { Text("Go back") } },
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SpeciesScreen(vm: FieldViewModel, s: Screen.Species) {
    val pkg = vm.pkg ?: return
    var query by remember { mutableStateOf("") }
    var taxon by remember { mutableStateOf<Taxon?>(null) }
    var morpho by remember { mutableStateOf<String?>(null) }
    var confidence by remember { mutableStateOf("certain") }
    var notes by remember { mutableStateOf("") }
    var problems by remember { mutableStateOf<List<String>>(emptyList()) }
    var correcting by remember { mutableStateOf<JsonObject?>(null) }
    val form = remember { FormState() }
    val photos = remember { mutableStateListOf<TakenPhoto>() }
    val scope = rememberCoroutineScope()
    val camera = rememberCamera(vm) { photos += it }

    val recorded = vm.records.filter { it["record_type"]?.jsonPrimitive?.content == "species_observation" && it.s("event_id") == s.eventId }
        .map { vm.current(it.s("record_id")) ?: it }
    val totalCover = recorded.sumOf { (it["values"] as? JsonObject)?.get("cover_pct")?.jsonPrimitive?.content?.toDoubleOrNull() ?: 0.0 }
    val fields: List<FieldDef> = taxon?.let { pkg.protocol.speciesFieldsFor(it.groups) } ?: pkg.protocol.fields.filter { it.level == "species" }

    fun reset() { taxon = null; morpho = null; query = ""; notes = ""; confidence = "certain"; problems = emptyList(); form.clear(); photos.clear() }

    Column(Modifier.padding(16.dp).verticalScroll(rememberScrollState())) {
        Text("${recorded.size} species recorded · total cover ${"%.0f".format(totalCover)}%", fontWeight = FontWeight.SemiBold)
        recorded.forEach { r ->
            val t = r.getValue("taxon").jsonObject
            val name = t["checklist_taxon_id"]?.jsonPrimitive?.content?.let { pkg.taxaById[it]?.scientificName } ?: t["morphospecies"]?.jsonPrimitive?.content
            val values = (r["values"] as? JsonObject)?.entries?.joinToString { "${it.key} ${it.value.jsonPrimitive.content}" }
            Text("• $name — $values", Modifier.clickable { correcting = r }.padding(vertical = 2.dp))
        }
        if (recorded.isNotEmpty()) Text("Tap a species to correct a value.", style = MaterialTheme.typography.bodySmall)
        HorizontalDivider(Modifier.padding(vertical = 10.dp))

        if (taxon == null && morpho == null) {
            OutlinedTextField(query, { query = it }, label = { Text("Search name, synonym, family or local name") }, modifier = Modifier.fillMaxWidth())
            val q = query.trim().lowercase()
            val hits = if (q.length < 2) emptyList() else pkg.checklist.taxa.filter { t ->
                t.scientificName.lowercase().contains(q) || t.family.lowercase().contains(q) ||
                    t.synonyms.any { it.name.lowercase().contains(q) } || t.vernacularNames.any { it.name.lowercase().contains(q) }
            }.take(30)
            hits.forEach { t ->
                Card(Modifier.fillMaxWidth().padding(vertical = 3.dp).clickable { taxon = t }) {
                    Column(Modifier.padding(10.dp)) {
                        Text(t.scientificName + (t.authority?.let { " $it" } ?: ""), fontStyle = FontStyle.Italic)
                        Text(listOfNotNull(t.family, t.vernacularNames.firstOrNull()?.name).joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            OutlinedButton(onClick = { morpho = vm.nextMorphospecies() }, modifier = Modifier.padding(top = 8.dp)) { Text("Unknown plant") }
        } else {
            Text(taxon?.scientificName ?: "Unknown plant ${morpho}", style = MaterialTheme.typography.titleMedium,
                fontStyle = if (taxon != null) FontStyle.Italic else FontStyle.Normal)
            TextButton(onClick = { reset() }) { Text("Choose a different species") }
            if (taxon != null) FlowRow {
                listOf("certain", "probable", "uncertain").forEach { c ->
                    FilterChip(confidence == c, { confidence = c }, label = { Text(c) }, modifier = Modifier.padding(end = 6.dp))
                }
            }
            fields.forEach { FieldInput(it, form) }
            if (morpho != null) {
                Text("Required photos", style = MaterialTheme.typography.labelLarge)
                FlowRow {
                    pkg.protocol.unknownPlantPhotos.forEach { role ->
                        val done = photos.any { it.role == role }
                        AssistChip(onClick = { camera(role) }, label = { Text(role.replace('_', ' ')) },
                            leadingIcon = { Icon(if (done) Icons.Filled.Check else Icons.Filled.CameraAlt, null) },
                            modifier = Modifier.padding(end = 6.dp))
                    }
                }
            } else {
                OutlinedButton(onClick = { camera("whole_plant") }) { Icon(Icons.Filled.CameraAlt, null); Text("  Photo (${photos.size})") }
            }
            OutlinedTextField(notes, { notes = it }, label = { Text("Notes") }, modifier = Modifier.fillMaxWidth())
            problems.forEach { Text("• $it", color = MaterialTheme.colorScheme.error) }
            Button(onClick = {
                scope.launch {
                    problems = form.problems(fields)
                    if (problems.isNotEmpty()) return@launch
                    when (val out = vm.saveSpecies(s.eventId, s.subunitId, taxon?.id, morpho, if (morpho != null) "uncertain" else confidence,
                        form.values(fields), photos.toList(), notes)) {
                        is SaveOutcome.Saved -> { vm.say("Saved."); reset() }
                        is SaveOutcome.Problems -> problems = out.problems
                        is SaveOutcome.NeedsAcknowledgement -> problems = out.findings.map { it.message }
                    }
                }
            }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) { Text("Save species") }
        }
        HorizontalDivider(Modifier.padding(vertical = 10.dp))
        Button(onClick = { vm.screen = Screen.Plots }, enabled = taxon == null && morpho == null, modifier = Modifier.fillMaxWidth()) {
            Text("Finish quadrat")
        }
    }

    correcting?.let { rec -> CorrectionDialog(vm, rec, pkg.protocol.fields.filter { it.level == "species" }) { correcting = null } }
}

@Composable
private fun CorrectionDialog(vm: FieldViewModel, record: JsonObject, fields: List<FieldDef>, close: () -> Unit) {
    var field by remember { mutableStateOf(fields.firstOrNull { it.type == "number" || it.type == "integer" } ?: fields.first()) }
    val form = remember { FormState() }
    var reason by remember { mutableStateOf("") }
    var problems by remember { mutableStateOf<List<String>>(emptyList()) }
    val scope = rememberCoroutineScope()
    AlertDialog(
        onDismissRequest = close,
        title = { Text("Correct a value") },
        text = {
            Column {
                Text("The original stays unchanged; the correction is stored as a new, dated record.", style = MaterialTheme.typography.bodySmall)
                fields.filter { it.type != "photo" }.forEach { f ->
                    Text((if (f == field) "▸ " else "  ") + f.label, Modifier.clickable { field = f; form.clear() }.padding(vertical = 4.dp))
                }
                FieldInput(field, form)
                OutlinedTextField(reason, { reason = it }, label = { Text("Reason") })
                problems.forEach { Text("• $it", color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                scope.launch {
                    val v = form.value(field)
                    problems = form.problems(listOf(field)) + listOfNotNull(if (v == null) "enter the corrected value" else null)
                    if (problems.isNotEmpty()) return@launch
                    when (val out = vm.correct(record, "/values/${field.id}", v!!, reason)) {
                        SaveOutcome.Saved -> close()
                        is SaveOutcome.Problems -> problems = out.problems
                        is SaveOutcome.NeedsAcknowledgement -> problems = out.findings.map { it.message }
                    }
                }
            }) { Text("Save correction") }
        },
        dismissButton = { TextButton(onClick = close) { Text("Cancel") } },
    )
}

@Composable
fun SyncScreen(vm: FieldViewModel) {
    val c = vm.counts
    LaunchedEffect(Unit) { vm.pkg?.let { vm.open(it) } }
    Column(Modifier.padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Everything you record is saved on this phone first and is never deleted by syncing.")
        if (c != null) {
            Text("Waiting to send: ${c.pending} records, ${c.photosPending} photos", fontWeight = FontWeight.SemiBold)
            Text("Sent and confirmed: ${c.synced} records")
            if (c.rejected > 0) Text("Refused by the server: ${c.rejected} records", color = MaterialTheme.colorScheme.error)
            if (c.photosFailed > 0) Text("Photos that could not be sent: ${c.photosFailed}", color = MaterialTheme.colorScheme.error)
        }
        val last = vm.settings.lastSync
        Text(if (last == 0L) "Never synced from this phone." else "Last complete sync: ${java.text.DateFormat.getDateTimeInstance().format(java.util.Date(last))}",
            style = MaterialTheme.typography.bodySmall)
        Button(onClick = { vm.syncNow() }, enabled = !vm.busy, modifier = Modifier.fillMaxWidth()) { Text("Sync now") }
        vm.rejections.forEach { r ->
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(10.dp)) {
                    Text("${r.recordType} ${r.recordId.take(8)}", fontWeight = FontWeight.SemiBold)
                    Text(r.problems, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        Text("Signed in as ${vm.settings.displayName ?: "unknown"} · device ${vm.settings.deviceId.take(8)} · server ${vm.settings.serverUrl}",
            style = MaterialTheme.typography.bodySmall)
    }
}
