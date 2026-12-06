package org.habitatinsights.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject

/**
 * Device-side copy of the server's record rules (habitat_contracts.validate.RecordChecker), so a
 * surveyor learns about a problem in the field instead of after sync. Records are checked in the
 * order they were made; a valid record is remembered for later checks.
 */
class RecordChecker(private val pkg: ProjectPackage) {
    private val fields = pkg.protocol.fields.associateBy { it.id }
    private val subunits = pkg.protocol.samplingUnit.subunits.map { it.id }.toSet()
    private val plotIds = pkg.project.plots.map { it.id }.toSet()
    private val seen = hashSetOf<String>()
    private val events = hashSetOf<String>()
    private val speciesKeys = hashSetOf<Triple<String, String, String>>()

    fun remember(rec: JsonObject) {
        seen += rec.str("record_id")
        when (rec.str("record_type")) {
            "survey_event" -> events += rec.str("event_id")
            "species_observation" -> speciesKeys += key(rec)
        }
    }

    fun speciesIn(eventId: String, subunitId: String): Set<String> =
        speciesKeys.filter { it.first == eventId && it.second == subunitId }.map { it.third }.toSet()

    private fun key(rec: JsonObject): Triple<String, String, String> {
        val taxon = rec.getValue("taxon").jsonObject
        return Triple(rec.str("event_id"), rec.str("subunit_id"), taxon.strOrNull("checklist_taxon_id") ?: taxon.str("morphospecies"))
    }

    fun check(rec: JsonObject): List<String> {
        val out = mutableListOf<String>()
        if (Canonical.recordHash(rec) != rec.strOrNull("hash")) out += "hash does not match record content (record was altered)"
        val id = rec.str("record_id")
        if (id in seen) out += "record_id $id appears twice"
        if (rec.str("project_id") != pkg.project.id) out += "project_id does not match the project"
        if (rec.str("protocol_version") != pkg.protocol.version) {
            out += "recorded with protocol ${rec.str("protocol_version")}, project uses ${pkg.protocol.version}"
        }
        when (rec.str("record_type")) {
            "survey_event" -> {
                if (rec.str("event_id") != id) out += "event_id must equal record_id on a survey_event"
                if (rec.str("plot_id") !in plotIds) out += "plot_id ${rec.str("plot_id")} is not in the project"
                out += values(rec.getValue("values").jsonObject, "event")
            }
            "species_observation" -> {
                if (rec.str("event_id") !in events) out += "event ${rec.str("event_id")} has not been recorded before this observation"
                if (rec.str("subunit_id") !in subunits) out += "subunit '${rec.str("subunit_id")}' is not in the protocol"
                val taxon = rec.getValue("taxon").jsonObject
                taxon.strOrNull("checklist_taxon_id")?.let { if (it !in pkg.taxaById) out += "taxon '$it' is not in the checklist" }
                taxon.strOrNull("morphospecies")?.let { code ->
                    val roles = rec["photos"]?.jsonArray?.map { it.jsonObject.str("role") }?.toSet().orEmpty()
                    val missing = pkg.protocol.unknownPlantPhotos.toSet() - roles
                    if (missing.isNotEmpty()) out += "unknown plant $code is missing photos: ${missing.sorted()}"
                }
                val k = key(rec)
                if (k in speciesKeys) out += "${k.third} is recorded twice in the same quadrat"
                out += values(rec.getValue("values").jsonObject, "species")
            }
            "revision" -> if (rec.str("revises") !in seen) out += "revises unknown or later record ${rec.str("revises")}"
            else -> out += "unknown record_type"
        }
        if (out.isEmpty()) remember(rec)
        return out
    }

    private fun values(values: JsonObject, level: String): List<String> {
        val levelFields = fields.filterValues { it.level == level }
        val out = mutableListOf<String>()
        for ((fid, v) in values) {
            val def = levelFields[fid]
            if (def == null) out += "value '$fid' is not a $level-level field in the protocol"
            else checkValue(def, v)?.let { out += "'$fid' $it" }
        }
        for ((fid, def) in levelFields) {
            val v = values[fid]
            if (def.required && (v == null || v is kotlinx.serialization.json.JsonNull)) out += "required field '$fid' is missing"
        }
        return out
    }
}
