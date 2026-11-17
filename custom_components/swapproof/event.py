"""Specchio di un evento (per esempio il pulsante di un Shelly).

L'entita' logica ripete gli scatti della sorgente con gli stessi tipi (single, long, ...).
Se la sorgente cambia (hardware nuovo) l'entity ID resta lo stesso, quindi le automazioni
che partono da questo evento non vanno toccate.

Un evento fisico e' un'entita' il cui stato e' l'orario dell'ultimo scatto. Quando il
dispositivo torna disponibile dopo un riavvio, quello stato ricompare uguale a prima: non e'
uno scatto nuovo e non va ripetuto. Per questo si ripete solo quando l'orario e' piu' recente
dell'ultimo gia' visto.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_ROLES, ROLE_DOMAIN
from .entity import SwapProofMirror

# Attributi dell'evento che non vanno ripetuti come "extra" dello scatto.
_NOT_EXTRA = frozenset(
    {
        "event_type",
        "event_types",
        "friendly_name",
        "icon",
        "device_class",
        "supported_features",
        "entity_picture",
        "restored",
    }
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        MirrorEvent(entry, role) for role in entry.data[CONF_ROLES] if role[ROLE_DOMAIN] == "event"
    )


def _timestamp(value: str | None) -> datetime | None:
    if value in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    return dt_util.parse_datetime(value)


class MirrorEvent(SwapProofMirror, EventEntity):
    """Evento che ripete gli scatti della sorgente."""

    def __init__(self, entry: ConfigEntry, role: dict[str, Any]) -> None:
        super().__init__(entry, role)
        self._last_seen: str | None = None

    @property
    def event_types(self) -> list[str]:
        types = self.source_attr("event_types")
        return list(types) if types else []

    @property
    def device_class(self) -> EventDeviceClass | None:
        value = self.source_attr("device_class")
        try:
            return EventDeviceClass(value) if value else None
        except ValueError:
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        # L'evento espone gia' event_type ed event_types: non copiamo quelli della sorgente.
        return None

    @callback
    def _track(self, source_id: str | None) -> None:
        super()._track(source_id)
        # Lo stato attuale della sorgente e' un vecchio scatto: lo si memorizza, non lo si ripete.
        state = self.hass.states.get(source_id) if source_id else None
        self._last_seen = None if state is None else state.state

    @callback
    def _state_event(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data["new_state"]
        if new_state is not None:
            stamp = new_state.state
            parsed = _timestamp(stamp)
            if parsed is not None and stamp != self._last_seen:
                previous = _timestamp(self._last_seen)
                if previous is None or parsed > previous:
                    self._last_seen = stamp
                    event_type = new_state.attributes.get("event_type")
                    if event_type in self.event_types:
                        extra = {
                            k: v for k, v in new_state.attributes.items() if k not in _NOT_EXTRA
                        }
                        self._trigger_event(event_type, extra or None)
        self.async_write_ha_state()
