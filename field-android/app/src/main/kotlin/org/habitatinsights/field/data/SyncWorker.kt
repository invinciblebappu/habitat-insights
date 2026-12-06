package org.habitatinsights.field.data

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import org.habitatinsights.core.HttpServerApi
import org.habitatinsights.core.SyncEngine
import java.util.concurrent.TimeUnit

/** Background sync whenever a network is available. Nothing is removed from the device. */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val settings = Settings(applicationContext)
        if (settings.tokens == null) return Result.success()
        val db = FieldDatabase(applicationContext)
        val engine = SyncEngine(db, HttpServerApi(settings.serverUrl, settings))
        var offline = false
        for (pkg in db.projects()) {
            val report = engine.sync(pkg.project.id)
            offline = offline || report.offline
        }
        if (!offline) settings.lastSync = System.currentTimeMillis()
        return if (offline) Result.retry() else Result.success()
    }

    companion object {
        private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES).setConstraints(online).build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("habitat-sync", ExistingPeriodicWorkPolicy.KEEP, request)
        }

        fun now(context: Context) {
            val request = OneTimeWorkRequestBuilder<SyncWorker>().setConstraints(online).build()
            WorkManager.getInstance(context).enqueueUniqueWork("habitat-sync-now", ExistingWorkPolicy.REPLACE, request)
        }
    }
}
