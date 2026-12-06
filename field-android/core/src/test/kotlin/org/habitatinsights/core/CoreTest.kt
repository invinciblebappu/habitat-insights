package org.habitatinsights.core

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.io.IOException
import java.time.Instant
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class CanonicalTest {
    private val vectors = HabitatJson.parseToJsonElement(File(Fixtures.contracts, "test-vectors/canonical.json").readText()).jsonObject

    @Test
    fun `numbers match the shared vectors`() {
        for (case in vectors.getValue("numbers").jsonArray) {
            val c = case.jsonObject
            assertEquals(c.str("out"), Canonical.canonicalize(c.getValue("in")), "input ${c["in"]}")
        }
    }

    @Test
    fun `objects match the shared vectors`() {
        for (case in vectors.getValue("objects").jsonArray) {
            val c = case.jsonObject
            assertEquals(c.str("out"), Canonical.canonicalize(c.getValue("in")))
        }
    }

    @Test
    fun `hashes of the Python-made example records are reproduced exactly`() {
        for (rec in Fixtures.exampleRecords()) assertEquals(rec.str("hash"), Canonical.recordHash(rec))
    }
}

class CheckerTest {
    @Test
    fun `example records pass and tampering is caught`() {
        val pkg = Fixtures.pkg()
        val checker = RecordChecker(pkg)
        for (rec in Fixtures.exampleRecords()) assertEquals(emptyList(), checker.check(rec))

        val tampered = Fixtures.exampleRecords()[1].let {
            JsonObject(it + ("values" to JsonObject(it.getValue("values").jsonObject + ("cover_pct" to JsonPrimitive(90)))))
        }
        val fresh = RecordChecker(pkg).also { it.check(Fixtures.exampleRecords()[0]) }
        assertTrue(fresh.check(tampered).any { "hash does not match" in it })
    }
}

class RecordFactoryTest {
    private val pkg = Fixtures.pkg()
    private val plot = pkg.project.plots[0]
    private val gps = GpsFix(plot.location.lat + 0.00001, plot.location.lon, 4.0, Instant.parse("2027-01-15T03:41:00Z"))

    @Test
    fun `created records are valid, sealed and use the device time zone`() {
        val f = Fixtures.factory(pkg)
        val event = f.surveyEvent(plot, Instant.parse("2027-01-15T03:40:00Z"), gps, listOf(Fixtures.SURVEYOR),
            mapOf("grazing" to JsonPrimitive("low"), "bare_ground_pct" to JsonPrimitive(15)))
        val obs = f.speciesObservation(event.str("event_id"), "q1m", "t-0001", null, "certain",
            mapOf("cover_pct" to JsonPrimitive(35), "abundance" to JsonPrimitive(42)))
        val rev = f.revision(obs.str("record_id"), "Recounted tillers", mapOf("/values/abundance" to (JsonPrimitive(42) to JsonPrimitive(40))))
        val checker = RecordChecker(pkg)
        for (r in listOf(event, obs, rev)) {
            assertEquals(emptyList(), checker.check(r))
            assertEquals(r.str("hash"), Canonical.recordHash(r))
        }
        assertEquals("2027-01-15T09:12:00+05:30", event.str("recorded_at"))
        assertEquals(1.1, event.getValue("distance_from_plot_m").jsonPrimitive.content.toDouble())
        assertEquals(40, Revisions.effective(listOf(event, obs, rev)).getValue(obs.str("record_id"))
            .getValue("values").jsonObject.getValue("abundance").jsonPrimitive.content.toInt())

        // Optional hand-off to the Python validator in CI: same rules, other language.
        System.getProperty("habitat.kotlinRecordsOut")?.let { out ->
            File(out).writeText(listOf(event, obs, rev).joinToString("\n", postfix = "\n") { it.toString() })
        }
    }

    @Test
    fun `revisions cannot touch identity fields`() {
        assertFailsWith<IllegalArgumentException> {
            Fixtures.factory(pkg).revision("x", "because", mapOf("/recorded_by" to (null to JsonPrimitive("someone"))))
        }
    }

    @Test
    fun `missing required value and out of range value are reported`() {
        val f = Fixtures.factory(pkg)
        val event = f.surveyEvent(plot, Instant.now(), gps, listOf(Fixtures.SURVEYOR), mapOf("grazing" to JsonPrimitive("severe")))
        val problems = RecordChecker(pkg).check(event)
        assertTrue(problems.any { "'grazing' 'severe' is not one of" in it }, problems.toString())
        assertTrue(problems.any { "required field 'bare_ground_pct' is missing" in it }, problems.toString())
    }
}

class QcTest {
    private val pkg = Fixtures.pkg()
    private val qc = FieldQc(pkg)
    private val plot = pkg.project.plots[0]

