package com.bigurka.carremote

import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.widget.AdapterView
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView

/**
 * Impostazioni globali. I pulsanti hanno una schermata a parte ([ButtonActivity]), cosi' nessuna
 * pagina e' lunga da scorrere. Salvataggio automatico quando si esce; barra "Indietro" sempre visibile.
 */
class SettingsActivity : FormActivity() {
    private lateinit var store: ConfigStore
    private lateinit var list: LinearLayout
    private lateinit var serverField: EditText
    private lateinit var orientationSpinner: Spinner
    private lateinit var portraitCols: Spinner
    private lateinit var portraitRows: Spinner
    private lateinit var landscapeCols: Spinner
    private lateinit var landscapeRows: Spinner
    private lateinit var showNamesBox: CheckBox
    private lateinit var syncField: EditText
    private lateinit var showSettingsBox: CheckBox
    private lateinit var showCloseBox: CheckBox
    private lateinit var syncButton: ImageView
    private var dragRow: View? = null
    private var dragGrab = 0f
    private var lastTouchY = 0f
    private var dragAuto: Runnable? = null
    private lateinit var pinStatus: TextView
    private var skipSave = false

    private val orientationLabels = listOf("Automatico", "Verticale", "Orizzontale")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = ConfigStore(this)
        val config = store.load()
        val column = verticalColumn()

        column.addView(text("Impostazioni", 24f, bold = true))

        // ----- Server ---------------------------------------------------
        column.addView(section("Server"))
        serverField = field("https://ha.tuodominio.it", config.server, InputType.TYPE_TEXT_VARIATION_URI)
        column.addView(serverField)
        column.addView(
            text(
                "L'indirizzo con cui raggiungi Home Assistant da fuori casa, senza altro dopo il dominio. " +
                    "L'indirizzo completo di ogni pulsante e' questo + /api/webhook/ID.",
                13f,
                muted = true,
            )
        )

        // ----- Sincronizzazione con Home Assistant -------------------------
        column.addView(section("Sincronizzazione con Home Assistant"))
        syncField = field("ID del webhook di sincronizzazione", config.syncId, InputType.TYPE_TEXT_VARIATION_URI)
        column.addView(syncField)
        syncButton = iconButton("sync", "Sincronizza con Home Assistant") { confirmSync() }
        if (packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            column.addView(
                iconRow(
                    iconButton("qrcode-scan", "Inquadra il QR di Home Assistant (ID di sincronizzazione)") { scanQr() },
                    syncButton,
                )
            )
        } else {
            column.addView(iconRow(syncButton))
        }
        column.addView(
            text(
                "Prima premi Sincronizza sul dispositivo CarRemote di SwapProof in Home Assistant (resta in attesa " +
                    "10 minuti), poi qui. Vengono inviati nome e ID di ogni pulsante, mai il PIN. " +
                    "L'ID di sincronizzazione lo inquadri col tasto del QR (immagine \"QR di sincronizzazione\" " +
                    "nel dispositivo CarRemote) o lo scrivi a mano.",
                13f,
                muted = true,
            )
        )

        // ----- Pulsanti ---------------------------------------------------
        column.addView(section("Pulsanti"))
        column.addView(
            text("Per cambiare l'ordine trascina un pulsante dall'icona a destra (o tienilo premuto).", 13f, muted = true)
        )
        list = LinearLayout(this)
        list.orientation = LinearLayout.VERTICAL
        column.addView(list)
        column.addView(action("plus", "Aggiungi un pulsante") {
            val c = collect()
            store.save(c.copy(buttons = c.buttons + ButtonConfig("", "", "power", false, Security.TAP)))
            openButton(c.buttons.size)
        })

