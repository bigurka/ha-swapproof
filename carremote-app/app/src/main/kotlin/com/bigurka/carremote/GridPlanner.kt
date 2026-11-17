package com.bigurka.carremote

/** Dispone i pulsanti in righe di [cols] colonne; un pulsante largo occupa due colonne. */
object GridPlanner {
    data class Cell(val index: Int, val span: Int)

    /**
     * Riempie da sinistra a destra e dall'alto in basso. Se un pulsante largo non entra nel resto
     * della riga, va alla riga dopo (e il posto avanzato resta vuoto).
     */
    fun plan(wide: List<Boolean>, cols: Int): List<List<Cell>> {
        val rows = ArrayList<MutableList<Cell>>()
        var used = 0
        wide.forEachIndexed { index, w ->
            val span = if (w) minOf(2, cols) else 1
            if (rows.isEmpty() || used + span > cols) {
                rows += mutableListOf<Cell>()
                used = 0
            }
            rows.last() += Cell(index, span)
            used += span
        }
        return rows
    }
}
