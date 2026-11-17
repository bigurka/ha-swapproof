"""Serratura logica che comanda e specchia un interruttore (on/off) fisico.

Come il "Mostra come: Serratura" di HA: interruttore acceso = sbloccata,
spento = bloccata (lo stesso significato dei sensori binari di tipo serratura).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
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
        MirrorLock(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "lock"
    )


class MirrorLock(SwapProofMirror, LockEntity):
    """Serratura: bloccata quando lo switch sorgente e' spento."""

    @property
    def is_locked(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_OFF

    async def async_lock(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_off")

    async def async_unlock(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_on")
