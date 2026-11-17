package com.bigurka.carremote

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.Toast
import com.google.zxing.BarcodeFormat
import com.google.zxing.ResultPoint
import com.journeyapps.barcodescanner.BarcodeCallback
import com.journeyapps.barcodescanner.BarcodeResult
import com.journeyapps.barcodescanner.DecoratedBarcodeView
import com.journeyapps.barcodescanner.DefaultDecoderFactory

/**
 * Fotocamera per inquadrare il QR di Home Assistant. Usa solo la vista di ZXing: l'attivita' della libreria
 * (orientamento forzato, svuotamento dell'attivita' precedente) non serve e la sostituisce questa.
 * Restituisce il testo letto in [EXTRA_TEXT] con RESULT_OK; annullando, RESULT_CANCELED.
 */
class QrScanActivity : Activity() {
    private lateinit var view: DecoratedBarcodeView
    private var askedPermission = false
    private var done = false

    private val callback = object : BarcodeCallback {
        override fun barcodeResult(result: BarcodeResult) {
            val text = result.text ?: return
            if (done) return
            done = true
            setResult(RESULT_OK, Intent().putExtra(EXTRA_TEXT, text))
            finish()
        }

        override fun possibleResultPoints(resultPoints: MutableList<ResultPoint>) {}
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val root = FrameLayout(this)
        view = DecoratedBarcodeView(this)
        view.barcodeView.decoderFactory = DefaultDecoderFactory(listOf(BarcodeFormat.QR_CODE))
        view.setStatusText("Inquadra il QR di Home Assistant")
        root.addView(view, FrameLayout.LayoutParams(-1, -1))
        val close = iconButton("close", "Annulla") {
            setResult(RESULT_CANCELED)
            finish()
        }
        val params = FrameLayout.LayoutParams(dp(56), dp(56), Gravity.TOP or Gravity.END)
        params.setMargins(dp(8), dp(24), dp(8), dp(8))
        root.addView(close, params)
        setContentView(root)
    }

    override fun onResume() {
        super.onResume()
        when {
            checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED -> startScan()
            !askedPermission -> {
                askedPermission = true
                requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_CAMERA)
            }
        }
    }

    override fun onPause() {
        view.pause()
        super.onPause()
    }

    private fun startScan() {
        view.resume()
        view.decodeSingle(callback)
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        @Suppress("DEPRECATION")
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_CAMERA) return
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            startScan()
        } else {
            Toast.makeText(
                this,
                "Senza il permesso della fotocamera non posso inquadrare il QR: scrivi l'ID a mano",
                Toast.LENGTH_LONG,
            ).show()
            setResult(RESULT_CANCELED)
            finish()
        }
    }

    companion object {
        const val EXTRA_TEXT = "text"
        private const val REQ_CAMERA = 7
    }
}
