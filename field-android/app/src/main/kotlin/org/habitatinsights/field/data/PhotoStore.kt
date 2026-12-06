package org.habitatinsights.field.data

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import org.habitatinsights.core.Canonical
import org.habitatinsights.core.Ids
import java.io.File

/** Photos live in app-private storage and are never edited after they are taken. */
class PhotoStore(private val context: Context) {
    private val dir = File(context.filesDir, "photos").apply { mkdirs() }

    data class Pending(val photoId: String, val file: File, val uri: Uri)

    /** A new empty file and a content URI the camera app can write into. */
    fun newPhoto(): Pending {
        val id = Ids.uuid7()
        val file = File(dir, "$id.jpg")
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.photos", file)
        return Pending(id, file, uri)
    }

    fun hash(file: File): String = Canonical.fileHash(file.readBytes())
}
