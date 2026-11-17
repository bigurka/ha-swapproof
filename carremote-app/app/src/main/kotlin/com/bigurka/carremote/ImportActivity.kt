package com.bigurka.carremote

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast

/**
 * Si apre quando si tocca un file di testo ricevuto (Bluetooth, e-mail, file manager) e si sceglie CarRemote:
 * legge la configurazione, chiede conferma e la sostituisce. Se le impostazioni sono protette non importa
 * (lo si fa da dentro le impostazioni, dopo la protezione).
 */
class ImportActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val store = ConfigStore(this)
        if (store.settingsLock != SettingsLock.NONE) {
            show("Le impostazioni sono protette", "Apri CarRemote, entra nelle impostazioni e usa \"Importa da un file\".", null)
            return
        }
        val decoded = try {
            ConfigCodec.decode(readText(intent))
        } catch (e: Exception) {
            show("File non valido", "Il file non contiene una configurazione di CarRemote.", null)
            return
        }
        show(
            "Importare la configurazione?",
            "Server: ${decoded.server.ifEmpty { "(vuoto)" }}\nPulsanti: ${decoded.buttons.size}\n\nSostituisce la configurazione attuale.",
            "Importa",
        ) {
            store.save(decoded)
            Toast.makeText(this, "Configurazione importata", Toast.LENGTH_SHORT).show()
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
        }
    }

    @Suppress("DEPRECATION")
    private fun readText(intent: Intent): String {
        val uri: Uri? = intent.data ?: intent.getParcelableExtra(Intent.EXTRA_STREAM)
        if (uri == null) return intent.getStringExtra(Intent.EXTRA_TEXT) ?: throw IllegalArgumentException("vuoto")
        val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
            ?: throw IllegalArgumentException("illeggibile")
        if (bytes.size > 1_000_000) throw IllegalArgumentException("troppo grande")
        return String(bytes, Charsets.UTF_8).removePrefix("﻿")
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
