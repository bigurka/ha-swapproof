package com.bigurka.carremote

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.database.MatrixCursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import java.io.File

/**
 * Mette a disposizione di altre app (Bluetooth, WhatsApp, e-mail...) il solo file di configurazione
 * esportato, che sta nella cache privata. Serve sempre e solo quel file, qualunque percorso si chieda.
 */
class ShareProvider : ContentProvider() {
    override fun onCreate() = true

    override fun getType(uri: Uri) = "text/plain"

    override fun query(
        uri: Uri, projection: Array<out String>?, selection: String?,
        selectionArgs: Array<out String>?, sortOrder: String?,
    ): Cursor {
        val cursor = MatrixCursor(arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE))
        cursor.addRow(arrayOf<Any>(NAME, file(context!!).length()))
        return cursor
    }

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor =
        ParcelFileDescriptor.open(file(context!!), ParcelFileDescriptor.MODE_READ_ONLY)

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?) = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?) = 0

    companion object {
        const val AUTHORITY = "com.bigurka.carremote.share"
        const val NAME = "carremote-config.txt"
        val uri: Uri = Uri.parse("content://$AUTHORITY/$NAME")

        fun file(context: android.content.Context): File =
            File(File(context.cacheDir, "share").also { it.mkdirs() }, NAME)
    }
}
