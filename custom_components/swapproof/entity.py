"""Base delle entita' "specchio": copiano in tempo reale un'entita' fisica."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    DOMAIN,
    ISSUE_SOURCE_MISSING,
    ROLE_KEY,
    ROLE_MAIN,
    ROLE_NAME,
    ROLE_SOURCE,
)
from .source import resolve_source

# Attributi gestiti dall'entita' logica stessa: non vanno copiati come "extra".
_OWN_ATTRIBUTES = frozenset(
    {
        "friendly_name",
        "icon",
        "device_class",
        "unit_of_measurement",
        "state_class",
        "supported_features",
        "entity_picture",
        "options",
        "assumed_state",
        "restored",
    }
)


def issue_id(entry_id: str, role_key: str) -> str:
    return f"{ISSUE_SOURCE_MISSING}_{entry_id}_{role_key}"


class SwapProofMirror(Entity):
    """Entita' logica che specchia una sorgente fisica dello stesso dominio."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, role: dict[str, Any]) -> None:
        self._entry = entry
        self._role = role
        self._source_id: str | None = None
        self._unsub_state: Callable[[], None] | None = None
        self._attr_unique_id = f"{entry.entry_id}_{role[ROLE_KEY]}"
        # L'entita' principale non ha un nome proprio: prende quello del dispositivo.
        self._attr_name = None if role.get(ROLE_MAIN) else role[ROLE_NAME]
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    # ----- sorgente -------------------------------------------------------
    @property
    def source_state(self) -> State | None:
        if self._source_id is None:
            return None
        return self.hass.states.get(self._source_id)

    def source_attr(self, name: str) -> Any:
        state = self.source_state
        return None if state is None else state.attributes.get(name)

    @property
    def available(self) -> bool:
        state = self.source_state
        return state is not None and state.state != STATE_UNAVAILABLE

    @property
    def icon(self) -> str | None:
        return self.source_attr("icon")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        state = self.source_state
        if state is None:
            return None
        extra = {k: v for k, v in state.attributes.items() if k not in _OWN_ATTRIBUTES}
        return extra or None

    async def async_call_source(self, domain: str, service: str) -> None:
        """Inoltra un comando all'entita' fisica."""
        if self._source_id is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="source_missing_action",
                translation_placeholders={"role": self._role[ROLE_NAME]},
            )
        await self.hass.services.async_call(
            domain,
            service,
            {ATTR_ENTITY_ID: self._source_id},
            blocking=True,
            context=self._context,
        )

    # ----- ciclo di vita --------------------------------------------------
    async def async_added_to_hass(self) -> None:
        self._track(resolve_source(self.hass, self._role[ROLE_SOURCE]))
        self.async_on_remove(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED,
                self._registry_event,
                event_filter=self._registry_event_filter,
            )
        )
        self.async_on_remove(self._untrack)
        self.async_on_remove(self._clear_issue)

    @callback
    def _untrack(self) -> None:
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None

    @callback
    def _track(self, source_id: str | None) -> None:
        self._untrack()
        self._source_id = source_id
        if source_id is not None:
            self._unsub_state = async_track_state_change_event(
                self.hass, [source_id], self._state_event
            )
        self._sync_issue()

    @callback
    def _state_event(self, event: Event[EventStateChangedData]) -> None:
        self.async_write_ha_state()

    @callback
    def _registry_event_filter(self, data: er.EventEntityRegistryUpdatedData) -> bool:
        if self._source_id is None:
            return True
        return self._source_id in (data.get("entity_id"), data.get("old_entity_id"))

    @callback
    def _registry_event(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        new_id = resolve_source(self.hass, self._role[ROLE_SOURCE])
        if new_id != self._source_id:
            self._track(new_id)
            self.async_write_ha_state()

    # ----- avviso "sorgente mancante" (Repairs) ---------------------------
    @callback
    def _sync_issue(self) -> None:
        iss = issue_id(self._entry.entry_id, self._role[ROLE_KEY])
        if self._source_id is not None:
            ir.async_delete_issue(self.hass, DOMAIN, iss)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            iss,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_SOURCE_MISSING,
            translation_placeholders={
                "device": self._entry.title,
                "role": self._role[ROLE_NAME],
            },
        )

    @callback
    def _clear_issue(self) -> None:
        # Se la entry viene scaricata o ricaricata l'avviso verra' ricreato se serve.
        ir.async_delete_issue(
            self.hass, DOMAIN, issue_id(self._entry.entry_id, self._role[ROLE_KEY])
        )
