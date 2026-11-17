"""SwapProof: dispositivi astratti che reggono il cambio dell'hardware."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .actuator import ValveController
from .composite_light import CompositeLightController
from .calibration import GateCalibration, ValveCalibration
from .carremote import CarRemoteController
from .adoption import async_run_pending, async_run_pending_recipes
from .migrate import migrate_recipe
from .const import (
    CONFIG_VERSION,
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    PLATFORMS,
    RECIPE_ADOPT_PENDING,
    RECIPE_CARREMOTE,
    RECIPE_LIGHT,
    RECIPE_KEY,
    RECIPE_TYPE,
    RECIPE_VALVE,
    ROLE_ADOPT_PENDING,
    TIMED_RECIPES,
)
from .timed_cover import TimedCoverController

_LOGGER = logging.getLogger(__name__)


def _recipe_domain(recipe: dict[str, Any]) -> str:
    """Dominio dell'entita' principale logica di una ricetta."""
    if recipe[RECIPE_TYPE] == RECIPE_LIGHT:
        return "light"
    return "cover" if recipe[RECIPE_TYPE] in TIMED_RECIPES else "valve"


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Porta i dati salvati all'ultima versione (cancello/portone -> cover a impulso)."""
    if entry.version > CONFIG_VERSION:
        return False  # creata da una versione piu' nuova: non la tocchiamo
    if entry.version == 1:
        recipes = [migrate_recipe(recipe) for recipe in entry.data.get(CONF_RECIPES, [])]
        data = {**entry.data, CONF_RECIPES: recipes} if CONF_RECIPES in entry.data else dict(entry.data)
        hass.config_entries.async_update_entry(entry, data=data, version=2)
        _LOGGER.info("SwapProof: dati di %s portati alla versione 2", entry.title)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Crea il dispositivo astratto e le sue entita' logiche."""
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="SwapProof",
        model="Dispositivo astratto",
    )
    controllers: dict[str, Any] = {}
    for recipe in entry.data.get(CONF_RECIPES, []):
        controller: Any = None
        if recipe[RECIPE_TYPE] == RECIPE_VALVE:
            controller = ValveController(hass, entry.entry_id, recipe)
            controller.calibration = ValveCalibration(hass, entry.entry_id, controller)
        elif recipe[RECIPE_TYPE] in TIMED_RECIPES:
            controller = TimedCoverController(hass, entry.entry_id, recipe)
            controller.calibration = GateCalibration(hass, entry.entry_id, controller)
        elif recipe[RECIPE_TYPE] == RECIPE_LIGHT:
            controller = CompositeLightController(hass, entry.entry_id, recipe)
        elif recipe[RECIPE_TYPE] == RECIPE_CARREMOTE:
            controller = CarRemoteController(hass, entry.entry_id, recipe)
        if controller is not None:
            controller.async_start()
            controllers[recipe[RECIPE_KEY]] = controller
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = controllers
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    roles = entry.data[CONF_ROLES]
    if any(role.get(ROLE_ADOPT_PENDING) for role in roles):
        updated = await async_run_pending(hass, entry.entry_id, roles)
        # Nessun listener di aggiornamento: salvare qui non ricarica la entry.
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_ROLES: updated})
    recipes = entry.data.get(CONF_RECIPES, [])
    if any(recipe.get(RECIPE_ADOPT_PENDING) for recipe in recipes):
        updated_recipes = await async_run_pending_recipes(
            hass, entry.entry_id, recipes, _recipe_domain
        )
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_RECIPES: updated_recipes}
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        for controller in hass.data.get(DOMAIN, {}).pop(entry.entry_id, {}).values():
            controller.async_stop()
    return unloaded
