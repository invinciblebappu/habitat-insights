package org.habitatinsights.field.data

import android.annotation.SuppressLint
import android.content.Context
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Looper
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.habitatinsights.core.GpsFix
import java.time.Instant

/** Satellite GPS fixes, no network location: the field may have no signal. */
class LocationSource(context: Context) {
    private val manager = context.getSystemService(Context.LOCATION_SERVICE) as LocationManager
    private val _fix = MutableStateFlow<GpsFix?>(null)
    val fix: StateFlow<GpsFix?> = _fix
    private var running = false

    private val listener = LocationListener { loc: Location ->
        _fix.value = GpsFix(
            lat = loc.latitude,
            lon = loc.longitude,
            accuracyM = if (loc.hasAccuracy()) loc.accuracy.toDouble() else 999.0,
            fixTime = Instant.ofEpochMilli(loc.time),
            altitudeM = if (loc.hasAltitude()) loc.altitude else null,
            provider = "gps",
        )
    }

    /** Caller must hold ACCESS_FINE_LOCATION. */
    @SuppressLint("MissingPermission")
    fun start() {
        if (running || !manager.isProviderEnabled(LocationManager.GPS_PROVIDER)) return
        manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, listener, Looper.getMainLooper())
        running = true
    }

    fun stop() {
        if (running) manager.removeUpdates(listener)
        running = false
    }

    val gpsEnabled get() = manager.isProviderEnabled(LocationManager.GPS_PROVIDER)
}
