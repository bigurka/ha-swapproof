package com.bigurka.carremote

import android.app.Activity
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Schermata unica: pochi pulsanti (icona e nome) in una griglia a righe e colonne. Per cancelli e
 * portoni una conferma prima di inviare (secondo tap, impronta/volto/PIN del telefono o PIN dell'app).
 */
class MainActivity : Activity() {
    private lateinit var store: ConfigStore
    private lateinit var config: AppConfig
    private lateinit var header: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var grid: LinearLayout
    private lateinit var overlay: FrameLayout
    private lateinit var messageBox: LinearLayout
    private lateinit var overlayTitle: TextView
    private lateinit var overlayPrimary: TextView
    private lateinit var overlaySecondary: TextView
    private lateinit var pinBox: LinearLayout
    private lateinit var pinTitle: TextView
    private lateinit var pinDots: TextView
    private lateinit var pinInfo: TextView
    private val handler = Handler(Looper.getMainLooper())
    private val executor: ExecutorService = Executors.newSingleThreadExecutor()
    private var sending = false
    private var overlayShownAt = 0L
    private var autoHide: Runnable? = null

    // PIN dell'app
    private val pinEntered = StringBuilder()
    private var pinFailures = 0
    private var pinLockedUntil = 0L
    private var pinSuccess: (() -> Unit)? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        store = ConfigStore(this)
        config = store.load()
        setContentView(buildContent())
    }

    override fun onResume() {
        super.onResume()
        config = store.load()
        requestedOrientation = when (config.orientation) {
            Orientation.PORTRAIT -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
            Orientation.LANDSCAPE -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            else -> ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
        refreshHeader()
        populateGrid()
    }

    override fun onPause() {
        hideOverlay()
        super.onPause()
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        populateGrid()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (overlay.visibility == View.VISIBLE && !sending) hideOverlay() else super.onBackPressed()
    }

    @Suppress("DEPRECATION")
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            window.decorView.systemUiVisibility =
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        }
    }

    // ------------------------------------------------------------------
    // Costruzione delle viste
    // ------------------------------------------------------------------
    private fun buildContent(): View {
        val root = FrameLayout(this)
        root.setBackgroundColor(col(R.color.bg))

        val column = LinearLayout(this)
        column.orientation = LinearLayout.VERTICAL

        // Barra in alto senza titolo: solo i tasti scelti nelle impostazioni (chiudi, ingranaggio).
        // Tenendola premuta si aprono comunque le impostazioni, anche con l'ingranaggio nascosto.
        header = LinearLayout(this)
        header.orientation = LinearLayout.HORIZONTAL
        header.gravity = Gravity.CENTER_VERTICAL
        header.setPadding(dp(16), 0, dp(4), 0)
        header.isLongClickable = true
        header.setOnLongClickListener {
            openSettings()
            true
        }
        column.addView(header, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(44)))

        scroll = ScrollView(this)
        scroll.isFillViewport = true
        scroll.isVerticalScrollBarEnabled = false
        // se l'altezza disponibile cambia (barra in alto piu' bassa o piu' alta) le righe si ricalcolano
        scroll.addOnLayoutChangeListener { _, _, top, _, bottom, _, oldTop, _, oldBottom ->
            if (oldBottom - oldTop > 0 && bottom - top != oldBottom - oldTop) scroll.post { populateGrid() }
        }
        grid = LinearLayout(this)
        grid.orientation = LinearLayout.VERTICAL
        grid.setPadding(dp(6), 0, dp(6), dp(6))
        scroll.addView(grid, ViewGroup.LayoutParams(-1, -2))
        column.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        root.addView(column, FrameLayout.LayoutParams(-1, -1))

        // Strato che copre tutto: messaggi, conferme e tastierino del PIN
        overlay = FrameLayout(this)
        overlay.setBackgroundColor((col(R.color.bg) and 0x00FFFFFF) or 0xF5000000.toInt())
        overlay.visibility = View.GONE
        overlay.isClickable = true

        messageBox = LinearLayout(this)
        messageBox.orientation = LinearLayout.VERTICAL
        messageBox.setPadding(dp(20), dp(20), dp(20), dp(20))
        overlayTitle = TextView(this)
        overlayTitle.gravity = Gravity.CENTER
        overlayTitle.setTextColor(col(R.color.ink))
        overlayTitle.textSize = 28f
        messageBox.addView(overlayTitle, LinearLayout.LayoutParams(-1, 0, 1.1f))
        overlayPrimary = solidButton("", col(R.color.ink), col(R.color.bg))
        messageBox.addWeighted(overlayPrimary, 3f, dp(6))
        overlaySecondary = solidButton("", col(R.color.tile), col(R.color.ink))
        messageBox.addWeighted(overlaySecondary, 1f, dp(6))
        overlay.addView(messageBox, FrameLayout.LayoutParams(-1, -1))

        pinBox = buildPinPad()
        pinBox.visibility = View.GONE
        overlay.addView(pinBox, FrameLayout.LayoutParams(-1, -1))
        root.addView(overlay, FrameLayout.LayoutParams(-1, -1))
        return root
    }

    private fun buildPinPad(): LinearLayout {
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), dp(12), dp(20), dp(12))
        pinTitle = TextView(this)
        pinTitle.gravity = Gravity.CENTER
        pinTitle.setTextColor(col(R.color.ink))
        pinTitle.textSize = 20f
        box.addView(pinTitle, LinearLayout.LayoutParams(-1, 0, 0.8f))
        pinDots = TextView(this)
        pinDots.gravity = Gravity.CENTER
        pinDots.setTextColor(col(R.color.ink))
        pinDots.textSize = 30f
        box.addView(pinDots, LinearLayout.LayoutParams(-1, 0, 0.8f))
        pinInfo = TextView(this)
        pinInfo.gravity = Gravity.CENTER
        pinInfo.setTextColor(col(R.color.error))
        pinInfo.textSize = 14f
        box.addView(pinInfo, LinearLayout.LayoutParams(-1, 0, 0.4f))
        val keys = listOf("1", "2", "3", "4", "5", "6", "7", "8", "9", "×", "0", "←")
        for (r in 0 until 4) {
            val row = LinearLayout(this)
            row.orientation = LinearLayout.HORIZONTAL
            for (c in 0 until 3) {
                val index = if (r < 3) r * 3 + c else 9 + c
                val label = keys[index]
                val key = solidButton(label, col(R.color.tile), col(R.color.ink))
                key.setAutoSizeTextTypeUniformWithConfiguration(18, 40, 2, android.util.TypedValue.COMPLEX_UNIT_SP)
                key.setOnClickListener { onPinKey(label) }
                row.addWeighted(key, 1f, dp(4))
            }
            box.addView(row, LinearLayout.LayoutParams(-1, 0, 1f))
        }
        return box
    }

    /** Tasti della barra in alto secondo le impostazioni; senza pulsanti l'ingranaggio c'e' sempre (per non restare fuori). */
    private fun refreshHeader() {
        header.removeAllViews()
        val showGear = config.showSettings || config.buttons.none { it.name.isNotBlank() }
        val showClose = config.showClose
        val height = if (showGear || showClose) dp(44) else dp(24)
        header.layoutParams = (header.layoutParams as LinearLayout.LayoutParams).also { it.height = height }
        header.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        if (showClose) {
            val close = ImageView(this)
            close.setImageDrawable(icon("close", col(R.color.muted)))
            close.setPadding(dp(14), dp(10), dp(14), dp(10))
            close.contentDescription = "Chiudi l'app"
            close.setOnClickListener { finishAndRemoveTask() }
            if (!showGear) {
                close.setOnLongClickListener {
                    openSettings()
                    true
                }
            }
            header.addView(close, LinearLayout.LayoutParams(dp(56), dp(44)))
        }
        if (showGear) {
            val gear = ImageView(this)
            gear.setImageDrawable(icon("cog", col(R.color.muted)))
            gear.setPadding(dp(14), dp(10), dp(14), dp(10))
            gear.contentDescription = "Impostazioni"
            gear.setOnClickListener { openSettings() }
            header.addView(gear, LinearLayout.LayoutParams(dp(56), dp(44)))
        }
    }

    private fun populateGrid(attempt: Int = 0) {
        if (!::scroll.isInitialized) return
        if (scroll.height == 0 && attempt < 10) {
            scroll.post { populateGrid(attempt + 1) }
            return
        }
        grid.removeAllViews()
        val buttons = config.buttons.filter { it.name.isNotBlank() }
        if (buttons.isEmpty()) {
            val empty = TextView(this)
            empty.text = "Nessun pulsante.\nApri le impostazioni con l'ingranaggio in alto a destra."
            empty.gravity = Gravity.CENTER
            empty.setTextColor(col(R.color.ink))
            empty.textSize = 20f
            grid.addView(empty, LinearLayout.LayoutParams(-1, scroll.height.coerceAtLeast(dp(200))))
            return
        }
        val landscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        val spec = if (landscape) config.landscape else config.portrait
        val cols = spec.cols.coerceIn(1, 4)
        val plan = GridPlanner.plan(buttons.map { it.wide }, cols)
        val visibleRows = if (spec.rows > 0) spec.rows else plan.size.coerceAtLeast(1)
        val padding = dp(6)
        val rowHeight = ((scroll.height - padding) / visibleRows).coerceAtLeast(dp(80))
        for (cells in plan) {
            val row = LinearLayout(this)
            row.orientation = LinearLayout.HORIZONTAL
            var used = 0
            for (cell in cells) {
                val b = buttons[cell.index]
                val view = tile(b.name, b.icon, config.showNames)
                view.setOnClickListener { onButtonTap(view, b) }
                row.addWeighted(view, cell.span.toFloat(), dp(4))
                used += cell.span
            }
            if (used < cols) row.addWeighted(View(this), (cols - used).toFloat(), dp(4))
            grid.addView(row, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, rowHeight))
        }
    }

    // ------------------------------------------------------------------
    // Comportamento
    // ------------------------------------------------------------------
    private fun onButtonTap(view: View, button: ButtonConfig) {
        if (sending) return
        view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        if (UrlBuilder.build(config.server, button.id) == null) {
            showMessage(button.name, "Mancano l'indirizzo del server o l'ID", "IMPOSTAZIONI") {
                openSettings()
            }
            return
        }
        when (button.security) {
            Security.NONE -> send(button)
            Security.BIOMETRIC -> {
                if (DeviceAuth.available(this)) {
                    DeviceAuth.authenticate(
                        this,
                        button.name,
                        onSuccess = { send(button) },
                        onFailure = { error ->
                            showMessage(button.name, error, "Chiudi") { hideOverlay() }
                        },
                    )
                } else {
                    showConfirm(button, "(Sicurezza del telefono non disponibile)\n")
                }
            }
            Security.PIN -> {
                if (store.hasPin) {
                    showPinPad(button.name) { send(button) }
                } else {
                    showMessage(button.name, "PIN dell'app non impostato", "IMPOSTAZIONI") {
                        openSettings()
                    }
                }
            }
            else -> showConfirm(button)
        }
    }

    private fun showConfirm(button: ButtonConfig, note: String = "") {
        showOverlay(
            title = "$note${button.name}\nConfermi?",
            primary = "CONFERMA",
            secondary = "Annulla",
            onPrimary = { send(button) },
            guardMs = 350,
            hideAfterMs = 7000,
        )
    }

    private fun send(button: ButtonConfig) {
        val url = UrlBuilder.build(config.server, button.id) ?: return
        sending = true
        showOverlay(title = button.name, primary = "Invio...", secondary = null, onPrimary = {})
        executor.execute {
            val result = Webhook.post(url)
            runOnUiThread {
                sending = false
                if (isFinishing) return@runOnUiThread
                showResult(button, result)
            }
        }
    }

    private fun showResult(button: ButtonConfig, result: WebhookResult) {
        if (result is WebhookResult.Ok) {
            beep(ToneGenerator.TONE_PROP_ACK)
            showOverlay(
                title = button.name,
                primary = "✓ Inviato",
                primaryFill = col(R.color.ok),
                primaryText = 0xFFFFFFFF.toInt(),
                secondary = null,
                onPrimary = { hideOverlay() },
                hideAfterMs = 2000,
            )
        } else if (result is WebhookResult.Failed) {
            beep(ToneGenerator.TONE_PROP_NACK)
            showOverlay(
                title = "${button.name}\n${result.message}",
                primary = "RIPROVA",
                primaryFill = col(R.color.error),
                primaryText = 0xFFFFFFFF.toInt(),
                secondary = "Chiudi",
                onPrimary = { send(button) },
            )
        }
    }

    private fun showMessage(title: String, message: String, primary: String, onPrimary: () -> Unit) {
        showOverlay(
            title = "$title\n$message",
            primary = primary,
            secondary = "Chiudi",
            onPrimary = onPrimary,
        )
    }

    private fun showOverlay(
        title: String,
        primary: String,
        secondary: String?,
        onPrimary: () -> Unit,
        primaryFill: Int = col(R.color.ink),
        primaryText: Int = col(R.color.bg),
        guardMs: Long = 0,
        hideAfterMs: Long = 0,
    ) {
        autoHide?.let { handler.removeCallbacks(it) }
        overlayShownAt = SystemClock.uptimeMillis()
        pinBox.visibility = View.GONE
        messageBox.visibility = View.VISIBLE
        overlayTitle.text = title
        overlayPrimary.text = primary
        overlayPrimary.setFill(primaryFill)
        overlayPrimary.setTextColor(primaryText)
        overlayPrimary.setOnClickListener {
            // Il secondo tap non vale se arriva subito dopo il primo (doppio tocco per sbaglio).
            if (SystemClock.uptimeMillis() - overlayShownAt >= guardMs) onPrimary()
        }
        if (secondary == null) {
            overlaySecondary.visibility = View.GONE
        } else {
            overlaySecondary.visibility = View.VISIBLE
            overlaySecondary.text = secondary
            overlaySecondary.setOnClickListener { hideOverlay() }
        }
        overlay.visibility = View.VISIBLE
        if (hideAfterMs > 0) {
            val task = Runnable { if (!sending) hideOverlay() }
            autoHide = task
            handler.postDelayed(task, hideAfterMs)
        }
    }

    private fun hideOverlay() {
        autoHide?.let { handler.removeCallbacks(it) }
        autoHide = null
        pinSuccess = null
        pinEntered.clear()
        if (::overlay.isInitialized) overlay.visibility = View.GONE
    }

    // ----- Ingresso nelle impostazioni ----------------------------------------
    private fun goSettings() = startActivity(Intent(this, SettingsActivity::class.java))

    private fun openSettings() {
        when (store.settingsLock) {
            SettingsLock.DEVICE -> when {
                DeviceAuth.available(this) -> DeviceAuth.authenticate(
                    this,
                    "Impostazioni",
                    onSuccess = { goSettings() },
                    onFailure = { error -> showMessage("Impostazioni", error, "Chiudi") { hideOverlay() } },
                )
                store.hasPin -> showPinPad("Impostazioni") { goSettings() } // il telefono non ha blocco: PIN dell'app
                else -> goSettings() // nessun modo di proteggere: non si resta fuori
            }
            SettingsLock.PIN ->
                if (store.hasPin) showPinPad("Impostazioni") { goSettings() } else goSettings()
            else -> goSettings()
        }
    }

    // ----- PIN dell'app ---------------------------------------------------
    private fun showPinPad(title: String, onSuccess: () -> Unit) {
        autoHide?.let { handler.removeCallbacks(it) }
        pinSuccess = onSuccess
        pinEntered.clear()
        pinTitle.text = "$title\nInserisci il PIN"
        pinInfo.text = ""
        updatePinDots()
        messageBox.visibility = View.GONE
        pinBox.visibility = View.VISIBLE
        overlay.visibility = View.VISIBLE
    }

    private fun updatePinDots() {
        val total = store.pinLength
        pinDots.text = (0 until total).joinToString(" ") { if (it < pinEntered.length) "●" else "○" }
    }

    private fun onPinKey(key: String) {
        val onSuccess = pinSuccess ?: return
        val now = SystemClock.uptimeMillis()
        if (now < pinLockedUntil) {
            pinInfo.text = "Troppi tentativi: riprova tra ${(pinLockedUntil - now) / 1000 + 1} s"
            return
        }
        when (key) {
            "×" -> { hideOverlay(); return }
            "←" -> if (pinEntered.isNotEmpty()) pinEntered.deleteCharAt(pinEntered.length - 1)
            else -> if (pinEntered.length < store.pinLength) pinEntered.append(key)
        }
        updatePinDots()
        if (pinEntered.length == store.pinLength) {
            if (store.checkPin(pinEntered.toString())) {
                pinFailures = 0
                hideOverlay()
                onSuccess()
            } else {
                pinFailures++
                pinEntered.clear()
                updatePinDots()
                pinInfo.text = "PIN errato"
                if (pinFailures >= 5) {
                    pinFailures = 0
                    pinLockedUntil = now + 30_000
                    pinInfo.text = "Troppi tentativi: riprova tra 30 s"
                }
            }
        }
    }

    private fun beep(tone: Int) {
        try {
            val generator = ToneGenerator(AudioManager.STREAM_NOTIFICATION, 60)
            generator.startTone(tone, 250)
            handler.postDelayed({ generator.release() }, 600)
        } catch (e: RuntimeException) {
            // Nessun audio disponibile: va bene lo stesso.
        }
    }
}
