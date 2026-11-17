package com.bigurka.carremote

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Come si protegge un pulsante prima di lanciare il webhook. */
object Security {
    const val NONE = "none"
    const val TAP = "tap" // secondo tap su "CONFERMA"
    const val BIOMETRIC = "biometric" // impronta, volto o PIN/schema del telefono
    const val PIN = "pin" // PIN dell'app
    val all = listOf(NONE, TAP, BIOMETRIC, PIN)
}

object Orientation {
    const val AUTO = "auto"
    const val PORTRAIT = "portrait"
    const val LANDSCAPE = "landscape"
    val all = listOf(AUTO, PORTRAIT, LANDSCAPE)
}

/**
 * Un pulsante. [id] e' l'ID del webhook; se inizia con http:// o https:// e' un indirizzo completo
 * (serve per i pulsanti che puntano a un altro server).
 */
data class ButtonConfig(
    val name: String,
    val id: String,
    val icon: String,
    val wide: Boolean,
    val security: String,
)

/** Griglia di un orientamento: colonne (1-4) e righe (0 = automatico, 1-6). */
data class GridSpec(val cols: Int, val rows: Int)

data class AppConfig(
    val server: String,
    val orientation: String,
    val portrait: GridSpec,
    val landscape: GridSpec,
    val buttons: List<ButtonConfig>,
    /** Se falso i riquadri mostrano solo l'icona (piu' grande). */
    val showNames: Boolean = true,
    /** ID del webhook di sincronizzazione di Home Assistant (SwapProof); vuoto = nessuna sincronizzazione. */
    val syncId: String = "",
    /** Mostra l'ingranaggio in alto a destra; se falso si entra nelle impostazioni tenendo premuta la barra in alto. */
    val showSettings: Boolean = true,
    /** Mostra il tasto che chiude l'app (comodo sull'autoradio). */
    val showClose: Boolean = true,
)

object UrlBuilder {
    private const val PATH = "/api/webhook/"

    /** Indirizzo completo del webhook, o null se manca il server o l'ID. */
    fun build(server: String, id: String): String? {
        val cleanId = id.trim()
        if (cleanId.isEmpty()) return null
        if (cleanId.startsWith("http://") || cleanId.startsWith("https://")) return cleanId
        val base = server.trim().trimEnd('/')
        if (base.isEmpty()) return null
        val bare = cleanId.removePrefix("/").removePrefix("api/webhook/").trim('/')
        if (bare.isEmpty()) return null
        return base + PATH + bare
    }

    /** Divide un vecchio indirizzo completo in (server, ID); null se non e' nel formato di HA. */
    fun split(url: String): Pair<String, String>? {
        val at = url.indexOf(PATH)
        if (at <= 0) return null
        val id = url.substring(at + PATH.length).trim('/')
        return if (id.isEmpty()) null else url.substring(0, at) to id
    }
}

object ConfigCodec {
    val defaultPortrait = GridSpec(1, 0)
    val defaultLandscape = GridSpec(3, 0)

    fun defaults(): AppConfig = AppConfig(
        server = "",
        orientation = Orientation.AUTO,
        portrait = defaultPortrait,
        landscape = defaultLandscape,
        buttons = listOf(
            ButtonConfig("Cancello casa", "", "gate", false, Security.TAP),
            ButtonConfig("Portone", "", "garage", false, Security.TAP),
            ButtonConfig("Luce giardino", "", "lightbulb", false, Security.NONE),
        ),
    )

    fun encode(config: AppConfig): String {
        val array = JSONArray()
        for (b in config.buttons) {
            array.put(
                JSONObject()
                    .put("name", b.name)
                    .put("id", b.id)
                    .put("icon", b.icon)
                    .put("wide", b.wide)
                    .put("security", b.security)
            )
        }
        fun grid(g: GridSpec) = JSONObject().put("cols", g.cols).put("rows", g.rows)
        return JSONObject()
            .put("version", 2)
            .put("server", config.server)
            .put("orientation", config.orientation)
            .put("showNames", config.showNames)
            .put("syncId", config.syncId)
            .put("showSettings", config.showSettings)
            .put("showClose", config.showClose)
            .put("portrait", grid(config.portrait))
            .put("landscape", grid(config.landscape))
            .put("buttons", array)
            .toString(2)
    }

    /**
     * Legge la configurazione (versione 2 o la vecchia versione 1 con indirizzi completi).
     * Lancia IllegalArgumentException se il testo non e' valido.
     */
    fun decode(text: String): AppConfig {
        try {
            val root = JSONObject(text.trim())
            val array = root.getJSONArray("buttons")
            var server = root.optString("server", "").trim()
            val buttons = ArrayList<ButtonConfig>()
            for (i in 0 until array.length()) {
                val o = array.getJSONObject(i)
                var id = o.optString("id", "").trim()
                var security = o.optString("security", "")
                if (!o.has("id") && o.has("url")) { // versione 1
                    val url = o.optString("url", "").trim()
                    val parts = UrlBuilder.split(url)
                    if (parts == null) {
                        id = url
                    } else {
                        if (server.isEmpty()) server = parts.first
                        id = if (parts.first == server) parts.second else url
                    }
                    security = if (o.optBoolean("confirm", true)) Security.TAP else Security.NONE
                }
                val name = o.optString("name", "").trim()
                val icon = o.optString("icon", "").ifEmpty { guessIcon(name) }
                buttons += ButtonConfig(
                    name = name,
                    id = id,
                    icon = icon,
                    wide = o.optBoolean("wide", false),
                    security = if (security in Security.all) security else Security.TAP,
                )
            }
            fun grid(key: String, fallback: GridSpec): GridSpec {
                val g = root.optJSONObject(key) ?: return fallback
                return GridSpec(
                    cols = g.optInt("cols", fallback.cols).coerceIn(1, 4),
                    rows = g.optInt("rows", fallback.rows).coerceIn(0, 6),
                )
            }
            val orientation = root.optString("orientation", Orientation.AUTO)
            return AppConfig(
                server = server,
                orientation = if (orientation in Orientation.all) orientation else Orientation.AUTO,
                portrait = grid("portrait", defaultPortrait),
                landscape = grid("landscape", defaultLandscape),
                buttons = buttons,
                showNames = root.optBoolean("showNames", true),
                syncId = root.optString("syncId", "").trim(),
                showSettings = root.optBoolean("showSettings", true),
                showClose = root.optBoolean("showClose", true),
            )
        } catch (e: JSONException) {
            throw IllegalArgumentException("Configurazione non valida", e)
        }
    }

    /** Icona proposta dal nome, per le configurazioni che non ne hanno una. */
    fun guessIcon(name: String): String {
        val n = name.lowercase()
        return when {
            "cancell" in n -> "gate"
            "portone" in n || "garage" in n -> "garage"
            "port" in n -> "door"
            "luce" in n || "lamp" in n -> "lightbulb"
            else -> "power"
        }
    }
}
