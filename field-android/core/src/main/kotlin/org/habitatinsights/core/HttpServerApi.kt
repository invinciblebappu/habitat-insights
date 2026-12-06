package org.habitatinsights.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.FormBody
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.RequestBody
import okhttp3.Response
import java.io.ByteArrayInputStream
import java.io.IOException
import java.util.concurrent.TimeUnit
import java.util.zip.ZipInputStream

@Serializable
data class Tokens(@SerialName("access_token") val access: String, @SerialName("refresh_token") val refresh: String)

@Serializable
data class Me(val id: String, val email: String, @SerialName("display_name") val displayName: String)

@Serializable
data class RemoteProject(val id: String, val code: String? = null, val name: String, val role: String,
                         @SerialName("latest_version") val latestVersion: String? = null)

@Serializable
data class DatasetStatus(
    val records: Map<String, Int>,
    @SerialName("plots_planned") val plotsPlanned: Int,
    @SerialName("plots_visited") val plotsVisited: Int,
    @SerialName("photos_expected") val photosExpected: Int,
    @SerialName("photos_received") val photosReceived: Int,
    @SerialName("last_record_at") val lastRecordAt: String? = null,
)

/** Where the app keeps its tokens (encrypted preferences on Android). */
interface TokenStore {
    var tokens: Tokens?
}

class InMemoryTokens(override var tokens: Tokens? = null) : TokenStore

/** HTTP client for the HABITAT Insights server. Refreshes the access token once on a 401. */
class HttpServerApi(
    baseUrl: String,
    private val tokens: TokenStore,
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .writeTimeout(120, TimeUnit.SECONDS)
        .build(),
) : ServerApi {
    private val base: HttpUrl = baseUrl.trimEnd('/').toHttpUrl()
    private val jsonType = "application/json".toMediaType()

    private fun url(path: String) = base.newBuilder().addPathSegments(path.trimStart('/')).build()

    suspend fun login(email: String, password: String): Tokens = withContext(Dispatchers.IO) {
        val body = FormBody.Builder().add("username", email).add("password", password).build()
        client.newCall(Request.Builder().url(url("auth/token")).post(body).build()).execute().use { r ->
            val t = HabitatJson.decodeFromString(Tokens.serializer(), r.bodyOrThrow())
            tokens.tokens = t
            t
        }
    }

    suspend fun me(): Me = HabitatJson.decodeFromString(Me.serializer(), send("GET", "me").text())

    suspend fun registerDevice(deviceId: String, label: String) {
        val body = buildJsonObject { put("device_id", deviceId); put("label", label) }.toString()
        send("POST", "devices", body.toRequestBody(jsonType))
    }

    suspend fun projects(): List<RemoteProject> =
        HabitatJson.decodeFromString(ListSerializer(RemoteProject.serializer()), send("GET", "projects").text())

    suspend fun status(projectId: String): DatasetStatus =
        HabitatJson.decodeFromString(DatasetStatus.serializer(), send("GET", "projects/$projectId/status").text())

    /** Downloads a project package and checks it against the hash the server states. */
    suspend fun downloadPackage(projectId: String, version: String): Pair<ProjectPackage, String> {
        val reply = send("GET", "projects/$projectId/versions/$version/package")
        val actual = Canonical.fileHash(reply.body)
        if (reply.packageHash != null && reply.packageHash != actual) throw IOException("package was damaged in transfer")
        val files = HashMap<String, String>()
        ZipInputStream(ByteArrayInputStream(reply.body)).use { zip ->
            generateSequence { zip.nextEntry }.forEach { files[it.name] = zip.readBytes().toString(Charsets.UTF_8) }
        }
        val projectText = files["project.json"] ?: throw IOException("package has no project.json")
        val project = HabitatJson.parseToJsonElement(projectText).jsonObject
        fun ref(key: String) = files[project.getValue(key).jsonObject.str("file")] ?: throw IOException("package is missing $key")
        return ProjectPackage.parse(projectText, ref("protocol_ref"), ref("checklist_ref")) to actual
    }

    override suspend fun uploadRecords(projectId: String, records: List<JsonObject>): List<RecordOutcome> {
        val body = JsonObject(mapOf("records" to JsonArray(records))).toString().toRequestBody(jsonType)
        val text = send("POST", "projects/$projectId/records", body).text()
        return HabitatJson.parseToJsonElement(text).jsonObject.getValue("results").jsonArray.map {
            val o = it.jsonObject
            RecordOutcome(
                o.strOrNull("record_id"),
                RecordStatus.valueOf(o.str("status").uppercase()),
                o["problems"]?.jsonArray?.map { p -> p.jsonPrimitive.content }.orEmpty(),
            )
        }
    }

    override suspend fun uploadPhoto(projectId: String, photoId: String, bytes: ByteArray, mimeType: String) {
        send("PUT", "projects/$projectId/photos/$photoId", bytes.toRequestBody(mimeType.toMediaType()))
    }

    // ---- plumbing -------------------------------------------------------------------------------

    private class Reply(val body: ByteArray, val packageHash: String?) {
        fun text() = body.toString(Charsets.UTF_8)
    }

    /** Sends an authenticated request; on a 401 refreshes the token once and retries. */
    private suspend fun send(method: String, path: String, body: RequestBody? = null): Reply = withContext(Dispatchers.IO) {
        for (attempt in 0..1) {
            val access = tokens.tokens?.access ?: throw ServerRefused(401, "not signed in")
            val request = Request.Builder().url(url(path)).method(method, body)
                .header("Authorization", "Bearer $access").build()
            client.newCall(request).execute().use { r ->
                if (r.code == 401 && attempt == 0 && refresh()) return@use
                val bytes = r.body?.bytes() ?: ByteArray(0)
                if (!r.isSuccessful) throw refusal(r.code, bytes)
                return@withContext Reply(bytes, r.header("X-Package-Hash"))
            }
        }
        throw ServerRefused(401, "session expired; sign in again")
    }

    private fun refresh(): Boolean {
        val refresh = tokens.tokens?.refresh ?: return false
        val body = buildJsonObject { put("refresh_token", refresh) }.toString().toRequestBody(jsonType)
        client.newCall(Request.Builder().url(url("auth/refresh")).post(body).build()).execute().use { r ->
            if (!r.isSuccessful) return false
            tokens.tokens = HabitatJson.decodeFromString(Tokens.serializer(), r.body!!.string())
            return true
        }
    }

    private fun Response.bodyOrThrow(): String {
        val bytes = body?.bytes() ?: ByteArray(0)
        if (!isSuccessful) throw refusal(code, bytes)
        return bytes.toString(Charsets.UTF_8)
    }

    /** 5xx is treated like a network failure (retry later); 4xx is a refusal to show the surveyor. */
    private fun refusal(code: Int, bytes: ByteArray): Exception {
        val detail = runCatching {
            val d = HabitatJson.parseToJsonElement(bytes.toString(Charsets.UTF_8)).jsonObject["detail"]
            (d as? kotlinx.serialization.json.JsonPrimitive)?.content ?: d.toString()
        }.getOrDefault(bytes.toString(Charsets.UTF_8).take(300))
        return if (code >= 500) IOException("server error $code: $detail") else ServerRefused(code, detail)
    }
}
