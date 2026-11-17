"""Adozione degli entity_id: la logica prende l'ID della fisica, che si sposta.

Adotta:   switch.boiler (fisica)  ->  switch.boiler_hw
          logica                  ->  switch.boiler
Cosi' automazioni, script, dashboard e template che usavano switch.boiler
continuano a funzionare senza modifiche.

Rimuovi:  percorso inverso (la fisica riprende il suo ID originale).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    DOMAIN,
    RECIPE_ADOPT_PENDING,
    RECIPE_ADOPT_TARGET,
    RECIPE_ADOPTED,
    RECIPE_KEY,
    ROLE_ADOPT_PENDING,
    ROLE_ADOPTED,
    ROLE_KEY,
    ROLE_SOURCE,
    logical_domain,
)

_LOGGER = logging.getLogger(__name__)

_WAIT_STEPS = 200  # massimo ~2 s di attesa che HA liberi lo stato di un ID rinominato


def logical_entity_id(hass: HomeAssistant, entry_id: str, role: dict[str, Any]) -> str | None:
    """entity_id attuale dell'entita' logica di un ruolo."""
    return er.async_get(hass).async_get_entity_id(
        logical_domain(role), DOMAIN, f"{entry_id}_{role[ROLE_KEY]}"
    )


async def _wait_free(hass: HomeAssistant, entity_id: str) -> bool:
    """Attende che nessuno stato occupi piu' `entity_id`."""
    for _ in range(_WAIT_STEPS):
        if hass.states.get(entity_id) is None:
            return True
        await asyncio.sleep(0.01)
    return hass.states.get(entity_id) is None


def _free_name(hass: HomeAssistant, base: str, suffix: str) -> str:
    registry = er.async_get(hass)
    candidate = f"{base}_{suffix}"
    n = 2
    while registry.async_is_registered(candidate) or hass.states.get(candidate):
        candidate = f"{base}_{suffix}_{n}"
        n += 1
    return candidate


async def async_adopt_role(
    hass: HomeAssistant, entry_id: str, role: dict[str, Any]
) -> dict[str, Any] | None:
    """Esegue l'adozione. Ritorna {"entity_id", "physical"} oppure None se non possibile."""
    registry = er.async_get(hass)
    physical = registry.async_get(role[ROLE_SOURCE])
    logical_id = logical_entity_id(hass, entry_id, role)
    if physical is None or logical_id is None:
        _LOGGER.warning("Adozione impossibile per %s: manca la fisica o la logica", role)
        return None
    wanted = physical.entity_id
    if logical_id == wanted:
        return role.get(ROLE_ADOPTED)
    if physical.platform == DOMAIN and physical.config_entry_id == entry_id:
        return None

    moved_to = _free_name(hass, wanted, "hw")
    registry.async_update_entity(wanted, new_entity_id=moved_to)
    if not await _wait_free(hass, wanted):
        # Torna indietro: non lasciamo mezza operazione.
        registry.async_update_entity(moved_to, new_entity_id=wanted)
        _LOGGER.warning("Adozione annullata per %s: l'ID non si e' liberato", wanted)
        return None
    registry.async_update_entity(logical_id, new_entity_id=wanted)
    return {"entity_id": wanted, "physical": moved_to}


async def async_unadopt_role(
    hass: HomeAssistant, entry_id: str, role: dict[str, Any]
) -> bool:
    """Restituisce alla fisica il suo ID originale. Ritorna True se eseguito."""
    adopted = role.get(ROLE_ADOPTED)
    if not adopted:
        return False
    registry = er.async_get(hass)
    original = adopted["entity_id"]
    physical = registry.async_get(role[ROLE_SOURCE])
    logical_id = logical_entity_id(hass, entry_id, role)
    if physical is None:
        return False
    if logical_id is not None and logical_id == original:
        parked = _free_name(hass, original, "swapproof_removed")
        registry.async_update_entity(logical_id, new_entity_id=parked)
        if not await _wait_free(hass, original):
            registry.async_update_entity(parked, new_entity_id=original)
            return False
    if registry.async_is_registered(original) and physical.entity_id != original:
        return False
    if physical.entity_id != original:
        registry.async_update_entity(physical.entity_id, new_entity_id=original)
    return True


