package com.bigurka.carremote

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.util.concurrent.atomic.AtomicInteger
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CarRemoteTest {
    private var server: HttpServer? = null

    @After
    fun stop() {
        server?.stop(0)
    }

    /** Server finto: risponde con i codici indicati, uno per richiesta (l'ultimo si ripete). */
    private fun serve(vararg codes: Int): Pair<String, AtomicInteger> {
        val calls = AtomicInteger()
        val http = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        http.createContext("/api/webhook/abc") { exchange ->
            val body = exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            assertEquals("POST", exchange.requestMethod)
            assertEquals("{}", body)
            val n = calls.getAndIncrement()
            val code = codes[minOf(n, codes.size - 1)]
            exchange.sendResponseHeaders(code, -1)
            exchange.close()
        }
        http.start()
        server = http
        return "http://127.0.0.1:${http.address.port}/api/webhook/abc" to calls
    }

    @Test
    fun okOnTwoHundred() {
        val (url, calls) = serve(200)
        assertEquals(WebhookResult.Ok, Webhook.post(url, retryDelayMs = 0))
        assertEquals(1, calls.get())
    }

    @Test
    fun serverErrorIsRetriedOnceAndCanSucceed() {
        val (url, calls) = serve(503, 200)
        assertEquals(WebhookResult.Ok, Webhook.post(url, retryDelayMs = 0))
        assertEquals(2, calls.get())
    }

    @Test
    fun serverErrorTwiceFailsAfterTwoCalls() {
        val (url, calls) = serve(500)
        val result = Webhook.post(url, retryDelayMs = 0)
        assertTrue(result is WebhookResult.Failed)
        assertEquals(2, calls.get())
    }

    @Test
    fun clearRefusalIsNotRetried() {
        val (url, calls) = serve(404)
        val result = Webhook.post(url, retryDelayMs = 0) as WebhookResult.Failed
        assertEquals(1, calls.get())
        assertTrue(result.message.contains("404"))
    }

    @Test
    fun redirectSuggestsHttps() {
        val (url, calls) = serve(301)
        val result = Webhook.post(url, retryDelayMs = 0) as WebhookResult.Failed
        assertEquals(1, calls.get())
        assertTrue(result.message.contains("https"))
    }

    @Test
    fun unreachableServerIsRetriedThenFails() {
        val result = Webhook.post("http://127.0.0.1:9/api/webhook/abc", connectTimeoutMs = 500, retryDelayMs = 0)
        assertTrue(result is WebhookResult.Failed && result.retryable)
    }

    @Test
    fun badAddressesAreRejectedWithoutRetry() {
        assertTrue(Webhook.post("non un indirizzo") is WebhookResult.Failed)
        val ftp = Webhook.post("ftp://host/x") as WebhookResult.Failed
        assertTrue(ftp.message.contains("http"))
    }

    @Test
    fun configRoundTrip() {
        val config = AppConfig(
            server = "https://ha.example",
            orientation = Orientation.LANDSCAPE,
            portrait = GridSpec(2, 3),
            landscape = GridSpec(4, 0),
            showNames = false,
            buttons = listOf(
                ButtonConfig("Cancello", "abc", "gate", true, Security.BIOMETRIC),
                ButtonConfig("Luce", "http://192.168.1.2/api/webhook/y", "lightbulb", false, Security.NONE),
            ),
        )
        assertEquals(config, ConfigCodec.decode(ConfigCodec.encode(config)))
        assertTrue(ConfigCodec.decode("""{"buttons":[]}""").showNames) // di default i nomi si vedono
    }

    @Test
    fun headerButtonsRoundTripAndDefaultToVisible() {
        val hidden = ConfigCodec.defaults().copy(showSettings = false, showClose = false)
        val back = ConfigCodec.decode(ConfigCodec.encode(hidden))
        assertEquals(false, back.showSettings)
        assertEquals(false, back.showClose)
        // una configurazione vecchia (senza i due campi) li mostra: non si resta senza ingranaggio
        val old = ConfigCodec.decode("""{"buttons":[]}""")
        assertTrue(old.showSettings)
        assertTrue(old.showClose)
    }

    @Test
    fun version1ConfigIsMigrated() {
        val v1 = """{"buttons":[
            {"name":"Cancello casa","url":"https://ha.example/api/webhook/id1","confirm":true,"color":"green"},
            {"name":"Portone","url":"http://192.168.188.254:8123/api/webhook/id2","confirm":false,"color":"blue"},
            {"name":"Altro","url":"non un indirizzo di HA","confirm":true,"color":"gray"}]}"""
        val config = ConfigCodec.decode(v1)
        assertEquals("https://ha.example", config.server)
        assertEquals(ButtonConfig("Cancello casa", "id1", "gate", false, Security.TAP), config.buttons[0])
        // Un altro server resta come indirizzo completo, cosi' continua a funzionare
        assertEquals("http://192.168.188.254:8123/api/webhook/id2", config.buttons[1].id)
        assertEquals(Security.NONE, config.buttons[1].security)
        assertEquals("non un indirizzo di HA", config.buttons[2].id)
        assertEquals(
            "http://192.168.188.254:8123/api/webhook/id2",
            UrlBuilder.build(config.server, config.buttons[1].id),
        )
    }

    @Test
    fun decodeFillsGapsAndRejectsGarbage() {
        val config = ConfigCodec.decode(
            """{"orientation":"sideways","portrait":{"cols":9,"rows":-3},"buttons":[{"name":" Portone ","security":"x"}]}"""
        )
        assertEquals(Orientation.AUTO, config.orientation)
        assertEquals(GridSpec(4, 0), config.portrait)
        assertEquals(ButtonConfig("Portone", "", "garage", false, Security.TAP), config.buttons[0])
        var failed = false
        try {
            ConfigCodec.decode("questo non e' json")
        } catch (e: IllegalArgumentException) {
            failed = true
        }
        assertTrue(failed)
    }

    @Test
    fun urlBuilderComposesAndCleansTheAddress() {
        assertEquals("https://ha.example/api/webhook/abc", UrlBuilder.build("https://ha.example/", "abc"))
        assertEquals("https://ha.example/api/webhook/abc", UrlBuilder.build(" https://ha.example ", "/api/webhook/abc"))
        assertEquals("https://x.y/api/webhook/z", UrlBuilder.build("", "https://x.y/api/webhook/z"))
        assertNull(UrlBuilder.build("", "abc"))
        assertNull(UrlBuilder.build("https://ha.example", "  "))
        assertEquals("https://h" to "id", UrlBuilder.split("https://h/api/webhook/id"))
        assertNull(UrlBuilder.split("https://h/altro"))
    }

    @Test
    fun gridPlannerFillsRowsAndMovesWideButtonsDown() {
        val plain = GridPlanner.plan(listOf(false, false, false), 2)
        assertEquals(listOf(listOf(0, 1), listOf(2)), plain.map { row -> row.map { it.index } })
        val wide = GridPlanner.plan(listOf(false, true, false), 2)
        // Il largo non entra accanto al primo: va alla riga dopo; il terzo segue
        assertEquals(listOf(listOf(0), listOf(1), listOf(2)), wide.map { row -> row.map { it.index } })
        assertEquals(2, wide[1][0].span)
        // Con una colonna sola un pulsante largo e' normale
        assertEquals(1, GridPlanner.plan(listOf(true), 1)[0][0].span)
        assertTrue(GridPlanner.plan(emptyList(), 3).isEmpty())
    }

    @Test
    fun pinIsHashedNotStored() {
        val salt = PinHasher.newSalt()
        val hash = PinHasher.hash("1234", salt)
        assertTrue(PinHasher.verify("1234", salt, hash))
        assertTrue(!PinHasher.verify("1235", salt, hash))
        assertEquals(64, hash.length)
        assertTrue(PinHasher.hash("1234", salt) != PinHasher.hash("1234", PinHasher.newSalt()))
    }

    @Test
    fun generatedIdIs64HexCharsAndDifferentEachTime() {
        val a = PinHasher.randomHex(32)
        val b = PinHasher.randomHex(32)
        assertEquals(64, a.length)
        assertTrue(a.all { it in '0'..'9' || it in 'a'..'f' })
        assertTrue(a != b)
    }

    @Test
    fun defaultsAreThreeButtonsAndGatesAskForConfirmation() {
        val d = ConfigCodec.defaults()
        assertEquals(3, d.buttons.size)
        assertEquals(listOf(Security.TAP, Security.TAP, Security.NONE), d.buttons.map { it.security })
    }
}
