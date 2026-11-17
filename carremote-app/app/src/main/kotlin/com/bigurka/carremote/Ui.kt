package com.bigurka.carremote

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/** Piccoli aiuti per costruire le viste a mano (niente file di layout). I colori seguono il tema. */
fun Context.dp(value: Int): Int =
    TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP,
        value.toFloat(),
        resources.displayMetrics,
    ).toInt()

fun Context.col(id: Int): Int = getColor(id)

/** Icona MDI per nome (per esempio "gate"), colorata; null se non esiste. */
fun Context.icon(name: String, tint: Int = col(R.color.ink)): Drawable? {
    val id = resources.getIdentifier("ic_mdi_" + name.replace('-', '_'), "drawable", packageName)
    if (id == 0) return null
    return getDrawable(id)?.mutate()?.also { it.setTint(tint) }
}

/** Sfondo tondeggiante con bordo sottile e l'effetto "tocco". */
fun Context.roundedBackground(fill: Int, border: Int?, radiusDp: Int = 16): Drawable {
    val shape = GradientDrawable().apply {
        setColor(fill)
        cornerRadius = dp(radiusDp).toFloat()
        if (border != null) setStroke(dp(1), border)
    }
    return RippleDrawable(ColorStateList.valueOf(0x22808080), shape, null)
}

/** Riquadro di un pulsante: icona grande e nome piccolo. */
fun Context.tile(label: String, iconName: String?, showName: Boolean = true): LinearLayout {
    val tile = LinearLayout(this)
    tile.orientation = LinearLayout.VERTICAL
    tile.gravity = Gravity.CENTER
    tile.setPadding(dp(10), dp(10), dp(10), dp(10))
    tile.background = roundedBackground(col(R.color.tile), col(R.color.tile_border))
    tile.isClickable = true
    tile.contentDescription = label
    val drawable = iconName?.let { icon(it) }
    val withName = showName || drawable == null
    if (drawable != null) {
        val image = ImageView(this)
        image.setImageDrawable(drawable)
        image.scaleType = ImageView.ScaleType.FIT_CENTER
        tile.addView(
            image,
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, if (showName) 3f else 1f),
        )
    }
    if (!withName) return tile
    val text = TextView(this)
    text.text = label
    text.gravity = Gravity.CENTER
    text.maxLines = 2
    text.setTextColor(col(R.color.ink))
    text.setAutoSizeTextTypeUniformWithConfiguration(12, 26, 1, TypedValue.COMPLEX_UNIT_SP)
    tile.addView(
        text,
        LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0,
            if (drawable != null) 1f else 3f,
        ),
    )
    return tile
}

/**
 * Pulsante solo icona: [description] e' il testo letto dai lettori di schermo e il suggerimento che compare
 * tenendo premuto. Senza testo occupa poco spazio.
 */
fun Context.iconButton(iconName: String, description: String, onClick: () -> Unit): ImageView {
    val view = ImageView(this)
    view.setImageDrawable(icon(iconName))
    view.scaleType = ImageView.ScaleType.CENTER_INSIDE
    view.setPadding(dp(12), dp(12), dp(12), dp(12))
    view.background = roundedBackground(col(R.color.tile), col(R.color.tile_border), 12)
    view.contentDescription = description
    view.tooltipText = description
    view.isClickable = true
    view.isFocusable = true
    view.setOnClickListener { onClick() }
    return view
}

/** Pulsante pieno (conferme ed esiti): colore di fondo e testo a scelta. */
fun Context.solidButton(text: String, fill: Int, textColor: Int): TextView {
    val view = TextView(this)
    view.text = text
    view.gravity = Gravity.CENTER
    view.setTextColor(textColor)
    view.typeface = Typeface.DEFAULT_BOLD
    view.setPadding(dp(12), dp(12), dp(12), dp(12))
    view.setAutoSizeTextTypeUniformWithConfiguration(16, 48, 2, TypedValue.COMPLEX_UNIT_SP)
    view.background = roundedBackground(fill, null, 20)
    view.isClickable = true
    return view
}

fun View.setFill(fill: Int) {
    val ripple = background as? RippleDrawable ?: return
    (ripple.getDrawable(0) as? GradientDrawable)?.setColor(fill)
}

fun LinearLayout.addWeighted(view: View, weight: Float, margin: Int) {
    val params = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, weight)
    if (orientation == LinearLayout.VERTICAL) {
        params.width = ViewGroup.LayoutParams.MATCH_PARENT
        params.height = 0
    }
    params.setMargins(margin, margin, margin, margin)
    addView(view, params)
}
