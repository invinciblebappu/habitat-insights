package org.habitatinsights.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/** Lenient reader: typed views keep only what the app needs; records themselves stay as raw JSON. */
val HabitatJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    encodeDefaults = true
}

@Serializable
data class Choice(
    val value: String,
    val label: String,
    val lower: Double? = null,
    val upper: Double? = null,
    val midpoint: Double? = null,
)

@Serializable
data class FieldDef(
    @SerialName("field_id") val id: String,
    val label: String,
    val level: String, // "event" or "species"
    val type: String,
    val required: Boolean,
    val help: String? = null,
    val unit: String? = null,
    val min: Double? = null,
    val max: Double? = null,
    val choices: List<Choice> = emptyList(),
    @SerialName("applies_to_groups") val appliesToGroups: List<String> = emptyList(),
    val method: String? = null,
    @SerialName("analysis_role") val analysisRole: String? = null,
)

@Serializable
data class QcRule(
    @SerialName("rule_id") val id: String,
    val kind: String,
    val severity: String, // "warn" or "block"
    val message: String,
    @SerialName("field_id") val fieldId: String? = null,
    val threshold: Double? = null,
)

@Serializable
data class Subunit(
    @SerialName("subunit_id") val id: String,
    val label: String? = null,
    @SerialName("area_m2") val areaM2: Double,
    @SerialName("target_groups") val targetGroups: List<String>,
)

@Serializable
data class SamplingUnit(val shape: String, val subunits: List<Subunit>)

@Serializable
data class Protocol(
    @SerialName("protocol_id") val id: String,
    @SerialName("protocol_version") val version: String,
    val name: String,
    val method: String,
    @SerialName("sampling_unit") val samplingUnit: SamplingUnit,
    @SerialName("target_groups") val targetGroups: List<String>,
    val fields: List<FieldDef>,
    @SerialName("qc_rules") val qcRules: List<QcRule> = emptyList(),
    @SerialName("unknown_plant_photos") val unknownPlantPhotos: List<String> =
        listOf("habitat", "whole_plant", "inflorescence", "leaf", "stem_leaf_joint"),
) {
    val eventFields get() = fields.filter { it.level == "event" }
    fun speciesFieldsFor(groups: List<String>) = fields.filter {
        it.level == "species" && (it.appliesToGroups.isEmpty() || it.appliesToGroups.any(groups::contains))
    }
}

@Serializable
data class Synonym(val name: String, val authority: String? = null)

@Serializable
data class VernacularName(val name: String, val language: String)

@Serializable
data class Taxon(
    @SerialName("taxon_id") val id: String,
    @SerialName("scientific_name") val scientificName: String,
    val authority: String? = null,
    val rank: String,
    val family: String,
    val groups: List<String>,
    val synonyms: List<Synonym> = emptyList(),
    @SerialName("vernacular_names") val vernacularNames: List<VernacularName> = emptyList(),
    @SerialName("powo_id") val powoId: String? = null,
)

@Serializable
data class Checklist(
    @SerialName("checklist_id") val id: String,
    @SerialName("checklist_version") val version: String,
    val name: String,
    val taxa: List<Taxon>,
)

@Serializable
data class GeoPoint(val type: String = "Point", val coordinates: List<Double>) {
    val lon get() = coordinates[0]
    val lat get() = coordinates[1]
}

@Serializable
data class Plot(
    @SerialName("plot_id") val id: String,
    @SerialName("plot_code") val code: String,
    @SerialName("stratum_id") val stratumId: String? = null,
    val location: GeoPoint,
    val status: String,
)

@Serializable
data class QcDefaults(
    @SerialName("max_gps_accuracy_m") val maxGpsAccuracyM: Double = 10.0,
    @SerialName("max_distance_from_plot_m") val maxDistanceFromPlotM: Double = 15.0,
)

@Serializable
data class Project(
    @SerialName("project_id") val id: String,
    @SerialName("project_version") val version: String,
    val code: String? = null,
    val name: String,
    val plots: List<Plot>,
    @SerialName("qc_defaults") val qcDefaults: QcDefaults = QcDefaults(),
)

/** A downloaded project package: raw JSON (kept exactly as published) plus typed views. */
class ProjectPackage(val projectJson: JsonObject, val protocolJson: JsonObject, val checklistJson: JsonObject) {
    val project: Project = HabitatJson.decodeFromJsonElement(Project.serializer(), projectJson)
    val protocol: Protocol = HabitatJson.decodeFromJsonElement(Protocol.serializer(), protocolJson)
    val checklist: Checklist = HabitatJson.decodeFromJsonElement(Checklist.serializer(), checklistJson)

    val taxaById: Map<String, Taxon> = checklist.taxa.associateBy { it.id }
    fun plot(id: String): Plot? = project.plots.firstOrNull { it.id == id }

    companion object {
        fun parse(project: String, protocol: String, checklist: String) = ProjectPackage(
            HabitatJson.parseToJsonElement(project) as JsonObject,
            HabitatJson.parseToJsonElement(protocol) as JsonObject,
            HabitatJson.parseToJsonElement(checklist) as JsonObject,
        )
    }
}

fun JsonElement.asObject(): JsonObject = this as JsonObject
