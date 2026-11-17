"""Tapparella/cover logica che comanda e specchia un interruttore (on/off) fisico.

Versione semplice (come il "Mostra come: Tapparella" di HA): interruttore
acceso = aperta, spento = chiusa, senza posizione ne' feedback. Il motore per
cancelli e portoni con sensori, tempo di corsa e allarme e' previsto per la v0.2.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DEFAULT_COVER_CLASS,
    DOMAIN,
    P_COVER_CLASS,
    RECIPE_KEY,
    RECIPE_NAME,
    RECIPE_TYPE,
    ROLE_MAIN,
    TIMED_RECIPES,
    logical_domain,
)
from .entity import SwapProofMirror
from .timed_cover import TimedCoverController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[CoverEntity] = [
        MirrorCover(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "cover"
    ]
    has_main_role = any(role.get(ROLE_MAIN) for role in entry.data[CONF_ROLES])
    controllers = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        if recipe[RECIPE_TYPE] in TIMED_RECIPES:
            entities.append(
                TimedCover(entry, recipe, controllers[recipe[RECIPE_KEY]], not has_main_role)
            )
    async_add_entities(entities)


class MirrorCover(SwapProofMirror, CoverEntity):
    """Cover aperta quando lo switch sorgente e' acceso."""

    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE

    @property
    def is_closed(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_OFF

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_on")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_off")


class TimedCover(CoverEntity):
    """Cover a impulso (cancello, portone...): la posizione e' una stima (vedi timed_cover.py)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    def __init__(
        self,
        entry: ConfigEntry,
        recipe: dict[str, Any],
        controller: TimedCoverController,
        is_main: bool,
    ) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}"
        self._attr_name = None if is_main else recipe[RECIPE_NAME]
        wanted = recipe["params"].get(P_COVER_CLASS, DEFAULT_COVER_CLASS)
        try:
            self._attr_device_class = CoverDeviceClass(wanted)
        except ValueError:
            self._attr_device_class = CoverDeviceClass.GATE
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    @property
    def supported_features(self) -> CoverEntityFeature:
        features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
        if self._controller.has_partial:
            features |= CoverEntityFeature.SET_POSITION
        return features

    @property
    def current_cover_position(self) -> int | None:
        if not self._controller.has_partial:
            return None
        return self._controller.position

    @property
    def assumed_state(self) -> bool:
        return not self._controller.has_feedback

    @property
    def is_opening(self) -> bool:
        return self._controller.is_opening

    @property
    def is_closing(self) -> bool:
        return self._controller.is_closing

    @property
    def is_closed(self) -> bool:
        return self._controller.is_closed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"phase": self._controller.phase, "estimated": not self._controller.has_feedback}

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._controller.async_open()

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._controller.async_close()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._controller.async_stop_motion()

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        await self._controller.async_set_position(int(kwargs["position"]))
