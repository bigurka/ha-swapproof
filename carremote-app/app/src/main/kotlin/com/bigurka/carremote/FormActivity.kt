package com.bigurka.carremote

import android.app.Activity
import android.content.ClipData
import android.os.PersistableBundle
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast

/**
 * Base delle schermate di impostazioni: contenuto che scorre + barra fissa in basso
 * (sempre visibile, anche con la tastiera aperta) + piccoli aiuti per costruire le viste.
 */
abstract class FormActivity : Activity() {

    /** Costruisce la pagina: [column] scorre, [bar] resta fissa in basso. */
    protected fun page(column: LinearLayout, bar: List<View>): View {
        val root = LinearLayout(this)
        root.orientation = LinearLayout.VERTICAL
        root.setBackgroundColor(col(R.color.bg))
        val scroll = ScrollView(this)
        column.setPadding(dp(16), dp(16), dp(16), dp(16))
        scroll.addView(column, ViewGroup.LayoutParams(-1, -2))
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        val line = View(this)
        line.setBackgroundColor(col(R.color.tile_border))
        root.addView(line, LinearLayout.LayoutParams(-1, dp(1)))
        val row = LinearLayout(this)
        row.orientation = LinearLayout.HORIZONTAL
        row.setBackgroundColor(col(R.color.bg))
        row.setPadding(dp(8), dp(6), dp(8), dp(6))
        for (b in bar) {
            val p = LinearLayout.LayoutParams(0, dp(52), 1f)
            p.setMargins(dp(4), 0, dp(4), 0)
            row.addView(b, p)
        }
        root.addView(row, LinearLayout.LayoutParams(-1, -2))
        return root
    }

    protected fun verticalColumn(): LinearLayout =
        LinearLayout(this).also { it.orientation = LinearLayout.VERTICAL }

    protected fun toast(message: String) = Toast.makeText(this, message, Toast.LENGTH_SHORT).show()

    protected fun sensitiveClip(label: String, value: String): ClipData {
        val clip = ClipData.newPlainText(label, value)
        // Android 13+: il contenuto non compare nell'anteprima degli appunti
        clip.description.extras = PersistableBundle().apply {
            putBoolean("android.content.extra.IS_SENSITIVE", true)
        }
        return clip
    }

    protected fun spinner(labels: List<String>, selected: Int): Spinner {
        val spinner = Spinner(this)
        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, labels)
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        spinner.adapter = adapter
        spinner.setSelection(selected.coerceIn(0, labels.size - 1))
        spinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) {}
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
        return spinner
    }

    protected fun field(hint: String, value: String, inputType: Int): EditText {
        val edit = EditText(this)
        edit.hint = hint
        edit.setText(value)
        edit.inputType = InputType.TYPE_CLASS_TEXT or inputType
        edit.setTextColor(col(R.color.ink))
        edit.setHintTextColor(col(R.color.muted))
        return edit
    }

    protected fun section(title: String): TextView {
        val view = text(title.uppercase(), 12f, bold = true, muted = true)
        view.setPadding(0, dp(24), 0, dp(4))
        return view
    }

    protected fun text(value: String, size: Float, bold: Boolean = false, muted: Boolean = false): TextView {
        val view = TextView(this)
        view.text = value
        view.textSize = size
        view.setTextColor(col(if (muted) R.color.muted else R.color.ink))
        if (bold) view.setTypeface(view.typeface, android.graphics.Typeface.BOLD)
        view.setPadding(0, dp(4), 0, dp(4))
        return view
    }

    /** Pulsante solo icona a tutta larghezza (barra bassa o azione singola). */
    protected fun action(iconName: String, description: String, onClick: () -> Unit): ImageView {
        val button = iconButton(iconName, description, onClick)
        val params = LinearLayout.LayoutParams(-1, dp(52))
        params.setMargins(0, dp(8), 0, 0)
        button.layoutParams = params
        return button
    }

    /** Riga di pulsanti solo icona, tutti della stessa larghezza. */
    protected fun iconRow(vararg buttons: ImageView): LinearLayout {
        val row = LinearLayout(this)
        row.orientation = LinearLayout.HORIZONTAL
        for (b in buttons) {
            val params = LinearLayout.LayoutParams(0, dp(52), 1f)
            params.setMargins(dp(4), dp(8), dp(4), 0)
            row.addView(b, params)
        }
        return row
    }
}
