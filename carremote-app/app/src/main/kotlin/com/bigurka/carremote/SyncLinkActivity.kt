package com.bigurka.carremote

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.widget.Toast

/**
 * Si apre quando la fotocamera del telefono inquadra il QR di Home Assistant (link carremote://sync?...).
 * Chiede conferma e salva ID di sincronizzazione (e server, se presente). Se le impostazioni sono protette
 * non salva: il QR si inquadra da dentro le impostazioni, dopo la protezione.
 */
class SyncLinkActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val store = ConfigStore(this)
        val link = SyncLink.parse(intent?.dataString.orEmpty())
        when {
            store.settingsLock != SettingsLock.NONE ->
                show("Le impostazioni sono protette", "Apri CarRemote, entra nelle impostazioni e usa il tasto del QR.", null)
            link == null ->
                show("QR non valido", "Non e' il QR di sincronizzazione di CarRemote.", null)
            else -> show("Usare questi dati?", link.describe(), "Salva") {
                val config = store.load()
                store.save(config.copy(syncId = link.id, server = link.server ?: config.server))
                Toast.makeText(this, "Salvato: in HA premi Sincronizza, poi nelle impostazioni dell'app", Toast.LENGTH_LONG)
                    .show()
            }
        }
    }

    private fun show(title: String, message: String, positive: String?, onPositive: () -> Unit = {}) {
        val builder = AlertDialog.Builder(this).setTitle(title).setMessage(message)
            .setOnDismissListener { finish() }
        if (positive != null) {
            builder.setPositiveButton(positive) { _, _ -> onPositive() }
            builder.setNegativeButton("Annulla", null)
        } else {
            builder.setPositiveButton("Chiudi", null)
        }
        builder.show()
    }
}
