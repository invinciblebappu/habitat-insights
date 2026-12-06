package org.habitatinsights.field.ui

import android.app.Application
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.habitatinsights.core.FieldQc
import org.habitatinsights.core.GpsFix
import org.habitatinsights.core.HttpServerApi
import org.habitatinsights.core.PhotoRef
import org.habitatinsights.core.Plot
import org.habitatinsights.core.ProjectPackage
import org.habitatinsights.core.QcFinding
import org.habitatinsights.core.RecordChecker
import org.habitatinsights.core.RecordFactory
import org.habitatinsights.core.RecordingContext
import org.habitatinsights.core.RemoteProject
import org.habitatinsights.core.Revisions
import org.habitatinsights.core.ServerRefused
import org.habitatinsights.core.SyncEngine
import org.habitatinsights.core.SyncReport
import org.habitatinsights.field.BuildConfig
import org.habitatinsights.field.FieldApp
import org.habitatinsights.field.data.FieldDatabase
import java.io.File
import java.io.IOException
import java.time.Instant

sealed interface Screen {
    data object SignIn : Screen
    data object Projects : Screen
    data object Plots : Screen
    data class Event(val plot: Plot) : Screen
    data class Species(val eventId: String, val plot: Plot, val subunitId: String) : Screen
    data object Sync : Screen
}

/** A photo taken in this session, before its record is saved. */
data class TakenPhoto(val photoId: String, val role: String, val file: File, val hash: String, val takenAt: Instant, val gps: GpsFix?)

/** The result of trying to save: saved, or the reasons it was not. */
sealed interface SaveOutcome {
    data object Saved : SaveOutcome
    data class Problems(val problems: List<String>) : SaveOutcome
    data class NeedsAcknowledgement(val findings: List<QcFinding>) : SaveOutcome
}

class FieldViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as FieldApp
    private val db: FieldDatabase get() = app.db
    val settings get() = app.settings
    val photos get() = app.photos
    val gps = app.location.fix

    var screen by mutableStateOf<Screen>(if (app.settings.tokens == null) Screen.SignIn else Screen.Projects)
    var busy by mutableStateOf(false)
    var message by mutableStateOf<String?>(null)
    val remote = mutableStateListOf<RemoteProject>()
    val local = mutableStateListOf<ProjectPackage>()
    var pkg by mutableStateOf<ProjectPackage?>(null)
    val records = mutableStateListOf<JsonObject>()
    var counts by mutableStateOf<FieldDatabase.Counts?>(null)
    var rejections by mutableStateOf<List<FieldDatabase.Rejection>>(emptyList())
    var lastReport by mutableStateOf<SyncReport?>(null)
    private var checker: RecordChecker? = null

    init {
        viewModelScope.launch { refreshLocal() }
    }

    fun say(text: String) { message = text }
    fun startGps() = app.location.start()
    private fun api() = HttpServerApi(settings.serverUrl, settings)

    private fun launchBusy(block: suspend () -> Unit) = viewModelScope.launch {
        busy = true
        try {
            block()
        } catch (e: ServerRefused) {
            message = e.message
            if (e.code == 401) screen = Screen.SignIn
        } catch (e: IOException) {
            message = "Cannot reach the server (${e.message}). Your data is safe on this phone."
        } catch (e: Exception) {
            message = e.message ?: e.toString()
        } finally {
            busy = false
        }
    }

    // ---- account and projects -------------------------------------------------------------------

    fun signIn(server: String, email: String, password: String) = launchBusy {
        settings.serverUrl = server
        val api = api()
        api.login(email.trim(), password)
        val me = api.me()
        settings.userId = me.id
        settings.displayName = me.displayName
        api.registerDevice(settings.deviceId, "${Build.MANUFACTURER} ${Build.MODEL}".trim())
        screen = Screen.Projects
        loadRemote()
    }

    fun signOut() {
        settings.signOut()
        screen = Screen.SignIn
    }

    fun loadRemote() = launchBusy {
        val list = api().projects()
        remote.clear()
        remote.addAll(list)
    }

    fun download(p: RemoteProject) = launchBusy {
        val version = p.latestVersion ?: throw IllegalStateException("${p.name} has no published version yet")
        val (pkg, hash) = api().downloadPackage(p.id, version)
        db.saveProject(pkg, hash)
        refreshLocal()
        message = "Downloaded ${pkg.project.name} version $version. It now works offline."
    }

    private suspend fun refreshLocal() {
        local.clear()
        local.addAll(db.projects())
    }

    fun open(p: ProjectPackage) = viewModelScope.launch {
        pkg = p
        reloadRecords()
        screen = Screen.Plots
    }

    private suspend fun reloadRecords() {
        val p = pkg ?: return
        val all = db.records(p.project.id)
        records.clear()
        records.addAll(all)
        checker = RecordChecker(p).also { c -> all.forEach(c::remember) }
        counts = db.counts(p.project.id)
        rejections = db.rejections(p.project.id)
    }

    // ---- recording --------------------------------------------------------------------------------

    private fun factory(p: ProjectPackage) = RecordFactory(
        RecordingContext(p, settings.userId ?: error("sign in first"), settings.deviceId, BuildConfig.VERSION_NAME),
    )

    fun visitedPlotIds(): Set<String> =
        records.filter { it.s("record_type") == "survey_event" }.map { it.s("plot_id") }.toSet()

    fun eventQc(plot: Plot, fix: GpsFix): List<QcFinding> = FieldQc(pkg!!).forEvent(plot, fix)

    /** Saves a survey event. Blocking QC findings must be acknowledged with a note first. */
    suspend fun saveEvent(
        plot: Plot, startedAt: Instant, fix: GpsFix?, values: Map<String, JsonElement>, photosTaken: List<TakenPhoto>,
        noVegetation: Boolean, notes: String, acknowledgement: String?,
    ): Pair<SaveOutcome, String?> {
        val p = pkg ?: return SaveOutcome.Problems(listOf("no project open")) to null
        if (fix == null) return SaveOutcome.Problems(listOf("No GPS fix yet. Wait in the open sky for a position.")) to null
        val findings = eventQc(plot, fix)
        if (findings.any { it.blocks } && acknowledgement.isNullOrBlank()) return SaveOutcome.NeedsAcknowledgement(findings) to null
        val flags = findings.map { if (it.blocks) it.toFlag(acknowledgement) else it.toFlag() }
        val record = factory(p).surveyEvent(
            plot, startedAt, fix, listOfNotNull(settings.userId), values, flags, photosTaken.map { it.toRef() }, noVegetation, notes,
        )
        val outcome = store(record, photosTaken)
        return outcome to (if (outcome is SaveOutcome.Saved) record.s("event_id") else null)
    }

    fun speciesInQuadrat(eventId: String, subunitId: String): Set<String> = checker?.speciesIn(eventId, subunitId).orEmpty()

    fun nextMorphospecies(): String {
        val used = records.mapNotNull { r ->
            (r["taxon"] as? JsonObject)?.get("morphospecies")?.jsonPrimitive?.content?.removePrefix("MS-")?.toIntOrNull()
        }
        return "MS-%03d".format((used.maxOrNull() ?: 0) + 1)
    }

    suspend fun saveSpecies(
        eventId: String, subunitId: String, taxonId: String?, morphospecies: String?, confidence: String,
        values: Map<String, JsonElement>, photosTaken: List<TakenPhoto>, notes: String,
    ): SaveOutcome {
        val p = pkg ?: return SaveOutcome.Problems(listOf("no project open"))
        val key = taxonId ?: morphospecies!!
        val findings = FieldQc(p).forSpecies(key, morphospecies != null, speciesInQuadrat(eventId, subunitId), photosTaken.map { it.role }.toSet())
        findings.filter { it.preventsSaving }.takeIf { it.isNotEmpty() }?.let { hard ->
            return SaveOutcome.Problems(hard.map { it.message })
        }
        val record = factory(p).speciesObservation(
            eventId, subunitId, taxonId, morphospecies, confidence, values, findings.map { it.toFlag() }, photosTaken.map { it.toRef() }, notes,
        )
        return store(record, photosTaken)
    }

    /** Corrects a value in a saved record by adding a revision record. The original stays as it was. */
    suspend fun correct(original: JsonObject, path: String, newValue: JsonElement, reason: String): SaveOutcome {
        val p = pkg ?: return SaveOutcome.Problems(listOf("no project open"))
        val old = current(original.s("record_id"))?.let { pointerGet(it, path) }
        val record = try {
            factory(p).revision(original.s("record_id"), reason, mapOf(path to (old to newValue)))
        } catch (e: IllegalArgumentException) {
            return SaveOutcome.Problems(listOf(e.message ?: "invalid correction"))
        }
        return store(record, emptyList())
    }

    fun current(recordId: String): JsonObject? = Revisions.effective(records.toList())[recordId]

    private suspend fun store(record: JsonObject, photosTaken: List<TakenPhoto>): SaveOutcome {
        val problems = checker?.check(record).orEmpty()
        if (problems.isNotEmpty()) return SaveOutcome.Problems(problems)
        db.addRecord(record, photosTaken.associate { it.photoId to it.file })
        reloadRecords()
        return SaveOutcome.Saved
    }

    // ---- sync ---------------------------------------------------------------------------------------

    fun syncNow() = launchBusy {
        val p = pkg ?: return@launchBusy
        val report = SyncEngine(db, api()).sync(p.project.id)
        lastReport = report
        if (report.complete) settings.lastSync = System.currentTimeMillis()
        reloadRecords()
        message = when {
            report.offline -> "Offline. ${counts?.pending ?: 0} records are waiting on this phone and will be sent later."
            report.error != null -> "Sync stopped: ${report.error}"
            else -> "Sync done: ${report.accepted} sent, ${report.duplicates} already on the server, ${report.rejected} refused, " +
                "${report.photosUploaded} photos sent."
        }
    }

    private fun TakenPhoto.toRef() = PhotoRef(photoId, role, hash, takenAt, "image/jpeg", gps?.lat, gps?.lon)
}

internal fun JsonObject.s(key: String): String = getValue(key).jsonPrimitive.content

internal fun pointerGet(doc: JsonObject, pointer: String): JsonElement? {
    var node: JsonElement? = doc
    for (part in pointer.removePrefix("/").split("/")) {
        node = (node as? JsonObject)?.get(part) ?: return null
    }
    return node
}

internal fun JsonElement.objOrNull(): JsonObject? = runCatching { jsonObject }.getOrNull()
