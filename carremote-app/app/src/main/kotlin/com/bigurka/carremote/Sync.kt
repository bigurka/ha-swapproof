package com.bigurka.carremote

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Esito della sincronizzazione con Home Assistant. */
sealed class SyncResult {
    /** [sent] pulsanti consegnati; [skipped] quelli senza ID, lasciati fuori. */
    data class Done(val sent: Int, val skipped: Int) : SyncResult()

    data class Failed(val message: String) : SyncResult()
}

/**
 * Manda a Home Assistant (SwapProof) nomi e ID dei pulsanti, tramite il webhook di sincronizzazione.
 * HA accetta la richiesta solo mentre e' "in attesa" (10 minuti dopo aver premuto Sincronizza in HA) e
 * risponde `{"carremote":"ok", ...}`. Fuori dall'attesa HA risponde 200 ma senza quel corpo: lo si
 * riconosce da li', perche' un webhook non registrato non da' errore.
 */
object Sync {
    const val ACK_KEY = "carremote"
    const val ACK_VALUE = "ok"

    /** Corpo inviato: solo cio' che serve a HA. Il PIN e le altre impostazioni non ci sono mai. */
    fun payload(config: AppConfig, version: String, nowIso: String): Pair<String, Int> {
        val array = JSONArray()
        var skipped = 0
        for (b in config.buttons) {
            val id = b.id.trim()
            if (id.isEmpty()) {
                skipped++
                continue
            }
            array.put(JSONObject().put("name", b.name.trim()).put("id", id).put("icon", b.icon))
        }
        val body = JSONObject()
            .put("app", "carremote")
            .put("version", version)
            .put("sent", nowIso)
            .put("buttons", array)
            .toString()
        return body to (config.buttons.size - skipped)
    }

    /** True se la risposta e' quella di SwapProof in attesa. */
    fun isAck(body: String): Boolean = try {
        JSONObject(body.trim()).optString(ACK_KEY) == ACK_VALUE
    } catch (e: JSONException) {
        false
    }

    fun run(
        config: AppConfig,
        version: String,
        nowIso: String,
        connectTimeoutMs: Int = 4000,
        readTimeoutMs: Int = 8000,
    ): SyncResult {
        val url = UrlBuilder.build(config.server, config.syncId)
            ?: return SyncResult.Failed("Imposta il server e il webhook di sincronizzazione")
        val (body, sent) = payload(config, version, nowIso)
        if (sent == 0) return SyncResult.Failed("Nessun pulsante ha un ID da inviare")
        val reply = Webhook.send(url, body, connectTimeoutMs, readTimeoutMs)
        return when (val result = reply.result) {
            is WebhookResult.Failed -> SyncResult.Failed(result.message)
            WebhookResult.Ok ->
                if (isAck(reply.body)) {
                    SyncResult.Done(sent, config.buttons.size - sent)
                } else {
                    SyncResult.Failed("Home Assistant non e' in attesa: premi prima Sincronizza in HA (10 minuti)")
                }
        }
    }
}
