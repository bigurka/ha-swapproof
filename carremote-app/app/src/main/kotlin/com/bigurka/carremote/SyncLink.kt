package com.bigurka.carremote

import java.net.URLDecoder

/**
 * Contenuto del QR di Home Assistant (SwapProof, dispositivo CarRemote):
 * `carremote://sync?id=<ID di sincronizzazione>&server=<indirizzo esterno di HA, facoltativo>`.
 * Si inquadra dall'app (Impostazioni) oppure con la fotocamera del telefono, che apre il link.
 */
data class SyncLink(val id: String, val server: String?) {
    /** Descrizione per la conferma: l'ID non si mostra per intero. */
    fun describe(): String =
        "ID di sincronizzazione: ...${id.takeLast(4)}\n" + (server?.let { "Server: $it" } ?: "Server: invariato")

    companion object {
        private const val PREFIX = "carremote://sync?"

        /** Legge il testo del QR; null se non e' un link di sincronizzazione valido. */
        fun parse(text: String): SyncLink? {
            val raw = text.trim()
            if (!raw.startsWith(PREFIX, ignoreCase = true)) return null
            val params = HashMap<String, String>()
            for (pair in raw.substring(PREFIX.length).split('&')) {
                val at = pair.indexOf('=')
                if (at <= 0) continue
                val key = pair.substring(0, at)
                val value = try {
                    URLDecoder.decode(pair.substring(at + 1), "UTF-8")
                } catch (e: IllegalArgumentException) {
                    return null
                }
                params.putIfAbsent(key, value)
            }
            val id = params["id"]?.trim().orEmpty()
            if (id.isEmpty() || id.length > 300 || id.any { it.isWhitespace() }) return null
            val server = params["server"]?.trim()?.trimEnd('/')
            if (server != null && server.isNotEmpty()) {
                val http = server.startsWith("http://") || server.startsWith("https://")
                if (!http || server.length > 300 || server.any { it.isWhitespace() }) return null
            }
            return SyncLink(id, server?.takeIf { it.isNotEmpty() })
        }
    }
}
