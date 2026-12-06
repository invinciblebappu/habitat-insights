package org.habitatinsights.field.data

import android.content.Context
import org.habitatinsights.core.Ids
import org.habitatinsights.core.TokenStore
import org.habitatinsights.core.Tokens

/** App settings in private preferences. Tokens stay on the device; the password is never stored. */
class Settings(context: Context) : TokenStore {
    private val prefs = context.getSharedPreferences("habitat", Context.MODE_PRIVATE)

    /** Generated once per installation and registered with the server. */
    val deviceId: String = prefs.getString("device_id", null) ?: Ids.uuid7().also { prefs.edit().putString("device_id", it).apply() }

    var serverUrl: String
        get() = prefs.getString("server_url", "http://192.168.1.20:8000")!!
        set(v) = prefs.edit().putString("server_url", v.trim().trimEnd('/')).apply()

    var userId: String?
        get() = prefs.getString("user_id", null)
        set(v) = prefs.edit().putString("user_id", v).apply()

    var displayName: String?
        get() = prefs.getString("display_name", null)
        set(v) = prefs.edit().putString("display_name", v).apply()

    var lastSync: Long
        get() = prefs.getLong("last_sync", 0)
        set(v) = prefs.edit().putLong("last_sync", v).apply()

    override var tokens: Tokens?
        get() {
            val a = prefs.getString("access", null) ?: return null
            val r = prefs.getString("refresh", null) ?: return null
            return Tokens(a, r)
        }
        set(v) = prefs.edit().putString("access", v?.access).putString("refresh", v?.refresh).apply()

    fun signOut() {
        tokens = null
        userId = null
        displayName = null
    }
}