        // ----- Disposizione -----------------------------------------------
        column.addView(section("Disposizione"))
        column.addView(text("Orientamento", 14f, muted = true))
        orientationSpinner = spinner(orientationLabels, Orientation.all.indexOf(config.orientation))
        column.addView(orientationSpinner)
        showNamesBox = CheckBox(this)
        showNamesBox.text = "Mostra i nomi sotto le icone"
        showNamesBox.setTextColor(col(R.color.ink))
        showNamesBox.isChecked = config.showNames
        column.addView(showNamesBox)
        showSettingsBox = CheckBox(this)
        showSettingsBox.text = "Mostra l'ingranaggio in alto"
        showSettingsBox.setTextColor(col(R.color.ink))
        showSettingsBox.isChecked = config.showSettings
        column.addView(showSettingsBox)
        column.addView(
            text("Se lo nascondi, per entrare nelle impostazioni tieni premuta la barra in alto.", 13f, muted = true)
        )
        showCloseBox = CheckBox(this)
        showCloseBox.text = "Mostra il tasto per chiudere l'app"
        showCloseBox.setTextColor(col(R.color.ink))
        showCloseBox.isChecked = config.showClose
        column.addView(showCloseBox)
        column.addView(text("In verticale: colonne e righe", 14f, muted = true))
        val pRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        portraitCols = spinner(colLabels(), config.portrait.cols - 1)
        portraitRows = spinner(rowLabels(), config.portrait.rows)
        pRow.addView(portraitCols, LinearLayout.LayoutParams(0, -2, 1f))
        pRow.addView(portraitRows, LinearLayout.LayoutParams(0, -2, 1f))
        column.addView(pRow)
        column.addView(text("In orizzontale: colonne e righe", 14f, muted = true))
        val lRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        landscapeCols = spinner(colLabels(), config.landscape.cols - 1)
        landscapeRows = spinner(rowLabels(), config.landscape.rows)
        lRow.addView(landscapeCols, LinearLayout.LayoutParams(0, -2, 1f))
        lRow.addView(landscapeRows, LinearLayout.LayoutParams(0, -2, 1f))
        column.addView(lRow)

