package org.habitatinsights.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.Clock
import java.time.Instant
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

data class GpsFix(
    val lat: Double,
    val lon: Double,
    val accuracyM: Double,
    val fixTime: Instant,
    val altitudeM: Double? = null,
    val provider: String = "gps",
)

data class PhotoRef(
    val photoId: String,
    val role: String,
    val fileHash: String,
    val takenAt: Instant,
    val mimeType: String = "image/jpeg",
    val lat: Double? = null,
    val lon: Double? = null,
)

/** Who and what is recording, fixed for a session on one device. */
data class RecordingContext(
    val pkg: ProjectPackage,
    val surveyorId: String,
    val deviceId: String,
    val appVersion: String,
)

/**
 * Creates field records exactly as the contracts define them, each sealed with its hash.
 * Records are never modified after creation; corrections are new revision records.
 */
class RecordFactory(private val ctx: RecordingContext, private val clock: Clock = Clock.systemDefaultZone()) {
    private val fmt = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ssXXX")

    fun timestamp(instant: Instant = clock.instant()): String =
        OffsetDateTime.ofInstant(instant, clock.zone).format(fmt)

    private fun base(type: String, id: String): MutableMap<String, JsonElement> = linkedMapOf(
        "schema_version" to JsonPrimitive("1.0.0"),
        "record_type" to JsonPrimitive(type),
        "record_id" to JsonPrimitive(id),
        "project_id" to JsonPrimitive(ctx.pkg.project.id),
        "project_version" to JsonPrimitive(ctx.pkg.project.version),
        "protocol_version" to JsonPrimitive(ctx.pkg.protocol.version),
        "recorded_by" to JsonPrimitive(ctx.surveyorId),
        "device_id" to JsonPrimitive(ctx.deviceId),
        "recorded_at" to JsonPrimitive(timestamp()),
        "app_version" to JsonPrimitive(ctx.appVersion),
    )

    private fun seal(fields: MutableMap<String, JsonElement>): JsonObject {
        val unsealed = JsonObject(fields)
        return JsonObject(fields + ("hash" to JsonPrimitive(Canonical.recordHash(unsealed))))
    }

    fun surveyEvent(
        plot: Plot,
        startedAt: Instant,
        gps: GpsFix,
        surveyors: List<String>,
        values: Map<String, JsonElement>,
        flags: List<QcFlag> = emptyList(),
        photos: List<PhotoRef> = emptyList(),
        noVegetation: Boolean = false,
        notes: String? = null,
        endedAt: Instant? = null,
    ): JsonObject {
        val id = Ids.uuid7()
        val f = base("survey_event", id)
        f["qc_flags"] = flagsJson(flags)
        f["event_id"] = JsonPrimitive(id)
        f["plot_id"] = JsonPrimitive(plot.id)
        f["plot_code"] = JsonPrimitive(plot.code)
        f["started_at"] = JsonPrimitive(timestamp(startedAt))
        endedAt?.let { f["ended_at"] = JsonPrimitive(timestamp(it)) }
        f["gps"] = gpsJson(gps)
        f["distance_from_plot_m"] = JsonPrimitive(
            round1(Geo.distanceM(gps.lat, gps.lon, plot.location.lat, plot.location.lon)),
        )
        f["surveyors"] = JsonArray(surveyors.map(::JsonPrimitive))
        if (noVegetation) f["no_vegetation"] = JsonPrimitive(true)
        f["values"] = JsonObject(values)
        if (photos.isNotEmpty()) f["photos"] = photosJson(photos)
        notes?.takeIf { it.isNotBlank() }?.let { f["notes"] = JsonPrimitive(it) }
        return seal(f)
    }

    fun speciesObservation(
        eventId: String,
        subunitId: String,
        taxonId: String?,
        morphospecies: String?,
        confidence: String?,
        values: Map<String, JsonElement>,
        flags: List<QcFlag> = emptyList(),
        photos: List<PhotoRef> = emptyList(),
        notes: String? = null,
    ): JsonObject {
        require((taxonId == null) != (morphospecies == null)) { "give exactly one of taxonId or morphospecies" }
        val f = base("species_observation", Ids.uuid7())
        f["qc_flags"] = flagsJson(flags)
        f["event_id"] = JsonPrimitive(eventId)
        f["subunit_id"] = JsonPrimitive(subunitId)
        f["taxon"] = buildJsonObject {
            taxonId?.let { put("checklist_taxon_id", it) }
            morphospecies?.let { put("morphospecies", it) }
            confidence?.let { put("confidence", it) }
        }
        f["values"] = JsonObject(values)
        if (photos.isNotEmpty()) f["photos"] = photosJson(photos)
        notes?.takeIf { it.isNotBlank() }?.let { f["notes"] = JsonPrimitive(it) }
        return seal(f)
    }

    /** A correction. `changes` maps a JSON Pointer (e.g. /values/cover_pct) to (old, new). */
    fun revision(
        revises: String,
        reason: String,
        changes: Map<String, Pair<JsonElement?, JsonElement>>,
    ): JsonObject {
        require(reason.trim().length >= 3) { "a revision needs a reason" }
        require(changes.isNotEmpty()) { "a revision needs at least one change" }
        changes.keys.forEach { require(it.startsWith("/") && it !in Revisions.PROTECTED) { "cannot revise $it" } }
        val f = base("revision", Ids.uuid7())
        f["qc_flags"] = JsonArray(emptyList())
        f["revises"] = JsonPrimitive(revises)
        f["reason"] = JsonPrimitive(reason.trim())
        f["layer"] = JsonPrimitive("field")
        f["changes"] = buildJsonArray {
            changes.forEach { (path, oldNew) ->
                add(buildJsonObject {
                    put("path", path)
                    oldNew.first?.let { put("old", it) }
                    put("new", oldNew.second)
                })
            }
        }
        return seal(f)
    }

    private fun gpsJson(g: GpsFix) = buildJsonObject {
        put("location", pointJson(g.lat, g.lon))
        put("accuracy_m", round1(g.accuracyM))
        g.altitudeM?.let { put("altitude_m", round1(it)) }
        put("fix_time", timestamp(g.fixTime))
        put("provider", g.provider)
    }

    private fun photosJson(photos: List<PhotoRef>) = JsonArray(photos.map { p ->
        buildJsonObject {
            put("photo_id", p.photoId)
            put("role", p.role)
            put("file_hash", p.fileHash)
            put("taken_at", timestamp(p.takenAt))
            put("mime_type", p.mimeType)
            if (p.lat != null && p.lon != null) put("location", pointJson(p.lat, p.lon))
        }
    })

    private fun flagsJson(flags: List<QcFlag>) = JsonArray(flags.map { it.toJson() })

    companion object {
        fun pointJson(lat: Double, lon: Double) = buildJsonObject {
            put("type", "Point")
            put("coordinates", buildJsonArray {
                add(JsonPrimitive(round7(lon)))
                add(JsonPrimitive(round7(lat)))
            })
        }

        fun round1(v: Double) = Math.round(v * 10) / 10.0
        fun round7(v: Double) = Math.round(v * 1e7) / 1e7
        val NULL: JsonElement = JsonNull
    }
}