async def async_run_pending(
    hass: HomeAssistant, entry_id: str, roles: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Esegue le adozioni in sospeso. Ritorna i ruoli aggiornati."""
    updated: list[dict[str, Any]] = []
    for role in roles:
        if role.get(ROLE_ADOPT_PENDING):
            result = await async_adopt_role(hass, entry_id, role)
            role = {**role, ROLE_ADOPTED: result, ROLE_ADOPT_PENDING: False}
        updated.append(role)
    return updated


# ----------------------------------------------------------------------
# Adozione per le ricette: la valvola logica prende l'ID di un'entita' esistente
# (per esempio un helper "interruttore come valvola") che si sposta in <id>_hw.
# ----------------------------------------------------------------------


def recipe_entity_id(
    hass: HomeAssistant, entry_id: str, recipe: dict[str, Any], domain: str
) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry_id}_{recipe[RECIPE_KEY]}"
    )


async def async_adopt_recipe(
    hass: HomeAssistant, entry_id: str, recipe: dict[str, Any], domain: str
) -> dict[str, Any] | None:
    """Esegue l'adozione. Ritorna {"entity_id", "physical"} oppure None se non possibile."""
    registry = er.async_get(hass)
    target = registry.async_get(recipe.get(RECIPE_ADOPT_TARGET) or "")
    logical_id = recipe_entity_id(hass, entry_id, recipe, domain)
    if target is None or logical_id is None:
        _LOGGER.warning("Adozione impossibile: manca l'entita' da sostituire o la valvola")
        return None
    if target.platform == DOMAIN and target.config_entry_id == entry_id:
        return None
    wanted = target.entity_id
    if logical_id == wanted:
        return recipe.get(RECIPE_ADOPTED)
    if target.domain != domain:
        _LOGGER.warning("Adozione impossibile: %s non e' di tipo %s", wanted, domain)
        return None

    moved_to = _free_name(hass, wanted, "hw")
    registry.async_update_entity(wanted, new_entity_id=moved_to)
    if not await _wait_free(hass, wanted):
        registry.async_update_entity(moved_to, new_entity_id=wanted)
        _LOGGER.warning("Adozione annullata per %s: l'ID non si e' liberato", wanted)
        return None
    registry.async_update_entity(logical_id, new_entity_id=wanted)
    return {"entity_id": wanted, "physical": moved_to, "target": target.id}


async def async_unadopt_recipe(
    hass: HomeAssistant, entry_id: str, recipe: dict[str, Any], domain: str
) -> bool:
    """Restituisce all'entita' sostituita il suo ID originale."""
    adopted = recipe.get(RECIPE_ADOPTED)
    if not adopted:
        return False
    registry = er.async_get(hass)
    original = adopted["entity_id"]
    target = registry.async_get(adopted.get("target") or recipe.get(RECIPE_ADOPT_TARGET) or "")
    logical_id = recipe_entity_id(hass, entry_id, recipe, domain)
    if target is None:
        return False
    if logical_id is not None and logical_id == original:
        parked = _free_name(hass, original, "swapproof_removed")
        registry.async_update_entity(logical_id, new_entity_id=parked)
        if not await _wait_free(hass, original):
            registry.async_update_entity(parked, new_entity_id=original)
            return False
    if registry.async_is_registered(original) and target.entity_id != original:
        return False
    if target.entity_id != original:
        registry.async_update_entity(target.entity_id, new_entity_id=original)
    return True


async def async_run_pending_recipes(
    hass: HomeAssistant, entry_id: str, recipes: list[dict[str, Any]], domain_for
) -> list[dict[str, Any]]:
    """Esegue le adozioni in sospeso delle ricette. Ritorna le ricette aggiornate."""
    updated: list[dict[str, Any]] = []
    for recipe in recipes:
        if recipe.get(RECIPE_ADOPT_PENDING):
            result = await async_adopt_recipe(hass, entry_id, recipe, domain_for(recipe))
            recipe = {**recipe, RECIPE_ADOPTED: result, RECIPE_ADOPT_PENDING: False}
        updated.append(recipe)
    return updated
