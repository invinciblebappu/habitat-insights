package org.habitatinsights.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

data class QcFlag(val ruleId: String, val severity: String, val status: String, val note: String? = null) {
    fun toJson(): JsonObject = buildJsonObject {
        put("rule_id", ruleId)
        put("severity", severity)
        put("status", status)
        note?.let { put("note", it) }
    }
}

data class QcFinding(val ruleId: String, val kind: String, val severity: String, val message: String) {
    val blocks get() = severity == "block"

    /** Kinds that make a record impossible to save, rather than something to acknowledge. */
    val preventsSaving get() = blocks && kind in HARD_KINDS

    fun toFlag(acknowledgedNote: String? = null) = QcFlag(
        ruleId, severity,
        status = if (acknowledgedNote != null) "acknowledged" else "open",
        note = acknowledgedNote,
    )

    companion object {
        val HARD_KINDS = setOf("duplicate_species", "unknown_plant_photos")
    }
}

/**
 * Field quality control. Rules and thresholds come from the protocol; project defaults apply
 * when a rule gives no threshold. Every finding is shown to the surveyor at save time.
 */
class FieldQc(private val pkg: ProjectPackage) {
    private val rules = pkg.protocol.qcRules
    private val defaults = pkg.project.qcDefaults

    fun forEvent(plot: Plot, gps: GpsFix): List<QcFinding> = buildList {
        rules.filter { it.kind == "gps_accuracy" }.forEach { rule ->
            val limit = rule.threshold ?: defaults.maxGpsAccuracyM
            if (gps.accuracyM > limit) add(QcFinding(rule.id, rule.kind, rule.severity,
                "${rule.message} (accuracy ${"%.1f".format(gps.accuracyM)} m, limit ${fmt(limit)} m)"))
        }
        val distance = Geo.distanceM(gps.lat, gps.lon, plot.location.lat, plot.location.lon)
        rules.filter { it.kind == "distance_from_point" }.forEach { rule ->
            val limit = rule.threshold ?: defaults.maxDistanceFromPlotM
            if (distance > limit) add(QcFinding(rule.id, rule.kind, rule.severity,
                "${rule.message} (${"%.1f".format(distance)} m from ${plot.code}, limit ${fmt(limit)} m)"))
        }
    }

    /** speciesInQuadrat: taxon keys (checklist ID or morphospecies code) already recorded in this subunit. */
    fun forSpecies(taxonKey: String, isMorphospecies: Boolean, speciesInQuadrat: Set<String>, photoRoles: Set<String>): List<QcFinding> =
        buildList {
            rules.filter { it.kind == "duplicate_species" }.forEach { rule ->
                if (taxonKey in speciesInQuadrat) add(QcFinding(rule.id, rule.kind, rule.severity, rule.message))
            }
            if (isMorphospecies) {
                val missing = pkg.protocol.unknownPlantPhotos.toSet() - photoRoles
                if (missing.isNotEmpty()) {
                    val rule = rules.firstOrNull { it.kind == "unknown_plant_photos" }
                    add(QcFinding(rule?.id ?: "unknown_photos", "unknown_plant_photos", rule?.severity ?: "block",
                        (rule?.message ?: "Unknown plants need all required photos") +
                            " (missing: ${missing.sorted().joinToString { it.replace('_', ' ') }})"))
                }
            }
        }

    /** Total cover across species in a quadrat, checked against a sum_cover_max rule. */
    fun forQuadratCover(totalCoverPct: Double): List<QcFinding> = rules.filter { it.kind == "sum_cover_max" }.mapNotNull { rule ->
        val limit = rule.threshold ?: return@mapNotNull null
        if (totalCoverPct > limit) QcFinding(rule.id, rule.kind, rule.severity,
            "${rule.message} (total ${fmt(totalCoverPct)}%, limit ${fmt(limit)}%)") else null
    }

    private fun fmt(v: Double) = if (v == Math.floor(v)) v.toLong().toString() else v.toString()
}

/** Checks one value against its protocol field. Returns a problem or null. Mirrors validate.check_value. */
fun checkValue(field: FieldDef, value: kotlinx.serialization.json.JsonElement?): String? {
    if (value == null || value is kotlinx.serialization.json.JsonNull) return null
    val p = value as? JsonPrimitive
    return when (field.type) {
        "number", "integer" -> {
            val d = p?.takeIf { !it.isString }?.content?.toDoubleOrNull() ?: return "must be a number"
            if (p.content == "true" || p.content == "false") return "must be a number"
            when {
                field.type == "integer" && d != Math.floor(d) -> "must be a whole number"
                field.min != null && d < field.min -> "below minimum ${num(field.min)}"
                field.max != null && d > field.max -> "above maximum ${num(field.max)}"
                else -> null
            }
        }
        "choice" -> if (p?.isString == true && field.choices.any { it.value == p.content }) null
        else "'${p?.content}' is not one of ${field.choices.map { it.value }.sorted()}"
        "multi_choice" -> {
            val arr = value as? kotlinx.serialization.json.JsonArray
            val allowed = field.choices.map { it.value }.toSet()
            if (arr != null && arr.all { (it as? JsonPrimitive)?.content in allowed }) null
            else "must be a list drawn from ${allowed.sorted()}"
        }
        "boolean" -> if (p != null && !p.isString && (p.content == "true" || p.content == "false")) null else "must be true or false"
        "text", "date" -> if (p?.isString == true) null else "must be text"
        else -> null
    }
}

private fun num(v: Double) = if (v == Math.floor(v)) v.toLong().toString() else v.toString()
