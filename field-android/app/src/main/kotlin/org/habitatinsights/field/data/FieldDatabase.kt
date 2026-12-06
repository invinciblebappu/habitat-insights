package org.habitatinsights.field.data

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.habitatinsights.core.HabitatJson
import org.habitatinsights.core.Outbox
import org.habitatinsights.core.OutboxPhoto
import org.habitatinsights.core.OutboxRecord
import org.habitatinsights.core.ProjectPackage
import java.io.File

/**
 * On-device storage. Field records are append-only here too: SQLite triggers reject any change
 * to a stored record's content and any delete. Only the sync state of a record can change.
 */
class FieldDatabase(private val context: Context) : SQLiteOpenHelper(context, "field.db", null, 1), Outbox {

    override fun onConfigure(db: SQLiteDatabase) {
        db.setForeignKeyConstraintsEnabled(true)
        db.enableWriteAheadLogging()
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """CREATE TABLE projects (
                project_id TEXT NOT NULL, version TEXT NOT NULL, name TEXT NOT NULL, package_hash TEXT NOT NULL,
                project_json TEXT NOT NULL, protocol_json TEXT NOT NULL, checklist_json TEXT NOT NULL,
                downloaded_at INTEGER NOT NULL, PRIMARY KEY (project_id, version))""",
        )
        db.execSQL(
            """CREATE TABLE records (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL UNIQUE, project_id TEXT NOT NULL,
                record_type TEXT NOT NULL, event_id TEXT, json TEXT NOT NULL, created_at INTEGER NOT NULL,
                sync_state TEXT NOT NULL DEFAULT 'pending', problems TEXT)""",
        )
        db.execSQL("CREATE INDEX records_project_state ON records (project_id, sync_state, seq)")
        db.execSQL(
            """CREATE TABLE photos (
                photo_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, record_id TEXT NOT NULL, file_path TEXT NOT NULL,
                file_hash TEXT NOT NULL, mime_type TEXT NOT NULL, upload_state TEXT NOT NULL DEFAULT 'pending', problem TEXT)""",
        )
        db.execSQL(
            """CREATE TRIGGER records_content_immutable BEFORE UPDATE OF record_id, project_id, record_type, event_id, json, created_at
               ON records BEGIN SELECT RAISE(ABORT, 'field records cannot be changed; record a revision'); END""",
        )
        db.execSQL("CREATE TRIGGER records_no_delete BEFORE DELETE ON records BEGIN SELECT RAISE(ABORT, 'field records cannot be deleted'); END")
        db.execSQL("CREATE TRIGGER photos_no_delete BEFORE DELETE ON photos BEGIN SELECT RAISE(ABORT, 'photos cannot be deleted'); END")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // Future schema changes must migrate in place; field data is never dropped.
    }

    // ---- projects -------------------------------------------------------------------------------

    suspend fun saveProject(pkg: ProjectPackage, packageHash: String) = io {
        writableDatabase.insertWithOnConflict("projects", null, ContentValues().apply {
            put("project_id", pkg.project.id)
            put("version", pkg.project.version)
            put("name", pkg.project.name)
            put("package_hash", packageHash)
            put("project_json", pkg.projectJson.toString())
            put("protocol_json", pkg.protocolJson.toString())
            put("checklist_json", pkg.checklistJson.toString())
            put("downloaded_at", System.currentTimeMillis())
        }, SQLiteDatabase.CONFLICT_IGNORE)
    }

    /** The newest downloaded version of each project. */
    suspend fun projects(): List<ProjectPackage> = io {
        readableDatabase.rawQuery(
            "SELECT project_json, protocol_json, checklist_json, version FROM projects ORDER BY name, downloaded_at DESC", null,
        ).use { c ->
            val seen = HashSet<String>()
            buildList {
                while (c.moveToNext()) {
                    val pkg = ProjectPackage.parse(c.getString(0), c.getString(1), c.getString(2))
                    if (seen.add(pkg.project.id)) add(pkg)
                }
            }
        }
    }

    // ---- records --------------------------------------------------------------------------------

    /** Stores a sealed record and the photos it declares, in one transaction. */
    suspend fun addRecord(record: JsonObject, photoFiles: Map<String, File> = emptyMap()) = io {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val id = record.s("record_id")
            db.insertOrThrow("records", null, ContentValues().apply {
                put("record_id", id)
                put("project_id", record.s("project_id"))
                put("record_type", record.s("record_type"))
                record["event_id"]?.let { put("event_id", it.jsonPrimitive.content) }
                put("json", record.toString())
                put("created_at", System.currentTimeMillis())
            })
            record["photos"]?.jsonArray?.forEach { p ->
                val photo = p.jsonObject
                val photoId = photo.s("photo_id")
                val file = photoFiles[photoId] ?: error("no file for photo $photoId")
                db.insertOrThrow("photos", null, ContentValues().apply {
                    put("photo_id", photoId)
                    put("project_id", record.s("project_id"))
                    put("record_id", id)
                    put("file_path", file.absolutePath)
                    put("file_hash", photo.s("file_hash"))
                    put("mime_type", photo.s("mime_type"))
                })
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    suspend fun records(projectId: String): List<JsonObject> = io {
        readableDatabase.rawQuery("SELECT json FROM records WHERE project_id = ? ORDER BY seq", arrayOf(projectId)).use { c ->
            buildList { while (c.moveToNext()) add(HabitatJson.parseToJsonElement(c.getString(0)).jsonObject) }
        }
    }

    data class Counts(val pending: Int, val synced: Int, val rejected: Int, val photosPending: Int, val photosFailed: Int)

    suspend fun counts(projectId: String): Counts = io {
        fun count(sql: String) = readableDatabase.rawQuery(sql, arrayOf(projectId)).use { c -> if (c.moveToFirst()) c.getInt(0) else 0 }
        Counts(
            count("SELECT COUNT(*) FROM records WHERE project_id = ? AND sync_state = 'pending'"),
            count("SELECT COUNT(*) FROM records WHERE project_id = ? AND sync_state = 'synced'"),
            count("SELECT COUNT(*) FROM records WHERE project_id = ? AND sync_state = 'rejected'"),
            count("SELECT COUNT(*) FROM photos WHERE project_id = ? AND upload_state = 'pending'"),
            count("SELECT COUNT(*) FROM photos WHERE project_id = ? AND upload_state = 'failed'"),
        )
    }

    data class Rejection(val recordId: String, val recordType: String, val problems: String)

    suspend fun rejections(projectId: String): List<Rejection> = io {
        readableDatabase.rawQuery(
            "SELECT record_id, record_type, problems FROM records WHERE project_id = ? AND sync_state = 'rejected' ORDER BY seq",
            arrayOf(projectId),
        ).use { c -> buildList { while (c.moveToNext()) add(Rejection(c.getString(0), c.getString(1), c.getString(2) ?: "")) } }
    }

    // ---- Outbox (used by the sync engine) ---------------------------------------------------------

    override suspend fun pendingRecords(projectId: String, limit: Int): List<OutboxRecord> = io {
        readableDatabase.rawQuery(
            "SELECT seq, record_id, json FROM records WHERE project_id = ? AND sync_state = 'pending' ORDER BY seq LIMIT ?",
            arrayOf(projectId, limit.toString()),
        ).use { c ->
            buildList {
                while (c.moveToNext()) {
                    add(OutboxRecord(c.getLong(0), c.getString(1), projectId, HabitatJson.parseToJsonElement(c.getString(2)).jsonObject))
                }
            }
        }
    }

    override suspend fun markSynced(recordIds: List<String>) = io {
        val db = writableDatabase
        db.beginTransaction()
        try {
            recordIds.forEach { db.execSQL("UPDATE records SET sync_state = 'synced', problems = NULL WHERE record_id = ?", arrayOf<Any?>(it)) }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    override suspend fun markRejected(recordId: String, problems: List<String>) = io {
        writableDatabase.execSQL(
            "UPDATE records SET sync_state = 'rejected', problems = ? WHERE record_id = ?",
            arrayOf<Any?>(problems.joinToString("\n"), recordId),
        )
    }

    override suspend fun pendingPhotos(projectId: String): List<OutboxPhoto> = io {
        readableDatabase.rawQuery(
            """SELECT p.photo_id, p.file_hash, p.mime_type FROM photos p JOIN records r ON r.record_id = p.record_id
               WHERE p.project_id = ? AND p.upload_state = 'pending' AND r.sync_state = 'synced'""",
            arrayOf(projectId),
        ).use { c -> buildList { while (c.moveToNext()) add(OutboxPhoto(c.getString(0), projectId, c.getString(1), c.getString(2))) } }
    }

    override suspend fun readPhoto(photoId: String): ByteArray = io {
        val path = readableDatabase.rawQuery("SELECT file_path FROM photos WHERE photo_id = ?", arrayOf(photoId)).use { c ->
            if (c.moveToFirst()) c.getString(0) else error("unknown photo $photoId")
        }
        File(path).readBytes()
    }

    override suspend fun markPhotoUploaded(photoId: String) = io {
        writableDatabase.execSQL("UPDATE photos SET upload_state = 'uploaded', problem = NULL WHERE photo_id = ?", arrayOf<Any?>(photoId))
    }

    override suspend fun markPhotoFailed(photoId: String, problem: String) = io {
        writableDatabase.execSQL("UPDATE photos SET upload_state = 'failed', problem = ? WHERE photo_id = ?", arrayOf<Any?>(problem, photoId))
    }

    private suspend fun <T> io(block: () -> T): T = withContext(Dispatchers.IO) { block() }

    private fun JsonObject.s(key: String) = getValue(key).jsonPrimitive.content
}
