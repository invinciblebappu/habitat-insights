package org.habitatinsights.field

import android.app.Application
import org.habitatinsights.field.data.FieldDatabase
import org.habitatinsights.field.data.LocationSource
import org.habitatinsights.field.data.PhotoStore
import org.habitatinsights.field.data.Settings
import org.habitatinsights.field.data.SyncWorker

class FieldApp : Application() {
    lateinit var db: FieldDatabase
    lateinit var settings: Settings
    lateinit var location: LocationSource
    lateinit var photos: PhotoStore

    override fun onCreate() {
        super.onCreate()
        db = FieldDatabase(this)
        settings = Settings(this)
        location = LocationSource(this)
        photos = PhotoStore(this)
        SyncWorker.schedule(this)
    }
}
