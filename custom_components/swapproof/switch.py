"""Specchio di uno switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_ROLES, DOMAIN, logical_domain
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        MirrorSwitch(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "switch"
    )


class MirrorSwitch(SwapProofMirror, SwitchEntity):
    """Switch che copia lo stato della sorgente e le inoltra i comandi."""

    @property
    def device_class(self) -> SwitchDeviceClass | None:
        value = self.source_attr("device_class")
        try:
            return SwitchDeviceClass(value) if value else None
        except ValueError:
            return None

    @property
    def is_on(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    async def _forward(self, service: str) -> None:
        if self._source_id is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="source_missing_action",
                translation_placeholders={"role": self.name or ""},
            )
        await self.hass.services.async_call(
            "switch",
            service,
            {ATTR_ENTITY_ID: self._source_id},
            blocking=True,
            context=self._context,
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._forward("turn_on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._forward("turn_off")
