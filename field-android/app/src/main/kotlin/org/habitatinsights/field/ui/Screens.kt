package org.habitatinsights.field.ui

import androidx.activity.compose.BackHandler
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.CloudSync
import androidx.compose.material.icons.filled.Navigation
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.habitatinsights.core.Geo

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Root(vm: FieldViewModel) {
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(vm.message) {
        vm.message?.let { snackbar.showSnackbar(it); vm.message = null }
    }
    val screen = vm.screen
    val back: (() -> Unit)? = when (screen) {
        is Screen.Plots -> { { vm.screen = Screen.Projects } }
        is Screen.Event, is Screen.Sync -> { { vm.screen = Screen.Plots } }
        is Screen.Species -> null // finish the quadrat with the button, so nothing is left half-done
        else -> null
    }
    BackHandler(enabled = back != null) { back?.invoke() }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(title(vm, screen)) },
                navigationIcon = {
                    if (back != null) IconButton(onClick = back) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
                },
                actions = {
                    if (screen is Screen.Plots) IconButton(onClick = { vm.screen = Screen.Sync }) { Icon(Icons.Filled.CloudSync, "Sync") }
                    if (screen is Screen.Projects) TextButton(onClick = vm::signOut) { Text("Sign out") }
                },
            )
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            when (screen) {
                Screen.SignIn -> SignInScreen(vm)
                Screen.Projects -> ProjectsScreen(vm)
                Screen.Plots -> PlotsScreen(vm)
                is Screen.Event -> EventScreen(vm, screen)
                is Screen.Species -> SpeciesScreen(vm, screen)
                Screen.Sync -> SyncScreen(vm)
            }
        }
    }
}

private fun title(vm: FieldViewModel, s: Screen) = when (s) {
    Screen.SignIn -> "HABITAT Field"
    Screen.Projects -> "Projects"
    Screen.Plots -> vm.pkg?.project?.name ?: "Plots"
    is Screen.Event -> "Quadrat ${s.plot.code}"
    is Screen.Species -> "Species in ${s.plot.code}"
    Screen.Sync -> "Sync"
}

@Composable
fun SignInScreen(vm: FieldViewModel) {
    var server by rememberSaveable { mutableStateOf(vm.settings.serverUrl) }
    var email by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Sign in once while you have a connection. After that, projects and recording work offline.")
        OutlinedTextField(server, { server = it }, label = { Text("Server address") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), modifier = Modifier.fillMaxWidth())
        OutlinedTextField(email, { email = it }, label = { Text("Email") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth())
        OutlinedTextField(password, { password = it }, label = { Text("Password") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth())
        Button(onClick = { vm.signIn(server, email, password) }, enabled = !vm.busy && email.isNotBlank() && password.isNotBlank(),
            modifier = Modifier.fillMaxWidth()) { Text("Sign in") }
    }
}

@Composable
fun ProjectsScreen(vm: FieldViewModel) {
    LaunchedEffect(Unit) { if (vm.remote.isEmpty()) vm.loadRemote() }
    LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text("On this phone", style = MaterialTheme.typography.titleMedium) }
        if (vm.local.isEmpty()) item { Text("No projects downloaded yet.") }
        items(vm.local, key = { "local-" + it.project.id }) { p ->
            Card(Modifier.fillMaxWidth().clickable { vm.open(p) }) {
                Column(Modifier.padding(14.dp)) {
                    Text(p.project.name, fontWeight = FontWeight.SemiBold)
                    Text("Version ${p.project.version} · ${p.project.plots.count { it.status == "planned" }} plots · ${p.protocol.name}")
                }
            }
        }
        item {
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("On the server", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                TextButton(onClick = { vm.loadRemote() }) { Text("Refresh") }
            }
        }
        items(vm.remote, key = { "remote-" + it.id }) { p ->
            val have = vm.local.firstOrNull { it.project.id == p.id }?.project?.version
            Card(Modifier.fillMaxWidth()) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(p.name, fontWeight = FontWeight.SemiBold)
                        Text("Your role: ${p.role} · latest ${p.latestVersion ?: "none"}" + (have?.let { " · on phone $it" } ?: ""))
                    }
                    OutlinedButton(onClick = { vm.download(p) }, enabled = !vm.busy && p.latestVersion != null && have != p.latestVersion) {
                        Text(if (have == null) "Download" else "Update")
                    }
                }
            }
        }
    }
}

@Composable
fun PlotsScreen(vm: FieldViewModel) {
    val pkg = vm.pkg ?: return
    val fix by vm.gps.collectAsStateWithLifecycle()
    val visited = vm.visitedPlotIds()
    val plots = pkg.project.plots.filter { it.status != "dropped" }.let { list ->
        val f = fix
        if (f == null) list else list.sortedBy { Geo.distanceM(f.lat, f.lon, it.location.lat, it.location.lon) }
    }
    Column(Modifier.padding(horizontal = 16.dp)) {
        GpsLine(fix)
        Text("${visited.size} of ${pkg.project.plots.count { it.status == "planned" }} planned plots surveyed. Nearest first.",
            Modifier.padding(vertical = 6.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(plots, key = { it.id }) { plot ->
                val f = fix
                Card(Modifier.fillMaxWidth().clickable { vm.screen = Screen.Event(plot) }) {
                    Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (plot.id in visited) Icon(Icons.Filled.CheckCircle, "Surveyed", tint = MaterialTheme.colorScheme.primary)
                        else Box(Modifier.size(24.dp))
                        Column(Modifier.weight(1f).padding(start = 10.dp)) {
                            Text(plot.code + if (plot.status == "reserve") "  (reserve)" else "", fontWeight = FontWeight.SemiBold)
                            Text(plot.stratumId?.let { "Stratum $it" } ?: "")
                        }
                        if (f != null) {
                            val d = Geo.distanceM(f.lat, f.lon, plot.location.lat, plot.location.lon)
                            val b = Geo.bearingDeg(f.lat, f.lon, plot.location.lat, plot.location.lon)
                            Icon(Icons.Filled.Navigation, "Direction", Modifier.rotate(b.toFloat()))
                            Text(formatDistance(d), Modifier.padding(start = 6.dp))
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun GpsLine(fix: org.habitatinsights.core.GpsFix?) {
    val text = if (fix == null) "Waiting for GPS… stand in the open." else
        "GPS ±${"%.0f".format(fix.accuracyM)} m · ${"%.6f".format(fix.lat)}, ${"%.6f".format(fix.lon)}"
    Text(text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
}

fun formatDistance(m: Double) = if (m < 1000) "${"%.0f".format(m)} m" else "${"%.2f".format(m / 1000)} km"
