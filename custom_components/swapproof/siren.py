"""Sirena logica che comanda e specchia un interruttore (on/off) fisico."""

from __future__ import annotations

from typing import Any

from homeassistant.components.siren import SirenEntity, SirenEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_ROLES, logical_domain
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        MirrorSiren(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "siren"
    )


class MirrorSiren(SwapProofMirror, SirenEntity):
    """Sirena on/off: attiva quando lo switch sorgente e' acceso."""

    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF

    @property
    def is_on(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_off")
