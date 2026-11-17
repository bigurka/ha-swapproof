package com.bigurka.carremote

import java.net.HttpURLConnection
import java.net.URL

/** Esito dell'invio di un webhook. */
sealed class WebhookResult {
    object Ok : WebhookResult()

    /** [retryable]: rete o server in difficolta' (vale la pena riprovare); false per un errore chiaro. */
    data class Failed(val message: String, val retryable: Boolean = false) : WebhookResult()
}

/**
 * Invia un webhook di Home Assistant (POST, corpo `{}`).
 * Un solo tentativo in piu' se la rete o il server falliscono; mai su un errore chiaro (4xx).
 */
object Webhook {
    /** Esito di un invio e testo della risposta (vuoto se non c'e' o se e' fallito). */
    data class Reply(val result: WebhookResult, val body: String = "")

    fun post(
        url: String,
        connectTimeoutMs: Int = 4000,
        readTimeoutMs: Int = 5000,
        retryDelayMs: Long = 600,
    ): WebhookResult = send(url, "{}", connectTimeoutMs, readTimeoutMs, retryDelayMs).result

    /** Come [post] ma con un corpo a scelta, e restituisce anche la risposta (serve alla sincronizzazione). */
    fun send(
        url: String,
        body: String,
        connectTimeoutMs: Int = 4000,
        readTimeoutMs: Int = 5000,
        retryDelayMs: Long = 600,
    ): Reply {
        val first = once(url, body, connectTimeoutMs, readTimeoutMs)
        val firstResult = first.result
        if (firstResult !is WebhookResult.Failed || !firstResult.retryable) return first
        Thread.sleep(retryDelayMs)
        return once(url, body, connectTimeoutMs, readTimeoutMs)
    }

    private fun once(url: String, body: String, connectTimeoutMs: Int, readTimeoutMs: Int): Reply {
        val target = try {
            URL(url)
        } catch (e: Exception) {
            return Reply(WebhookResult.Failed("Indirizzo non valido"))
        }
        if (target.protocol != "http" && target.protocol != "https") {
            return Reply(WebhookResult.Failed("L'indirizzo deve iniziare con http:// o https://"))
        }
        var connection: HttpURLConnection? = null
        return try {
            connection = (target.openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = connectTimeoutMs
                readTimeout = readTimeoutMs
                instanceFollowRedirects = false
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
            }
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            when (val code = connection.responseCode) {
                in 200..299 -> {
                    val text = try {
                        connection.inputStream.use { it.readBytes() }.take(100_000).toByteArray()
                            .toString(Charsets.UTF_8)
                    } catch (e: java.io.IOException) {
                        ""
                    }
                    Reply(WebhookResult.Ok, text)
                }
                in 300..399 ->
                    Reply(WebhookResult.Failed("Reindirizzamento ($code): prova con https://"))
                in 400..499 -> Reply(WebhookResult.Failed("Rifiutato dal server ($code): controlla l'indirizzo"))
                else -> Reply(WebhookResult.Failed("Errore del server ($code)", retryable = true))
            }
        } catch (e: java.net.SocketTimeoutException) {
            Reply(WebhookResult.Failed("Nessuna risposta: controlla la connessione", retryable = true))
        } catch (e: java.io.IOException) {
            Reply(WebhookResult.Failed("Server non raggiungibile: controlla la connessione", retryable = true))
        } catch (e: Exception) {
            Reply(WebhookResult.Failed("Errore: ${e.javaClass.simpleName}"))
        } finally {
            connection?.disconnect()
        }
    }
}
