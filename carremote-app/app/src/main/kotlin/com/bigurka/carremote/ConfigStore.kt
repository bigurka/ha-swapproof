package com.bigurka.carremote

import android.content.Context

/** Come si protegge l'ingresso nelle impostazioni. */
object SettingsLock {
    const val NONE = "none"
    const val DEVICE = "device" // impronta, volto o PIN del telefono
    const val PIN = "pin" // PIN dell'app
    val all = listOf(NONE, DEVICE, PIN)
}

/** Configurazione e PIN nella memoria privata dell'app (nessun altro programma li legge). */
class ConfigStore(context: Context) {
    private val prefs = context.getSharedPreferences("carremote", Context.MODE_PRIVATE)

    fun load(): AppConfig {
        // "buttons" e' la chiave della v0.1 (indirizzi completi): ConfigCodec la converte.
        val text = prefs.getString(KEY, null) ?: prefs.getString(OLD_KEY, null)
            ?: return ConfigCodec.defaults()
        return try {
            ConfigCodec.decode(text)
        } catch (e: IllegalArgumentException) {
            ConfigCodec.defaults()
        }
    }

    fun save(config: AppConfig) {
        prefs.edit().putString(KEY, ConfigCodec.encode(config)).apply()
    }

    // ----- Protezione per entrare nelle impostazioni (non fa parte della configurazione copiata) -----
    var settingsLock: String
        get() = prefs.getString(LOCK, SettingsLock.NONE) ?: SettingsLock.NONE
        set(value) { prefs.edit().putString(LOCK, value).apply() }

    // ----- PIN dell'app ---------------------------------------------------
    val hasPin: Boolean get() = prefs.contains(PIN_HASH)
    val pinLength: Int get() = prefs.getInt(PIN_LEN, 4)

    fun setPin(pin: String) {
        val salt = PinHasher.newSalt()
        prefs.edit()
            .putString(PIN_SALT, salt)
            .putString(PIN_HASH, PinHasher.hash(pin, salt))
            .putInt(PIN_LEN, pin.length)
            .apply()
    }

    fun clearPin() {
        prefs.edit().remove(PIN_SALT).remove(PIN_HASH).remove(PIN_LEN).apply()
    }

    fun checkPin(pin: String): Boolean {
        val salt = prefs.getString(PIN_SALT, null) ?: return false
        val hash = prefs.getString(PIN_HASH, null) ?: return false
        return PinHasher.verify(pin, salt, hash)
    }

    private companion object {
        const val KEY = "config"
        const val OLD_KEY = "buttons"
        const val LOCK = "settings_lock"
        const val PIN_SALT = "pin_salt"
        const val PIN_HASH = "pin_hash"
        const val PIN_LEN = "pin_len"
    }
}
