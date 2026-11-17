"""Motore "attuatore con feedback": per ora la valvola.

Un controller per ricetta segue lo switch di comando e, se ci sono, i sensori
"aperta" e "chiusa". Calcola lo stato (aperta, chiusa, in apertura, in chiusura,
sconosciuto) e fa partire un allarme se il feedback non arriva entro il tempo
massimo dopo un comando. Le entita' (valvola e allarme) si limitano a leggere il
controller e a inoltrargli i comandi.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    DOMAIN,
    P_CLOSE_TIME,
    P_CLOSED_SENSOR,
    P_COMMAND,
    P_OPEN_SENSOR,
    P_OPEN_TIME,
)
from .source import resolve_source

_LOGGER = logging.getLogger(__name__)

OPEN = "open"
CLOSED = "closed"
OPENING = "opening"
CLOSING = "closing"
UNKNOWN = "unknown"

REASON_NOT_OPENED = "not_opened"
REASON_NOT_CLOSED = "not_closed"


class ValveController:
    """Stato e allarme di una valvola con switch di comando e feedback facoltativo."""

    def __init__(self, hass: HomeAssistant, entry_id: str, recipe: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.recipe = recipe
        params = recipe["params"]
        self._src_command: str | None = params.get(P_COMMAND)
        self._src_open: str | None = params.get(P_OPEN_SENSOR)
        self._src_closed: str | None = params.get(P_CLOSED_SENSOR)
        self.open_time = float(params.get(P_OPEN_TIME, 30))
        self.close_time = float(params.get(P_CLOSE_TIME, 30))

        self._command_id: str | None = None
        self._open_id: str | None = None
        self._closed_id: str | None = None
        self._unsub_states: CALLBACK_TYPE | None = None
        self._unsub_registry: CALLBACK_TYPE | None = None
        self._timer: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []
        self._target: str | None = None  # "open" / "closed": ultimo obiettivo noto

        self.alarm = False
        self.reason: str | None = None
        self.calibration: Any = None  # impostato da __init__.py

    @property
    def calibrating(self) -> bool:
        return self.calibration is not None and self.calibration.active

    @property
    def has_feedback(self) -> bool:
        return bool(self._src_open or self._src_closed)

    # ------------------------------------------------------------------
    # Ciclo di vita
    # ------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        self._track()
        self._unsub_registry = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_event
        )
        self._target = self._target_from_command()
        self._evaluate()

    @callback
    def async_stop(self) -> None:
        self._cancel_timer()
        if self.calibration is not None:
            self.calibration.async_stop()
        if self._unsub_states is not None:
            self._unsub_states()
            self._unsub_states = None
        if self._unsub_registry is not None:
            self._unsub_registry()
            self._unsub_registry = None
        self._listeners.clear()

    @callback
    def add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ------------------------------------------------------------------
    # Sorgenti
    # ------------------------------------------------------------------
    @callback
    def _track(self) -> None:
        if self._unsub_states is not None:
            self._unsub_states()
        self._command_id = resolve_source(self.hass, self._src_command)
        self._open_id = resolve_source(self.hass, self._src_open)
        self._closed_id = resolve_source(self.hass, self._src_closed)
        ids = [i for i in (self._command_id, self._open_id, self._closed_id) if i]
        self._unsub_states = async_track_state_change_event(self.hass, ids, self._state_event)

    @callback
    def async_refresh(self) -> None:
        """Rivaluta stato e timer (a fine calibrazione, che li teneva sospesi)."""
        self._evaluate()

    @callback
    def _registry_event(self, event: Event) -> None:
        tracked = {self._command_id, self._open_id, self._closed_id}
        data = event.data
        if data.get("entity_id") in tracked or data.get("old_entity_id") in tracked:
            self._track()
            self._evaluate()

    @callback
    def _state_event(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        if entity_id == self._command_id:
            new_target = self._target_from_command()
            if new_target is not None and new_target != self._target:
                self._target = new_target
                self._clear_alarm()
        self._evaluate()

    def _on(self, entity_id: str | None) -> bool | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    def _target_from_command(self) -> str | None:
        command = self._on(self._command_id)
        if command is None:
            return None
        return OPEN if command else CLOSED

    # ------------------------------------------------------------------
    # Stato calcolato
    # ------------------------------------------------------------------
    @property
    def available(self) -> bool:
        return self._on(self._command_id) is not None

    def _reached(self, target: str) -> bool | None:
        """True se la valvola e' dove vuole il comando, False se e' in corsa, None se non si sa."""
        if target == OPEN:
            if self._src_open:
                return self._on(self._open_id)
            if self._src_closed:
                closed = self._on(self._closed_id)
                return None if closed is None else not closed
            return True
        if self._src_closed:
            return self._on(self._closed_id)
        if self._src_open:
            is_open = self._on(self._open_id)
            return None if is_open is None else not is_open
        return True

    @property
    def state(self) -> str | None:
        """aperta, chiusa, in apertura, in chiusura, sconosciuta. None se non disponibile."""
        if not self.available:
            return None
        target = self._target_from_command()
        if target is None:
            return None
        reached = self._reached(target)
        if reached is None:
            return UNKNOWN
        if reached:
            return target
        if self.alarm:
            return UNKNOWN
        return OPENING if target == OPEN else CLOSING

    # ------------------------------------------------------------------
    # Timer e allarme
    # ------------------------------------------------------------------
    @callback
    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None

    @callback
    def _clear_alarm(self) -> None:
        self.alarm = False
        self.reason = None

    @callback
    def _evaluate(self) -> None:
        target = self._target_from_command()
        if target is None:
            self._cancel_timer()
            self._notify()
            return
        reached = self._reached(target)
        if reached:
            self._cancel_timer()
            self._clear_alarm()
        elif reached is False and self._timer is None and not self.alarm and not self.calibrating:
            seconds = self.open_time if target == OPEN else self.close_time
            self._timer = async_call_later(self.hass, timedelta(seconds=seconds), self._timeout)
        self._notify()

    @callback
    def _timeout(self, _now: Any) -> None:
        self._timer = None
        target = self._target_from_command()
        if target is None or self._reached(target) is not False or self.calibrating:
            self._evaluate()
            return
        self.alarm = True
        self.reason = REASON_NOT_OPENED if target == OPEN else REASON_NOT_CLOSED
        _LOGGER.warning(
            "Valvola %s: %s entro il tempo massimo", self.recipe.get("name"), self.reason
        )
        self._notify()

    # ------------------------------------------------------------------
    # Comandi
    # ------------------------------------------------------------------
    async def _command(self, target: str, service: str) -> None:
        if not self._command_id:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="source_missing_action",
                translation_placeholders={"role": str(self.recipe.get("name") or "")},
            )
        # Un comando uguale a quello in corso, mentre la valvola sta ancora muovendosi e non
        # c'e' allarme, NON fa ripartire il conto del tempo: altrimenti un'automazione che
        # ripete il comando nasconderebbe una valvola bloccata. Un comando diverso, o un
        # tentativo dopo un allarme, azzera allarme e tempo.
        continuing = self._target == target and not self.alarm and self._timer is not None
        self._target = target
        if not continuing:
            self._clear_alarm()
            self._cancel_timer()
        await self.hass.services.async_call(
            "switch",
            service,
            {ATTR_ENTITY_ID: self._command_id},
            blocking=True,
        )
        self._evaluate()

    async def async_open(self) -> None:
        await self._command(OPEN, "turn_on")

    async def async_close(self) -> None:
        await self._command(CLOSED, "turn_off")
