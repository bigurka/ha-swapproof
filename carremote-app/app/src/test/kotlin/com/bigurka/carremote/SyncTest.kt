package com.bigurka.carremote

import com.sun.net.httpserver.HttpServer
import java.io.File
import java.net.InetSocketAddress
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncTest {
    private var server: HttpServer? = null

    @After
    fun stop() {
        server?.stop(0)
    }

    private val config = AppConfig(
        server = "",
        orientation = Orientation.AUTO,
        portrait = GridSpec(1, 0),
        landscape = GridSpec(3, 0),
        buttons = listOf(
            ButtonConfig("Cancello casa", "id-cancello", "gate", false, Security.PIN),
            ButtonConfig("Luce", "", "lightbulb", false, Security.NONE),
            ButtonConfig(" Portone ", " id-portone ", "garage", false, Security.TAP),
        ),
        syncId = "sync-1",
    )

    /** Server finto del webhook di sincronizzazione: risponde [reply] e conserva l'ultimo corpo ricevuto. */
    private fun serve(code: Int, reply: String, received: MutableList<String>): String {
        val http = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        http.createContext("/api/webhook/sync-1") { exchange ->
            received += exchange.requestBody.readBytes().toString(Charsets.UTF_8)
            val bytes = reply.toByteArray()
            if (bytes.isEmpty()) {
                exchange.sendResponseHeaders(code, -1)
            } else {
                exchange.sendResponseHeaders(code, bytes.size.toLong())
                exchange.responseBody.use { it.write(bytes) }
            }
            exchange.close()
        }
        http.start()
        server = http
        return "http://127.0.0.1:${http.address.port}"
    }

    @Test
    fun payloadHasNamesAndIdsButNeverTheRest() {
        val (body, sent) = Sync.payload(config, "0.5.0", "2026-11-16T10:00:00Z")
        assertEquals(2, sent)
        val json = JSONObject(body)
        assertEquals("carremote", json.getString("app"))
        assertEquals("0.5.0", json.getString("version"))
        assertEquals("2026-11-16T10:00:00Z", json.getString("sent"))
        val buttons = json.getJSONArray("buttons")
        assertEquals(2, buttons.length())
        assertEquals("Cancello casa", buttons.getJSONObject(0).getString("name"))
        assertEquals("id-cancello", buttons.getJSONObject(0).getString("id"))
        assertEquals("Portone", buttons.getJSONObject(1).getString("name"))
        assertEquals("id-portone", buttons.getJSONObject(1).getString("id"))
        // niente PIN, sicurezza, server, ID di sincronizzazione
        assertFalse(body.contains("pin"))
        assertFalse(body.contains("security"))
        assertFalse(body.contains("sync-1"))
    }

    @Test
    fun ackIsRecognised() {
        assertTrue(Sync.isAck("""{"carremote":"ok","received":2}"""))
        assertFalse(Sync.isAck(""))
        assertFalse(Sync.isAck("ok"))
        assertFalse(Sync.isAck("""{"carremote":"no"}"""))
    }

    @Test
    fun syncDeliversButtonsWhenHaIsWaiting() {
        val received = mutableListOf<String>()
        val url = serve(200, """{"carremote":"ok","received":2}""", received)
        val result = Sync.run(config.copy(server = url), "0.5.0", "2026-11-16T10:00:00Z")
        assertEquals(SyncResult.Done(sent = 2, skipped = 1), result)
        assertEquals(1, received.size)
        assertEquals(2, JSONObject(received[0]).getJSONArray("buttons").length())
    }

    @Test
    fun syncSaysHaIsNotWaitingWhenTheReplyIsEmpty() {
        // HA risponde 200 anche per un webhook non registrato: il corpo vuoto e' l'unico indizio
        val received = mutableListOf<String>()
        val url = serve(200, "", received)
        val result = Sync.run(config.copy(server = url), "0.5.0", "x") as SyncResult.Failed
        assertTrue(result.message.contains("in attesa"))
    }

    @Test
    fun syncReportsServerErrors() {
        val received = mutableListOf<String>()
        val url = serve(404, "", received)
        val result = Sync.run(config.copy(server = url), "0.5.0", "x") as SyncResult.Failed
        assertTrue(result.message.contains("404"))
    }

    @Test
    fun syncNeedsServerIdAndButtons() {
        assertTrue(Sync.run(config, "0.5.0", "x") is SyncResult.Failed) // niente server
        assertTrue(Sync.run(config.copy(server = "http://x", syncId = ""), "0.5.0", "x") is SyncResult.Failed)
        val noIds = config.copy(server = "http://127.0.0.1:9", buttons = listOf(config.buttons[1]))
        val result = Sync.run(noIds, "0.5.0", "x") as SyncResult.Failed
        assertTrue(result.message.contains("Nessun pulsante"))
    }

    @Test
    fun syncIdSurvivesTheConfigCodecAndOldFilesHaveNone() {
        val decoded = ConfigCodec.decode(ConfigCodec.encode(config))
        assertEquals("sync-1", decoded.syncId)
        val old = """{"version":2,"server":"https://ha.example","buttons":[]}"""
        assertEquals("", ConfigCodec.decode(old).syncId)
    }

    @Test
    fun everyPickableIconHasADrawableAndNoDuplicates() {
        val dir = File("src/main/res/drawable")
        assertTrue("cartella icone non trovata: ${dir.absolutePath}", dir.isDirectory)
        for (name in IconNames.pickable) {
            val file = File(dir, "ic_mdi_" + name.replace('-', '_') + ".xml")
            assertTrue("manca ${file.name}", file.isFile)
        }
        assertEquals(IconNames.pickable.size, IconNames.pickable.toSet().size)
        for (wanted in listOf("sofa", "stove", "exit-run", "home-import-outline")) {
            assertTrue(wanted in IconNames.pickable)
        }
    }
}

class SyncLinkTest {
    @Test
    fun readsTheIdAndAnOptionalServer() {
        val onlyId = SyncLink.parse("carremote://sync?id=abc123")
        assertEquals(SyncLink("abc123", null), onlyId)
        val both = SyncLink.parse("  carremote://sync?id=abc123&server=https%3A%2F%2Fha.example.org%2F \n")
        assertEquals(SyncLink("abc123", "https://ha.example.org"), both)
    }

    @Test
    fun decodesPercentEscapesInTheId() {
        assertEquals("a-b_c", SyncLink.parse("carremote://sync?id=a%2Db_c")?.id)
    }

    @Test
    fun rejectsAnythingThatIsNotASyncLink() {
        listOf(
            "",
            "https://ha.example.org/api/webhook/abc",
            "carremote://other?id=abc",
            "carremote://sync",
            "carremote://sync?server=https%3A%2F%2Fha.example.org",
            "carremote://sync?id=",
            "carremote://sync?id=a%20b",
            "carremote://sync?id=" + "x".repeat(301),
            "carremote://sync?id=abc&server=ftp%3A%2F%2Fha",
            "carremote://sync?id=abc&server=https%3A%2F%2Fha%20x",
            "carremote://sync?id=%ZZ",
        ).forEach { assertNull("deve essere rifiutato: $it", SyncLink.parse(it)) }
    }

    @Test
    fun theConfirmationNeverShowsTheWholeId() {
        val text = SyncLink("0123456789abcdef", null).describe()
        assertTrue(text.contains("cdef"))
        assertFalse(text.contains("0123456789"))
        assertTrue(text.contains("invariato"))
    }
}
