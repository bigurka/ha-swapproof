package com.bigurka.carremote

import android.app.AlertDialog
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.widget.CheckBox
import android.widget.GridLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView

/** Impostazioni di un solo pulsante. Si salva da solo quando si esce. */
class ButtonActivity : FormActivity() {
    private lateinit var store: ConfigStore
    private var index = 0
    private var deleted = false
    private var iconName = "power"
    private lateinit var nameField: android.widget.EditText
    private lateinit var idField: android.widget.EditText
    private lateinit var wideBox: CheckBox
    private lateinit var securitySpinner: android.widget.Spinner
    private lateinit var preview: android.widget.TextView
    private lateinit var iconView: ImageView

    private val securityLabels = listOf(
        "Nessuna conferma",
        "Secondo tap (CONFERMA)",
        "Impronta, volto o PIN del telefono",
        "PIN dell'app",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = ConfigStore(this)
        index = intent.getIntExtra(EXTRA_INDEX, -1)
        val config = store.load()
        val button = config.buttons.getOrNull(index)
        if (button == null) {
            finish()
            return
        }
        iconName = button.icon

        val column = verticalColumn()
        column.addView(text("Pulsante", 24f, bold = true))

        val top = LinearLayout(this)
        top.orientation = LinearLayout.HORIZONTAL
        top.gravity = Gravity.CENTER_VERTICAL
        iconView = ImageView(this)
        iconView.setImageDrawable(icon(iconName))
        iconView.setPadding(dp(8), dp(8), dp(8), dp(8))
        iconView.background = roundedBackground(col(R.color.tile), col(R.color.tile_border), 10)
        iconView.contentDescription = "Cambia icona"
        iconView.setOnClickListener { pickIcon() }
        top.addView(iconView, LinearLayout.LayoutParams(dp(64), dp(64)))
        nameField = field("Nome del pulsante", button.name, InputType.TYPE_TEXT_FLAG_CAP_SENTENCES)
        top.addView(nameField, LinearLayout.LayoutParams(0, -2, 1f))
        column.addView(top)
        column.addView(text("Tocca l'icona per cambiarla.", 13f, muted = true))

        column.addView(section("ID del webhook"))
        idField = field("ID del webhook", button.id, InputType.TYPE_TEXT_VARIATION_URI)
        idField.setHorizontallyScrolling(false)
        column.addView(idField)
        preview = text("", 12f, muted = true)
        column.addView(preview)
        val generate = iconButton("autorenew", "Genera un ID nuovo") {
            if (idField.text.toString().isBlank()) {
                idField.setText(PinHasher.randomHex(32))
            } else {
                AlertDialog.Builder(this)
                    .setTitle("Sostituire l'ID?")
                    .setMessage("L'ID attuale smettera' di funzionare: dovrai incollare quello nuovo in Home Assistant.")
                    .setPositiveButton("Sostituisci") { _, _ -> idField.setText(PinHasher.randomHex(32)) }
                    .setNegativeButton("Annulla", null)
                    .show()
            }
        }
        val copy = iconButton("content-copy", "Copia l'ID") {
            val value = idField.text.toString().trim()
            if (value.isEmpty()) {
                toast("Nessun ID da copiare")
            } else {
                val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                clipboard.setPrimaryClip(sensitiveClip("ID webhook", value))
                toast("ID copiato")
            }
        }
        column.addView(iconRow(generate, copy))

        column.addView(section("Aspetto e sicurezza"))
        wideBox = CheckBox(this)
        wideBox.text = "Largo 2 colonne"
        wideBox.setTextColor(col(R.color.ink))
        wideBox.isChecked = button.wide
        column.addView(wideBox)
        securitySpinner = spinner(securityLabels, Security.all.indexOf(button.security).coerceAtLeast(0))
        column.addView(securitySpinner)

        column.addView(
            text("Per cambiare la posizione trascina il pulsante nell'elenco delle impostazioni.", 13f, muted = true)
        )

        val watcher = object : android.text.TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, st: Int, c: Int, a: Int) {}
            override fun onTextChanged(s: CharSequence?, st: Int, b: Int, c: Int) = updatePreview()
            override fun afterTextChanged(s: android.text.Editable?) {}
        }
        idField.addTextChangedListener(watcher)
        updatePreview()

        val back = action("arrow-left", "Indietro") { finish() }
        val delete = action("delete-outline", "Elimina il pulsante") { confirmDelete() }
        setContentView(page(column, listOf(back, delete)))
    }

    override fun onPause() {
        if (!deleted && ::nameField.isInitialized) save()
        super.onPause()
    }

    private fun current() = ButtonConfig(
        name = nameField.text.toString().trim(),
        id = idField.text.toString().trim(),
        icon = iconName,
        wide = wideBox.isChecked,
        security = Security.all.getOrElse(securitySpinner.selectedItemPosition) { Security.TAP },
    )

    private fun save() {
        val config = store.load()
        if (index !in config.buttons.indices) return
        val list = config.buttons.toMutableList()
        list[index] = current()
        store.save(config.copy(buttons = list))
    }

    private fun updatePreview() {
        val url = UrlBuilder.build(store.load().server, idField.text.toString())
        preview.text = url ?: "Indirizzo completo: manca il server (nelle impostazioni) o l'ID"
    }

    private fun confirmDelete() {
        AlertDialog.Builder(this)
            .setTitle("Eliminare il pulsante?")
            .setMessage(nameField.text.toString().ifBlank { "(senza nome)" })
            .setPositiveButton("Elimina") { _, _ ->
                val config = store.load()
                if (index in config.buttons.indices) {
                    store.save(config.copy(buttons = config.buttons.filterIndexed { i, _ -> i != index }))
                }
                deleted = true
                finish()
            }
            .setNegativeButton("Annulla", null)
            .show()
    }

    private fun pickIcon() {
        val grid = GridLayout(this)
        grid.columnCount = 5
        val dialog = AlertDialog.Builder(this).setTitle("Scegli l'icona").setView(
            ScrollView(this).apply { addView(grid) }
        ).setNegativeButton("Annulla", null).create()
        for (name in IconNames.pickable) {
            val image = ImageView(this)
            image.setImageDrawable(icon(name))
            image.setPadding(dp(10), dp(10), dp(10), dp(10))
            image.setOnClickListener {
                iconName = name
                iconView.setImageDrawable(icon(name))
                dialog.dismiss()
            }
            val params = GridLayout.LayoutParams()
            params.width = dp(56)
            params.height = dp(56)
            params.setMargins(dp(4), dp(4), dp(4), dp(4))
            grid.addView(image, params)
        }
        dialog.show()
    }

    companion object {
        const val EXTRA_INDEX = "index"
    }
}
