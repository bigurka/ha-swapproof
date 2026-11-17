"""Calibrazione dei tempi di valvole, cancelli e portoni, dentro HA.

Valvola (con feedback): la misura e' automatica. "Avvia" fa un ciclo completo (apre e
chiude, o al contrario) e cronometra il tempo che i sensori impiegano a confermare. I limiti
di allarme proposti sono i tempi misurati con un margine.

Cancello e portone (senza feedback): i momenti li segna l'utente con il pulsante "Segna".
"Avvia" da' il primo impulso; poi si preme "Segna" a ogni evento (aperto del tutto, inizia a
chiudersi, chiuso del tutto). Con "Applica" i tempi misurati finiscono nelle impostazioni del
dispositivo, con le stesse chiavi che usa la procedura di riconfigurazione.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import (
    CONF_RECIPES,
    DOMAIN,
    P_AUTO_CLOSE,
    P_CLOSE_TIME,
    P_OPEN_TIME,
    P_PARTIAL_CLOSE_TIME,
    P_PARTIAL_OPEN_TIME,
    RECIPE_KEY,
    RECIPE_PARAMS,
)
from .actuator import CLOSED as VALVE_CLOSED, OPEN as VALVE_OPEN
from .timed_cover import CLOSED, OPEN

_LOGGER = logging.getLogger(__name__)

# Stati (sono anche le opzioni del sensore "Calibrazione")
IDLE = "idle"
WAIT_OPEN = "wait_open"  # cancello/portone: segna quando e' aperto del tutto
WAIT_PAUSE_END = "wait_pause_end"  # cancello: segna quando comincia a chiudersi
WAIT_CLOSE_COMMAND = "wait_close_command"  # portone: segna per dare l'impulso di chiusura
WAIT_CLOSED = "wait_closed"  # cancello/portone: segna quando e' chiuso del tutto
MEASURING_OPEN = "measuring_open"  # valvola: apertura in corso, misura automatica
MEASURING_CLOSE = "measuring_close"  # valvola: chiusura in corso, misura automatica
COMPLETE = "complete"
ERROR = "error"

STATES = [
    IDLE,
    WAIT_OPEN,
    WAIT_PAUSE_END,
    WAIT_CLOSE_COMMAND,
    WAIT_CLOSED,
    MEASURING_OPEN,
    MEASURING_CLOSE,
    COMPLETE,
    ERROR,
]

SESSION_TIMEOUT = 600.0  # una sessione dimenticata si annulla dopo 10 minuti
VALVE_LEG_TIMEOUT = 600.0  # tempo massimo per ogni tratto della valvola
VALVE_MARGIN = 1.5  # i limiti di allarme proposti: tempo misurato x 1,5 ...
VALVE_MARGIN_MIN = 10.0  # ... ma almeno 10 secondi in piu'


def _round(value: float) -> float:
    return round(value, 1)


class Calibration:
    """Base: stato, risultati, annulla, applica."""

    def __init__(self, hass: HomeAssistant, entry_id: str, controller: Any) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.controller = controller
        self.state = IDLE
        self.kind: str | None = None  # "full" / "partial"
        self.error: str | None = None
        self.measured: dict[str, float] = {}
        self._timeout_unsub: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self.state not in (IDLE, COMPLETE, ERROR)

    @property
    def can_apply(self) -> bool:
        return self.state == COMPLETE and bool(self.suggested)

    @property
    def suggested(self) -> dict[str, float]:
        """Valori che "Applica" scrive nelle impostazioni."""
        return dict(self.measured)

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

    @staticmethod
    def _fail(key: str) -> HomeAssistantError:
        return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)

    # ------------------------------------------------------------------
    @callback
    def _begin(self, kind: str, state: str) -> None:
        self._cancel_timeout()
        self.kind = kind
        self.state = state
        self.error = None
        self.measured = {}
        self._timeout_unsub = async_call_later(
            self.hass, timedelta(seconds=SESSION_TIMEOUT), self._timed_out
        )
        self._notify()

    @callback
    def _cancel_timeout(self) -> None:
        if self._timeout_unsub is not None:
            self._timeout_unsub()
            self._timeout_unsub = None

    @callback
    def _timed_out(self, _now: Any) -> None:
        self._timeout_unsub = None
        if self.active:
            self._abort("timeout")

    @callback
    def _abort(self, reason: str) -> None:
        self._cancel_timeout()
        self.state = ERROR
        self.error = reason
        self._after_stop()
        self._notify()

    @callback
    def _complete(self) -> None:
        self._cancel_timeout()
        self.state = COMPLETE
        self._after_stop()
        self._notify()

    @callback
    def _after_stop(self) -> None:
        """Hook: a fine sessione (riuscita o no) il controller riprende il suo lavoro."""

    @callback
    def async_stop(self) -> None:
        """Scarico della entry."""
        self._cancel_timeout()
        self._listeners.clear()

    @callback
    def async_cancel(self) -> None:
        self._cancel_timeout()
        was_active = self.active
        self.state = IDLE
        self.kind = None
        self.error = None
        self.measured = {}
        if was_active:
            self._after_stop()
        self._notify()

    # ------------------------------------------------------------------
    async def async_apply(self) -> None:
        if not self.can_apply:
            raise self._fail("calibration_nothing_to_apply")
        values = self.suggested
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None:
            raise self._fail("calibration_nothing_to_apply")
        key = self.controller.recipe[RECIPE_KEY]
        recipes = []
        for recipe in entry.data.get(CONF_RECIPES, []):
            if recipe[RECIPE_KEY] == key:
                recipe = {**recipe, RECIPE_PARAMS: {**recipe[RECIPE_PARAMS], **values}}
            recipes.append(recipe)
        self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_RECIPES: recipes})
        _LOGGER.info("Calibrazione applicata a %s: %s", entry.title, values)
        # La entry si ricarica con i tempi nuovi (e questa sessione scompare).
        self.hass.config_entries.async_schedule_reload(entry.entry_id)

    # ------------------------------------------------------------------
    async def async_start(self, partial: bool = False) -> None:
        raise NotImplementedError

    async def async_mark(self) -> None:
        raise self._fail("calibration_no_mark")


class GateCalibration(Calibration):
    """Cancello (con pausa e chiusura automatica) o portone: i tempi li segna l'utente."""

    def __init__(self, hass: HomeAssistant, entry_id: str, controller: Any) -> None:
        super().__init__(hass, entry_id, controller)
        self._t0: datetime | None = None
        self._t1: datetime | None = None
        self._t2: datetime | None = None

    @property
    def _is_door(self) -> bool:
        return self.controller.mode == "door"

    @property
    def _keys(self) -> tuple[str, str]:
        if self.kind == "partial":
            return P_PARTIAL_OPEN_TIME, P_PARTIAL_CLOSE_TIME
        return P_OPEN_TIME, P_CLOSE_TIME

    @property
    def suggested(self) -> dict[str, float]:
        open_key, close_key = self._keys
        out = {}
        if open_key in self.measured:
            out[open_key] = self.measured[open_key]
        if close_key in self.measured:
            out[close_key] = self.measured[close_key]
        # La pausa si applica solo dalla sessione completa (quella del pedonale la mostra e basta).
        if self.kind == "full" and P_AUTO_CLOSE in self.measured and not self._is_door:
            out[P_AUTO_CLOSE] = self.measured[P_AUTO_CLOSE]
        return out

    async def async_start(self, partial: bool = False) -> None:
        if self.active:
            raise self._fail("calibration_busy")
        if partial and not self.controller.has_partial:
            raise self._fail("calibration_no_partial")
        if not self.controller.is_closed:
            raise self._fail("calibration_gate_not_closed")
        self._begin("partial" if partial else "full", WAIT_OPEN)
        try:
            if partial:
                await self.controller.async_partial()
            else:
                await self.controller.async_open()
        except HomeAssistantError:
            self.async_cancel()
            raise
        self._t0 = dt_util.utcnow()

    async def async_mark(self) -> None:
        if not self.active:
            raise self._fail("calibration_not_running")
        now = dt_util.utcnow()
        open_key, close_key = self._keys
        if self.state == WAIT_OPEN:
            self.measured[open_key] = _round((now - self._t0).total_seconds())
            self._t1 = now
            if self._is_door:
                # Il portone resta aperto: la stima passa a "aperto", poi serve un impulso di chiusura.
                self.controller.async_mark(OPEN)
                self.state = WAIT_CLOSE_COMMAND
            else:
                self.state = WAIT_PAUSE_END
        elif self.state == WAIT_PAUSE_END:
            self.measured[P_AUTO_CLOSE] = _round((now - self._t1).total_seconds())
            self._t2 = now
            self.state = WAIT_CLOSED
        elif self.state == WAIT_CLOSE_COMMAND:
            await self.controller.async_close()
            self._t2 = dt_util.utcnow()
            self.state = WAIT_CLOSED
        elif self.state == WAIT_CLOSED:
            self.measured[close_key] = _round((now - self._t2).total_seconds())
            self.controller.async_mark(CLOSED)
            self._complete()
            return
        self._notify()


