package org.habitatinsights.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** Applies revisions to originals to show current values. Mirrors habitat_contracts.revisions. */
object Revisions {
    val PROTECTED = setOf("/record_id", "/record_type", "/hash", "/project_id", "/recorded_by", "/device_id", "/recorded_at")

    fun effective(records: List<JsonObject>): Map<String, JsonObject> {
        val current = linkedMapOf<String, JsonElement>()
        val rootOf = hashMapOf<String, String>()
        for (rec in records) {
            val id = rec.str("record_id")
            if (rec.str("record_type") != "revision") {
                current[id] = rec
                rootOf[id] = id
                continue
            }
            val root = rootOf[rec.str("revises")] ?: throw IllegalArgumentException("revision $id revises an unknown record")
            rootOf[id] = root
            for (change in rec.getValue("changes").jsonArray) {
                val c = change.jsonObject
                val path = c.str("path")
                require(path !in PROTECTED) { "revision $id may not change $path" }
                current[root] = setPointer(current.getValue(root), path, c.getValue("new"))
            }
        }
        return current.mapValues { it.value.jsonObject }
    }

    /** Returns a copy of doc with the JSON Pointer path set to value (RFC 6901), creating objects as needed. */
    fun setPointer(doc: JsonElement, pointer: String, value: JsonElement): JsonElement {
        require(pointer.startsWith("/")) { "invalid JSON Pointer $pointer" }
        val parts = pointer.substring(1).split("/").map { it.replace("~1", "/").replace("~0", "~") }
        return set(doc, parts, value)
    }

    private fun set(node: JsonElement, parts: List<String>, value: JsonElement): JsonElement {
        if (parts.isEmpty()) return value
        val head = parts.first()
        val rest = parts.drop(1)
        return when (node) {
            is JsonArray -> {
                val list = node.toMutableList()
                if (head == "-") list.add(set(JsonObject(emptyMap()), rest, value))
                else list[head.toInt()] = set(list[head.toInt()], rest, value)
                JsonArray(list)
            }
            is JsonObject -> JsonObject(node + (head to set(node[head] ?: JsonObject(emptyMap()), rest, value)))
            else -> throw IllegalArgumentException("cannot set $head inside a value")
        }
    }
}

internal fun JsonObject.str(key: String): String = getValue(key).jsonPrimitive.content
internal fun JsonObject.strOrNull(key: String): String? = (this[key] as? JsonPrimitive)?.content
