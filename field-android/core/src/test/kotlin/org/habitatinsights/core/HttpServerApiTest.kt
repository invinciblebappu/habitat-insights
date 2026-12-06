package org.habitatinsights.core

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class HttpServerApiTest {
    private lateinit var server: MockWebServer
    private val tokens = InMemoryTokens()

    @BeforeTest fun start() { server = MockWebServer().also { it.start() } }
    @AfterTest fun stop() = server.shutdown()

    private fun api() = HttpServerApi(server.url("/").toString(), tokens)

    @Test
    fun `login then upload records`() = runTest {
        server.enqueue(MockResponse().setBody("""{"access_token":"a1","refresh_token":"r1","token_type":"bearer"}"""))
        server.enqueue(MockResponse().setBody("""{"accepted":1,"duplicates":0,"rejected":1,"results":[
            {"record_id":"x","status":"accepted","problems":[]},{"record_id":"y","status":"rejected","problems":["bad"]}]}"""))
        val api = api()
        api.login("a@b.org", "pw")
        val out = api.uploadRecords("p", Fixtures.exampleRecords().take(2))
        assertEquals(listOf(RecordStatus.ACCEPTED, RecordStatus.REJECTED), out.map { it.status })
        assertEquals("username=a%40b.org&password=pw", server.takeRequest().body.readUtf8())
        val upload = server.takeRequest()
        assertEquals("Bearer a1", upload.getHeader("Authorization"))
        assertEquals(2, HabitatJson.parseToJsonElement(upload.body.readUtf8()).jsonObject.getValue("records").jsonArray.size)
    }

    @Test
    fun `expired access token is refreshed once`() = runTest {
        tokens.tokens = Tokens("old", "r1")
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"Invalid or expired token"}"""))
        server.enqueue(MockResponse().setBody("""{"access_token":"new","refresh_token":"r2","token_type":"bearer"}"""))
        server.enqueue(MockResponse().setBody("""{"id":"u","email":"a@b.org","display_name":"A"}"""))
        assertEquals("A", api().me().displayName)
        assertEquals("new", tokens.tokens!!.access)
        server.takeRequest(); server.takeRequest()
        assertEquals("Bearer new", server.takeRequest().getHeader("Authorization"))
    }

    @Test
    fun `refusals and server errors are told apart`() = runTest {
        tokens.tokens = Tokens("a", "r")
        server.enqueue(MockResponse().setResponseCode(403).setBody("""{"detail":"Role 'viewer' cannot collect"}"""))
        val refused = assertFailsWith<ServerRefused> { api().uploadPhoto("p", "ph", ByteArray(3), "image/jpeg") }
        assertEquals("Role 'viewer' cannot collect", refused.message)
        server.enqueue(MockResponse().setResponseCode(503))
        assertFailsWith<IOException> { api().uploadPhoto("p", "ph", ByteArray(3), "image/jpeg") }
    }

    @Test
    fun `package download is checked against its hash`() = runTest {
        tokens.tokens = Tokens("a", "r")
        val zip = ByteArrayOutputStream().also { bytes ->
            ZipOutputStream(bytes).use { z ->
                for ((name, file) in listOf("project.json" to "project.example.json", "protocol.example.json" to "protocol.example.json",
                    "checklist.example.json" to "checklist.example.json")) {
                    z.putNextEntry(ZipEntry(name)); z.write(File(Fixtures.examples, file).readBytes()); z.closeEntry()
                }
            }
        }.toByteArray()
        server.enqueue(MockResponse().setBody(Buffer().write(zip)).setHeader("X-Package-Hash", Canonical.fileHash(zip)))
        val (pkg, hash) = api().downloadPackage("p", "1.0.0")
        assertEquals(3, pkg.project.plots.size)
        assertEquals(Canonical.fileHash(zip), hash)
        server.enqueue(MockResponse().setBody(Buffer().write(zip)).setHeader("X-Package-Hash", "sha256:" + "0".repeat(64)))
        assertFailsWith<IOException> { api().downloadPackage("p", "1.0.0") }
    }
}