class ValveCalibration(Calibration):
    """Valvola con feedback: ciclo automatico, tempi misurati dai sensori."""

    def __init__(self, hass: HomeAssistant, entry_id: str, controller: Any) -> None:
        super().__init__(hass, entry_id, controller)
        self._t0: datetime | None = None
        self._leg: str | None = None  # "open" / "closed"
        self._first_leg: str | None = None
        self._unsub_controller: CALLBACK_TYPE | None = None
        self._leg_timeout: CALLBACK_TYPE | None = None

    @property
    def suggested(self) -> dict[str, float]:
        out = {}
        for measured_key, param in (("open_time", P_OPEN_TIME), ("close_time", P_CLOSE_TIME)):
            if measured_key in self.measured:
                seconds = self.measured[measured_key]
                out[param] = float(math.ceil(max(seconds * VALVE_MARGIN, seconds + VALVE_MARGIN_MIN)))
        return out

    @callback
    def _after_stop(self) -> None:
        self._drop_leg_watch()
        self.controller.async_refresh()

    @callback
    def _drop_leg_watch(self) -> None:
        if self._unsub_controller is not None:
            self._unsub_controller()
            self._unsub_controller = None
        if self._leg_timeout is not None:
            self._leg_timeout()
            self._leg_timeout = None

    @callback
    def async_stop(self) -> None:
        self._drop_leg_watch()
        super().async_stop()

    async def async_start(self, partial: bool = False) -> None:
        if self.active:
            raise self._fail("calibration_busy")
        if not self.controller.has_feedback:
            raise self._fail("calibration_no_feedback")
        state = self.controller.state
        if state not in (VALVE_OPEN, VALVE_CLOSED):
            raise self._fail("calibration_valve_not_ready")
        # Il primo tratto e' quello che porta la valvola dall'altra parte; il secondo la riporta.
        first = VALVE_CLOSED if state == VALVE_OPEN else VALVE_OPEN
        self._begin("full", MEASURING_OPEN if first == VALVE_OPEN else MEASURING_CLOSE)
        self._first_leg = first
        await self._run_leg(first)

    async def _run_leg(self, target: str) -> None:
        self._leg = target
        self.state = MEASURING_OPEN if target == VALVE_OPEN else MEASURING_CLOSE
        self._drop_leg_watch()
        self._unsub_controller = self.controller.add_listener(self._controller_changed)
        self._leg_timeout = async_call_later(
            self.hass, timedelta(seconds=VALVE_LEG_TIMEOUT), self._leg_timed_out
        )
        try:
            if target == VALVE_OPEN:
                await self.controller.async_open()
            else:
                await self.controller.async_close()
        except HomeAssistantError:
            self._abort("command_failed")
            raise
        self._t0 = dt_util.utcnow()
        self._notify()
        self._controller_changed()  # il sensore potrebbe aver gia' risposto

    @callback
    def _leg_timed_out(self, _now: Any) -> None:
        self._leg_timeout = None
        if self.active:
            self._abort("leg_timeout")

    @callback
    def _controller_changed(self) -> None:
        if not self.active or self._t0 is None or self._leg is None:
            return
        if self.controller.state != self._leg:
            return
        seconds = _round((dt_util.utcnow() - self._t0).total_seconds())
        self.measured["open_time" if self._leg == VALVE_OPEN else "close_time"] = seconds
        self._t0 = None
        self._drop_leg_watch()
        if len(self.measured) >= 2:
            self._complete()
            return
        second = VALVE_OPEN if self._leg == VALVE_CLOSED else VALVE_CLOSED
        self.hass.async_create_task(self._run_second_leg(second))

    async def _run_second_leg(self, target: str) -> None:
        try:
            await self._run_leg(target)
        except HomeAssistantError:
            pass  # _run_leg ha gia' segnato l'errore