        // ----- PIN dell'app ---------------------------------------------
        column.addView(section("PIN dell'app"))
        pinStatus = text("", 14f, muted = true)
        column.addView(pinStatus)
        column.addView(
            iconRow(
                iconButton("lock-plus", "Imposta o cambia il PIN") { askNewPin() },
                iconButton("lock-remove", "Rimuovi il PIN") {
                    store.clearPin()
                    if (store.settingsLock == SettingsLock.PIN) store.settingsLock = SettingsLock.NONE
                    refreshPinStatus()
                    recreate()
                },
            )
        )
        column.addView(text("Protezione per entrare nelle impostazioni", 14f, muted = true))
        val lockLabels = listOf("Nessuna", "Impronta, volto o PIN del telefono", "PIN dell'app")
        val lockSpinner = spinner(lockLabels, SettingsLock.all.indexOf(store.settingsLock))
        lockSpinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) {
                val wanted = SettingsLock.all[pos]
                if (wanted == store.settingsLock) return
                when {
                    wanted == SettingsLock.PIN && !store.hasPin -> {
                        toast("Imposta prima il PIN dell'app")
                        lockSpinner.setSelection(SettingsLock.all.indexOf(store.settingsLock))
                    }
                    wanted == SettingsLock.DEVICE && !DeviceAuth.available(this@SettingsActivity) -> {
                        toast("Il dispositivo non ha un blocco schermo o un sensore configurato")
                        lockSpinner.setSelection(SettingsLock.all.indexOf(store.settingsLock))
                    }
                    else -> store.settingsLock = wanted
                }
            }
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
        column.addView(lockSpinner)

        // ----- Esporta / importa ------------------------------------------
        column.addView(section("Configurazione"))
        column.addView(
            iconRow(
                iconButton("export-variant", "Condividi o salva la configurazione in un file") { askExport() },
                iconButton("import", "Importa da un file") {
                    try {
                        startActivityForResult(
                            Intent(Intent.ACTION_OPEN_DOCUMENT)
                                .addCategory(Intent.CATEGORY_OPENABLE)
                                .setType("*/*"),
                            REQ_IMPORT,
                        )
                    } catch (e: ActivityNotFoundException) {
                        toast("Questo dispositivo non ha un selettore file: usa Incolla")
                    }
                },
                iconButton("content-copy", "Copia la configurazione") {
                    val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    clipboard.setPrimaryClip(sensitiveClip("CarRemote", ConfigCodec.encode(collect())))
                    toast("Configurazione copiata (contiene gli ID: non condividerla)")
                },
                iconButton("content-paste", "Incolla la configurazione") {
                    val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val pasted = clipboard.primaryClip?.takeIf { it.itemCount > 0 }
                        ?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
                    try {
                        applyConfig(ConfigCodec.decode(pasted))
                        toast("Configurazione incollata")
                    } catch (e: IllegalArgumentException) {
                        toast("Negli appunti non c'e' una configurazione valida")
                    }
                },
            )
        )
        column.addView(
            text(
                "Il file contiene gli ID dei webhook: cancellalo dopo l'uso. " +
                    "PIN e protezione delle impostazioni non vengono esportati.",
                13f,
                muted = true,
            )
        )

        setContentView(page(column, listOf(action("arrow-left", "Indietro") { finish() })))
        refreshPinStatus()
    }

    override fun onResume() {
        super.onResume()
        renderButtons()
    }

    override fun onPause() {
        if (!skipSave && ::serverField.isInitialized) store.save(collect())
        super.onPause()
    }

    // ------------------------------------------------------------------
    /** Impostazioni globali dalle viste; i pulsanti restano quelli salvati (li modificano le loro schermate). */
    private fun collect(): AppConfig = AppConfig(
        server = serverField.text.toString().trim(),
        orientation = Orientation.all.getOrElse(orientationSpinner.selectedItemPosition) { Orientation.AUTO },
        portrait = GridSpec(portraitCols.selectedItemPosition + 1, portraitRows.selectedItemPosition),
        landscape = GridSpec(landscapeCols.selectedItemPosition + 1, landscapeRows.selectedItemPosition),
        buttons = store.load().buttons,
        showNames = showNamesBox.isChecked,
        syncId = syncField.text.toString().trim(),
        showSettings = showSettingsBox.isChecked,
        showClose = showCloseBox.isChecked,
    )

    // ----- QR di sincronizzazione -----------------------------------------
    private fun scanQr() {
        try {
            startActivityForResult(Intent(this, QrScanActivity::class.java), REQ_SCAN)
        } catch (e: Exception) {
            toast("Non riesco ad aprire la fotocamera")
        }
    }

    private fun onQrScanned(text: String) {
        val link = SyncLink.parse(text)
        if (link == null) {
            toast("Questo QR non e' quello di sincronizzazione di CarRemote")
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Usare questi dati?")
            .setMessage(link.describe())
            .setPositiveButton("Usa") { _, _ ->
                syncField.setText(link.id)
                link.server?.let { serverField.setText(it) }
                toast("Fatto: ora premi Sincronizza in Home Assistant e poi qui")
            }
            .setNegativeButton("Annulla", null)
            .show()
    }

    // ----- Sincronizzazione con Home Assistant ----------------------------
    private fun confirmSync() {
        val config = collect()
        if (UrlBuilder.build(config.server, config.syncId) == null) {
            toast("Imposta il server e l'ID di sincronizzazione")
            return
        }
        store.save(config)
        AlertDialog.Builder(this)
            .setTitle("Sincronizzare con Home Assistant?")
            .setMessage(
                "Invio nome e ID dei pulsanti a Home Assistant. Funziona solo se hai appena premuto " +
                    "Sincronizza in SwapProof (attesa di 10 minuti)."
            )
            .setPositiveButton("Sincronizza") { _, _ -> runSync(config) }
            .setNegativeButton("Annulla", null)
            .show()
    }

    private fun runSync(config: AppConfig) {
        syncButton.isEnabled = false
        val version = try {
            packageManager.getPackageInfo(packageName, 0).versionName.orEmpty()
        } catch (e: Exception) {
            ""
        }
        val now = java.time.Instant.now().toString()
        Thread {
            val result = Sync.run(config, version, now)
            runOnUiThread {
                syncButton.isEnabled = true
                if (isFinishing || isDestroyed) return@runOnUiThread
                toast(
                    when (result) {
                        is SyncResult.Done -> "Sincronizzati ${result.sent} pulsanti" +
                            if (result.skipped > 0) " (${result.skipped} senza ID)" else ""
                        is SyncResult.Failed -> result.message
                    }
                )
            }
        }.start()
    }

    private fun renderButtons() {
        list.removeAllViews()
        val buttons = store.load().buttons
        if (buttons.isEmpty()) list.addView(text("Nessun pulsante.", 14f, muted = true))
        buttons.forEachIndexed { index, b ->
            val row = LinearLayout(this)
            row.orientation = LinearLayout.HORIZONTAL
            row.gravity = Gravity.CENTER_VERTICAL
            row.background = roundedBackground(col(R.color.tile), col(R.color.tile_border), 12)
            row.setPadding(dp(12), dp(8), dp(12), dp(8))
            row.isClickable = true
            row.setOnClickListener { openButton(index) }
            // tenendo premuto l'elenco si riordina; il dito che si muove dopo la pressione trascina la riga
            row.setOnLongClickListener {
                startDrag(row, lastTouchY)
                true
            }
            row.setOnTouchListener { _, e ->
                if (e.actionMasked == MotionEvent.ACTION_DOWN || e.actionMasked == MotionEvent.ACTION_MOVE) {
                    if (dragRow == null) lastTouchY = e.rawY
                }
                if (dragRow === row) dragTouch(e) else false
            }
            val image = ImageView(this)
            image.setImageDrawable(icon(b.icon))
            row.addView(image, LinearLayout.LayoutParams(dp(40), dp(40)))
            val label = text(b.name.ifBlank { "(senza nome)" }, 18f)
            label.setPadding(dp(12), 0, 0, 0)
            row.addView(label, LinearLayout.LayoutParams(0, -2, 1f))
            val missing = UrlBuilder.build(serverField.text.toString(), b.id) == null
            if (missing) row.addView(text("!", 22f, muted = true))
            val handle = ImageView(this)
            handle.setImageDrawable(icon("drag-vertical", col(R.color.muted)))
            handle.scaleType = ImageView.ScaleType.CENTER_INSIDE
            handle.contentDescription = "Trascina per spostare"
            handle.setOnTouchListener { _, e ->
                if (e.actionMasked == MotionEvent.ACTION_DOWN) startDrag(row, e.rawY)
                dragTouch(e)
            }
            row.addView(handle, LinearLayout.LayoutParams(dp(48), dp(48)))
            val p = LinearLayout.LayoutParams(-1, ROW_HEIGHT)
            p.setMargins(0, ROW_GAP, 0, 0)
            list.addView(row, p)
        }
    }

    // ----- Riordino con trascinamento ---------------------------------------
    // Le altre righe si spostano con la sola traslazione: togliere e rimettere la riga trascinata
    // farebbe annullare il gesto ad Android. L'ordine nuovo si applica quando si lascia.
    private val rowSlot get() = ROW_HEIGHT + ROW_GAP

    private fun scrollParent(): ScrollView? {
        var v: android.view.ViewParent? = list.parent
        while (v != null) {
            if (v is ScrollView) return v
            v = v.parent
        }
        return null
    }

    private fun startDrag(row: View, rawY: Float) {
        if (dragRow != null) return
        dragRow = row
        val loc = IntArray(2)
        row.getLocationOnScreen(loc)
        dragGrab = rawY - loc[1]
        lastTouchY = rawY
        row.elevation = dp(8).toFloat()
        row.alpha = 0.92f
        scrollParent()?.requestDisallowInterceptTouchEvent(true)
        row.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        val auto = object : Runnable {
            override fun run() {
                val scroll = scrollParent() ?: return
                val at = IntArray(2)
                scroll.getLocationOnScreen(at)
                val edge = dp(90)
                when {
                    lastTouchY < at[1] + edge -> scroll.scrollBy(0, -dp(10))
                    lastTouchY > at[1] + scroll.height - edge -> scroll.scrollBy(0, dp(10))
                }
                moveDrag(lastTouchY)
                list.postDelayed(this, 16)
            }
        }
        dragAuto = auto
        list.postDelayed(auto, 16)
    }

    /** Gestisce MOVE e UP del dito durante il trascinamento; vero se l'evento e' stato usato. */
    private fun dragTouch(e: MotionEvent): Boolean {
        val row = dragRow ?: return e.actionMasked == MotionEvent.ACTION_DOWN
        when (e.actionMasked) {
            MotionEvent.ACTION_MOVE -> {
                lastTouchY = e.rawY
                moveDrag(e.rawY)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> endDrag(row, e.actionMasked == MotionEvent.ACTION_UP)
        }
        return true
    }

    private fun targetIndex(rawY: Float, count: Int): Int {
        val loc = IntArray(2)
        list.getLocationOnScreen(loc)
        val top = rawY - dragGrab - loc[1] - ROW_GAP
        return Math.round(top / rowSlot).coerceIn(0, count - 1)
    }

    private fun moveDrag(rawY: Float) {
        val row = dragRow ?: return
        val count = list.childCount
        val from = list.indexOfChild(row)
        if (from < 0) return
        val loc = IntArray(2)
        list.getLocationOnScreen(loc)
        val top = rawY - dragGrab - loc[1] - ROW_GAP
        val to = targetIndex(rawY, count)
        row.translationY = top - from * rowSlot
        for (i in 0 until count) {
            if (i == from) continue
            list.getChildAt(i).translationY = when {
                from < to && i in (from + 1)..to -> -rowSlot.toFloat()
                from > to && i in to until from -> rowSlot.toFloat()
                else -> 0f
            }
        }
    }

    private fun endDrag(row: View, drop: Boolean) {
        dragAuto?.let { list.removeCallbacks(it) }
        dragAuto = null
        dragRow = null
        val count = list.childCount
        val from = list.indexOfChild(row)
        val to = if (drop && from >= 0) targetIndex(lastTouchY, count) else from
        for (i in 0 until count) list.getChildAt(i).translationY = 0f
        row.elevation = 0f
        row.alpha = 1f
        if (from >= 0 && to != from) {
            val config = store.load()
            if (from in config.buttons.indices && to in config.buttons.indices) {
                val reordered = config.buttons.toMutableList()
                reordered.add(to, reordered.removeAt(from))
                store.save(config.copy(buttons = reordered))
            }
        }
        renderButtons()
    }

    private fun openButton(index: Int) {
        startActivity(Intent(this, ButtonActivity::class.java).putExtra(ButtonActivity.EXTRA_INDEX, index))
    }

    /** Sostituisce la configurazione e ricrea la schermata (senza che onPause la riscriva con i vecchi valori). */
    private fun applyConfig(config: AppConfig) {
        store.save(config)
        skipSave = true
        recreate()
    }

    // ----- Condivisione e file ------------------------------------------
    /** Un solo pulsante: si sceglie se condividere il file (Bluetooth, app...) o salvarlo sul dispositivo. */
    private fun askExport() {
        AlertDialog.Builder(this)
            .setTitle("Configurazione")
            .setItems(arrayOf("Condividi come file (Bluetooth, app...)", "Salva in un file (.txt)")) { _, which ->
                if (which == 0) shareFile() else saveFile()
            }
            .setNegativeButton("Annulla", null)
            .show()
    }

    private fun saveFile() {
        try {
            startActivityForResult(
                Intent(Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("text/plain")
                    .putExtra(Intent.EXTRA_TITLE, ShareProvider.NAME),
                REQ_EXPORT,
            )
        } catch (e: ActivityNotFoundException) {
            toast("Questo dispositivo non ha un selettore file: usa Copia")
        }
    }

    private fun shareFile() {
        try {
            ShareProvider.file(this).writeText(ConfigCodec.encode(collect()), Charsets.UTF_8)
            val uri = ShareProvider.uri
            val send = Intent(Intent.ACTION_SEND)
                .setType("text/plain")
                .putExtra(Intent.EXTRA_STREAM, uri)
                .putExtra(Intent.EXTRA_SUBJECT, "Configurazione CarRemote")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            send.clipData = ClipData.newRawUri("CarRemote", uri)
            startActivity(Intent.createChooser(send, "Condividi la configurazione (contiene gli ID)"))
        } catch (e: Exception) {
            toast("Non sono riuscito a preparare il file")
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_SCAN) {
            if (resultCode == RESULT_OK) data?.getStringExtra(QrScanActivity.EXTRA_TEXT)?.let { onQrScanned(it) }
            return
        }
        val uri = data?.data
        if (resultCode != RESULT_OK || uri == null) return
        when (requestCode) {
            REQ_EXPORT -> try {
                contentResolver.openOutputStream(uri, "wt")?.use {
                    it.write(ConfigCodec.encode(collect()).toByteArray(Charsets.UTF_8))
                } ?: throw java.io.IOException("nessun flusso")
                toast("File salvato (contiene gli ID: cancellalo dopo l'uso)")
            } catch (e: Exception) {
                toast("Non sono riuscito a salvare il file")
            }
            REQ_IMPORT -> {
                val decoded = try {
                    val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?: throw java.io.IOException("nessun flusso")
                    if (bytes.size > 1_000_000) throw IllegalArgumentException("troppo grande")
                    ConfigCodec.decode(String(bytes, Charsets.UTF_8).removePrefix("﻿"))
                } catch (e: Exception) {
                    toast("Il file non contiene una configurazione valida")
                    return
                }
                AlertDialog.Builder(this)
                    .setTitle("Importare la configurazione?")
                    .setMessage(
                        "Server: ${decoded.server.ifEmpty { "(vuoto)" }}\nPulsanti: ${decoded.buttons.size}\n\n" +
                            "Sostituisce la configurazione attuale."
                    )
                    .setPositiveButton("Importa") { _, _ ->
                        applyConfig(decoded)
                        toast("Configurazione importata")
                    }
                    .setNegativeButton("Annulla", null)
                    .show()
            }
        }
    }

    // ----- PIN dell'app ---------------------------------------------------
    private fun refreshPinStatus() {
        pinStatus.text = if (store.hasPin) {
            "PIN impostato (${store.pinLength} cifre). Si usa con i pulsanti su \"PIN dell'app\"."
        } else {
            "Nessun PIN. Serve solo per i pulsanti su \"PIN dell'app\"."
        }
    }

    private fun askNewPin() {
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), dp(8), dp(20), 0)
        val first = EditText(this)
        first.hint = "Nuovo PIN (4-6 cifre)"
        first.inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
        val second = EditText(this)
        second.hint = "Ripeti il PIN"
        second.inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
        box.addView(first)
        box.addView(second)
        AlertDialog.Builder(this)
            .setTitle("PIN dell'app")
            .setView(box)
            .setPositiveButton("Salva") { _, _ ->
                val a = first.text.toString()
                val b = second.text.toString()
                when {
                    a.length !in 4..6 || !a.all { it.isDigit() } -> toast("Il PIN deve avere da 4 a 6 cifre")
                    a != b -> toast("I due PIN sono diversi")
                    else -> {
                        store.setPin(a)
                        refreshPinStatus()
                        toast("PIN impostato")
                    }
                }
            }
            .setNegativeButton("Annulla", null)
            .show()
    }

    private fun colLabels() = (1..4).map { "$it colonn" + if (it == 1) "a" else "e" }

    private fun rowLabels() = listOf("Righe: automatico") + (1..6).map { "$it righ" + if (it == 1) "a" else "e" }

    private val ROW_HEIGHT get() = dp(60)
    private val ROW_GAP get() = dp(8)

    private companion object {
        const val REQ_EXPORT = 1
        const val REQ_IMPORT = 2
        const val REQ_SCAN = 3
    }
}
