"""Valvola logica che comanda e specchia un interruttore (on/off) fisico.

E' la versione semplice (come il "Mostra come: Valvola" di HA): interruttore
acceso = aperta, spento = chiusa, senza feedback ne' allarme. Il motore con
sensore di apertura, tempo massimo e allarme e' previsto per la v0.2.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actuator import CLOSED, CLOSING, OPEN, OPENING, ValveController
from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    RECIPE_KEY,
    RECIPE_NAME,
    RECIPE_TYPE,
    RECIPE_VALVE,
    ROLE_MAIN,
    logical_domain,
)
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[ValveEntity] = [
        MirrorValve(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "valve"
    ]
    has_main_role = any(role.get(ROLE_MAIN) for role in entry.data[CONF_ROLES])
    controllers: dict[str, ValveController] = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        if recipe[RECIPE_TYPE] == RECIPE_VALVE:
            entities.append(
                FeedbackValve(entry, recipe, controllers[recipe[RECIPE_KEY]], not has_main_role)
            )
    async_add_entities(entities)


class MirrorValve(SwapProofMirror, ValveEntity):
    """Valvola aperta quando lo switch sorgente e' acceso."""

    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE
    _attr_reports_position = False

    @property
    def is_closed(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_OFF

    async def async_open_valve(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_on")

    async def async_close_valve(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_off")


class FeedbackValve(ValveEntity):
    """Valvola con feedback: stato reale dai sensori e allarme se non arriva in tempo."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE
    _attr_reports_position = False

    def __init__(
        self,
        entry: ConfigEntry,
        recipe: dict[str, Any],
        controller: ValveController,
        is_main: bool,
    ) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}"
        self._attr_name = None if is_main else recipe[RECIPE_NAME]
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    @property
    def is_opening(self) -> bool:
        return self._controller.state == OPENING

    @property
    def is_closing(self) -> bool:
        return self._controller.state == CLOSING

    @property
    def is_closed(self) -> bool | None:
        state = self._controller.state
        if state == CLOSED:
            return True
        if state == OPEN:
            return False
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"problem": self._controller.alarm, "problem_reason": self._controller.reason}

    async def async_open_valve(self, **kwargs: Any) -> None:
        await self._controller.async_open()

    async def async_close_valve(self, **kwargs: Any) -> None:
        await self._controller.async_close()
