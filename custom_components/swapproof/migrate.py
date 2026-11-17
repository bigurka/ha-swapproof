"""Migrazione dei dati salvati.

Versione 1 (v0.1-0.6): cancello e portone erano due ricette (``gate_timed``, ``door_timed``).
Versione 2: una sola ricetta ``pulse_cover`` con la chiusura automatica (``auto_close``, 0 =
nessuna) e il tipo di cover (``cover_class``). Il comportamento non cambia: il cancello diventa una
cover con chiusura automatica pari alla sua pausa, il portone una cover senza. I tempi, la
chiave della ricetta (quindi gli entity ID) e gli altri parametri restano come sono.
"""

from __future__ import annotations

from typing import Any

from .const import (
    P_AUTO_CLOSE,
    P_COVER_CLASS,
    P_PAUSE_TIME,
    RECIPE_DOOR,
    RECIPE_GATE,
    RECIPE_PARAMS,
    RECIPE_PULSE_COVER,
    RECIPE_TYPE,
)


def migrate_recipe(recipe: dict[str, Any]) -> dict[str, Any]:
    """Porta una ricetta al formato 2 (non modifica quella ricevuta)."""
    kind = recipe.get(RECIPE_TYPE)
    if kind not in (RECIPE_GATE, RECIPE_DOOR):
        return recipe
    params = dict(recipe.get(RECIPE_PARAMS, {}))
    pause = params.pop(P_PAUSE_TIME, 30)
    if kind == RECIPE_GATE:
        params.setdefault(P_AUTO_CLOSE, pause)
        params.setdefault(P_COVER_CLASS, "gate")
    else:
        params.setdefault(P_AUTO_CLOSE, 0)
        params.setdefault(P_COVER_CLASS, "garage")
    return {**recipe, RECIPE_TYPE: RECIPE_PULSE_COVER, RECIPE_PARAMS: params}
