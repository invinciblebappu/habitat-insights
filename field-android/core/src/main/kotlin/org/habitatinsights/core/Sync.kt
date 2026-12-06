package org.habitatinsights.core

import kotlinx.serialization.json.JsonObject
import java.io.IOException

/** A record waiting in the device outbox. `seq` is the local creation order. */
data class OutboxRecord(val seq: Long, val recordId: String, val projectId: String, val json: JsonObject)

/** A photo waiting to upload. Uploaded only after the record that declares it reached the server. */
data class OutboxPhoto(val photoId: String, val projectId: String, val fileHash: String, val mimeType: String)

enum class RecordStatus { ACCEPTED, DUPLICATE, REJECTED }

data class RecordOutcome(val recordId: String?, val status: RecordStatus, val problems: List<String>)

/** The device's own storage. Records are never deleted; sync only changes their state. */
interface Outbox {
    suspend fun pendingRecords(projectId: String, limit: Int): List<OutboxRecord>
    suspend fun markSynced(recordIds: List<String>)
    suspend fun markRejected(recordId: String, problems: List<String>)
    suspend fun pendingPhotos(projectId: String): List<OutboxPhoto>
    suspend fun readPhoto(photoId: String): ByteArray
    suspend fun markPhotoUploaded(photoId: String)
    suspend fun markPhotoFailed(photoId: String, problem: String)
}

interface ServerApi {
    /** Throws IOException when the server cannot be reached. */
    suspend fun uploadRecords(projectId: String, records: List<JsonObject>): List<RecordOutcome>
    suspend fun uploadPhoto(projectId: String, photoId: String, bytes: ByteArray, mimeType: String)
}

data class SyncReport(
    val accepted: Int = 0,
    val duplicates: Int = 0,
    val rejected: Int = 0,
    val photosUploaded: Int = 0,
    val photosFailed: Int = 0,
    val offline: Boolean = false,
    val error: String? = null,
) {
    val complete get() = !offline && error == null
}

/**
 * Sends the outbox to the server in creation order, records first and photos after.
 * Stops quietly when the network drops; everything not confirmed stays on the device.
 */
class SyncEngine(private val outbox: Outbox, private val api: ServerApi, private val batchSize: Int = 200) {
    suspend fun sync(projectId: String): SyncReport {
        var report = SyncReport()
        while (true) {
            val batch = outbox.pendingRecords(projectId, batchSize)
            if (batch.isEmpty()) break
            val outcomes = try {
                api.uploadRecords(projectId, batch.map { it.json })
            } catch (e: IOException) {
                return report.copy(offline = true, error = e.message)
            }
            if (outcomes.size != batch.size) {
                return report.copy(error = "server answered ${outcomes.size} results for ${batch.size} records")
            }
            val synced = mutableListOf<String>()
            batch.zip(outcomes).forEach { (rec, outcome) ->
                when (outcome.status) {
                    RecordStatus.ACCEPTED -> { synced += rec.recordId; report = report.copy(accepted = report.accepted + 1) }
                    RecordStatus.DUPLICATE -> { synced += rec.recordId; report = report.copy(duplicates = report.duplicates + 1) }
                    RecordStatus.REJECTED -> {
                        outbox.markRejected(rec.recordId, outcome.problems)
                        report = report.copy(rejected = report.rejected + 1)
                    }
                }
            }
            outbox.markSynced(synced)
            if (batch.size < batchSize) break
        }
        for (photo in outbox.pendingPhotos(projectId)) {
            val bytes = outbox.readPhoto(photo.photoId)
            if (Canonical.fileHash(bytes) != photo.fileHash) {
                outbox.markPhotoFailed(photo.photoId, "photo file on this device no longer matches its record")
                report = report.copy(photosFailed = report.photosFailed + 1)
                continue
            }
            try {
                api.uploadPhoto(projectId, photo.photoId, bytes, photo.mimeType)
                outbox.markPhotoUploaded(photo.photoId)
                report = report.copy(photosUploaded = report.photosUploaded + 1)
            } catch (e: IOException) {
                return report.copy(offline = true, error = e.message)
            } catch (e: ServerRefused) {
                outbox.markPhotoFailed(photo.photoId, e.message ?: "refused")
                report = report.copy(photosFailed = report.photosFailed + 1)
            }
        }
        return report
    }
}

/** The server understood the request and refused it (4xx). Not retried automatically. */
class ServerRefused(val code: Int, message: String) : Exception(message)
