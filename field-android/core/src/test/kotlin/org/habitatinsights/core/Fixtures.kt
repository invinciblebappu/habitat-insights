package org.habitatinsights.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import java.io.File
import java.time.Clock
import java.time.Instant
import java.time.ZoneId

object Fixtures {
    val contracts = File(System.getProperty("habitat.contracts") ?: "../../contracts")
    val examples = File(contracts, "examples")

    fun pkg(): ProjectPackage = ProjectPackage.parse(
        File(examples, "project.example.json").readText(),
        File(examples, "protocol.example.json").readText(),
        File(examples, "checklist.example.json").readText(),
    )

    fun exampleRecords(): List<JsonObject> =
        File(examples, "records.example.jsonl").readLines().filter { it.isNotBlank() }
            .map { HabitatJson.parseToJsonElement(it).jsonObject }

    const val SURVEYOR = "01938a10-0000-7000-8000-0000000000a2"
    const val DEVICE = "01938a10-0000-7000-8000-0000000000d1"

    val clock: Clock = Clock.fixed(Instant.parse("2027-01-15T03:42:00Z"), ZoneId.of("Asia/Kolkata"))

    fun factory(pkg: ProjectPackage = pkg()) = RecordFactory(RecordingContext(pkg, SURVEYOR, DEVICE, "0.1.0"), clock)
}