    @Test
    fun `gps accuracy and distance from plot`() {
        val far = GpsFix(plot.location.lat + 0.0003, plot.location.lon, 12.0, Instant.now()) // about 33 m north
        val findings = qc.forEvent(plot, far)
        assertEquals(listOf("gps_accuracy", "near_plot"), findings.map { it.ruleId })
        assertEquals(listOf("warn", "block"), findings.map { it.severity })
        assertTrue(findings.none { it.preventsSaving }, "distance can be acknowledged with a note")
        assertEquals("acknowledged", findings[1].toFlag("Plot marker moved by cattle").status)
    }

    @Test
    fun `duplicate species and unknown plant photos block saving`() {
        val dup = qc.forSpecies("t-0001", false, setOf("t-0001"), emptySet())
        assertTrue(dup.single().preventsSaving)
        val unknown = qc.forSpecies("MS-001", true, emptySet(), setOf("habitat", "leaf"))
        assertTrue(unknown.single().preventsSaving)
        assertTrue("whole plant" in unknown.single().message)
        assertEquals(emptyList(), qc.forSpecies("MS-001", true, emptySet(), pkg.protocol.unknownPlantPhotos.toSet()))
    }

    @Test
    fun `distance and bearing`() {
        assertEquals(111_195.0, Geo.distanceM(0.0, 0.0, 1.0, 0.0), 1.0)
        assertEquals(90.0, Geo.bearingDeg(0.0, 0.0, 0.0, 1.0), 1e-9)
    }
}

class SyncEngineTest {
    private val records = Fixtures.exampleRecords()

    private inner class FakeOutbox(photoBytes: ByteArray) : Outbox {
        val pending = records.mapIndexed { i, r -> OutboxRecord(i.toLong(), r.str("record_id"), r.str("project_id"), r) }.toMutableList()
        val synced = mutableListOf<String>()
        val rejected = mutableMapOf<String, List<String>>()
        val photos = mutableListOf(OutboxPhoto("p1", "x", Canonical.fileHash("photo".toByteArray()), "image/jpeg"))
        val stored = mutableMapOf("p1" to photoBytes)
        val uploaded = mutableListOf<String>()
        val failed = mutableMapOf<String, String>()
        override suspend fun pendingRecords(projectId: String, limit: Int) =
            pending.filter { it.recordId !in synced && it.recordId !in rejected }.take(limit)
        override suspend fun markSynced(recordIds: List<String>) { synced += recordIds }
        override suspend fun markRejected(recordId: String, problems: List<String>) { rejected[recordId] = problems }
        override suspend fun pendingPhotos(projectId: String) = photos.filter { it.photoId !in uploaded && it.photoId !in failed }
        override suspend fun readPhoto(photoId: String) = stored.getValue(photoId)
        override suspend fun markPhotoUploaded(photoId: String) { uploaded += photoId }
        override suspend fun markPhotoFailed(photoId: String, problem: String) { failed[photoId] = problem }
    }

    private class FakeApi(var online: Boolean = true, val rejectIds: Set<String> = emptySet()) : ServerApi {
        val received = mutableListOf<String>()
        val photos = mutableListOf<String>()
        override suspend fun uploadRecords(projectId: String, records: List<JsonObject>): List<RecordOutcome> {
            if (!online) throw IOException("no network")
            return records.map {
                val id = it.str("record_id")
                if (id in rejectIds) RecordOutcome(id, RecordStatus.REJECTED, listOf("nope"))
                else (if (id in received) RecordOutcome(id, RecordStatus.DUPLICATE, emptyList())
                else RecordOutcome(id, RecordStatus.ACCEPTED, emptyList())).also { _ -> received += id }
            }
        }
        override suspend fun uploadPhoto(projectId: String, photoId: String, bytes: ByteArray, mimeType: String) {
            if (!online) throw IOException("no network")
            photos += photoId
        }
    }

    @Test
    fun `records go in order in batches, then photos`() = runTest {
        val outbox = FakeOutbox("photo".toByteArray())
        val api = FakeApi()
        val report = SyncEngine(outbox, api, batchSize = 3).sync("x")
        assertEquals(4, report.accepted)
        assertEquals(records.map { it.str("record_id") }, api.received)
        assertEquals(listOf("p1"), api.photos)
        assertTrue(report.complete)
    }

    @Test
    fun `offline keeps everything on the device`() = runTest {
        val outbox = FakeOutbox("photo".toByteArray())
        val report = SyncEngine(outbox, FakeApi(online = false)).sync("x")
        assertTrue(report.offline)
        assertEquals(4, outbox.pendingRecords("x", 100).size)
        assertEquals(emptyList(), outbox.uploaded)
    }

    @Test
    fun `rejected records stay with their reasons and changed photos are not sent`() = runTest {
        val outbox = FakeOutbox("edited photo".toByteArray())
        val bad = records[2].str("record_id")
        val report = SyncEngine(outbox, FakeApi(rejectIds = setOf(bad))).sync("x")
        assertEquals(1, report.rejected)
        assertEquals(listOf("nope"), outbox.rejected[bad])
        assertEquals(1, report.photosFailed)
        assertTrue("no longer matches" in outbox.failed.getValue("p1"))
    }
}
