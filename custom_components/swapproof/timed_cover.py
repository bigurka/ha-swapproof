"""Motore per cover (cancelli, portoni, garage...) comandate a impulso, senza feedback.

Non ci sono sensori: la posizione e' una **stima** calcolata dagli impulsi e dai tempi
configurati. Se ci sono (ora o in futuro) sensori "aperto", "chiuso" o fotocellule, il
motore li usa per correggere la stima.

La chiusura automatica (``auto_close`` > 0) sceglie il comportamento: con la pausa e' un
cancello, senza e' un portone.

Cancello (modalita' "gate", con chiusura automatica):
    chiuso --impulso--> in apertura (N s) -> aperto in pausa (N s) -> in chiusura (N s) -> chiuso
    Un impulso durante la sequenza (in apertura, in pausa o in chiusura) la FERMA. Il prossimo
    impulso riparte: dopo una pausa bloccata chiude; dopo un arresto a meta' va nella direzione
    opposta all'ultimo movimento. Le fotocellule interrotte congelano i conteggi.

Portone sezionale (modalita' "door", nessuna pausa):
    chiuso --impulso--> in apertura (N s) -> aperto (resta aperto) --impulso--> in chiusura (N s) -> chiuso

Apertura parziale (pedonale): un secondo switch a impulso con i suoi tempi.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    P_AUTO_CLOSE,
    P_CLOSE_TIME,
    P_CLOSED_SENSOR,
    P_COMMAND,
    P_OPEN_SENSOR,
    P_OPEN_TIME,
    P_PARTIAL_CLOSE_TIME,
    P_PARTIAL_COMMAND,
    P_PARTIAL_OPEN_TIME,
    P_PARTIAL_POSITION,
    P_PHOTOCELL,
    P_PULSE_TIME,
)
from .actuator import REASON_NOT_CLOSED, REASON_NOT_OPENED
from .source import resolve_source

_LOGGER = logging.getLogger(__name__)

# Allarme (solo se c'e' almeno un sensore aperto/chiuso): secondi di tolleranza dopo la
# fine del tempo stimato prima di dichiarare che il cancello non ha raggiunto la posizione.
ALARM_MARGIN = 5.0

# Posizione stimata
CLOSED = "closed"
OPEN = "open"
PARTIAL = "partial"  # fermo a meta' corsa
# Movimento
IDLE = "idle"
OPENING = "opening"
CLOSING = "closing"
PAUSE = "pause"  # aperto, in attesa della chiusura automatica (solo cancello)

# Pausa tra due impulsi consecutivi quando serve "ferma poi riparti" (in secondi,
# in piu' alla durata dell'impulso). Le prove la mettono a zero.
GAP_EXTRA = 0.5


class TimedCoverController:
    """Stima di stato e comandi a impulso di un cancello o di un portone."""

    def __init__(self, hass: HomeAssistant, entry_id: str, recipe: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.recipe = recipe
        params = recipe["params"]
        self.pulse_time = float(params.get(P_PULSE_TIME, 1.0))
        self.open_time = float(params.get(P_OPEN_TIME, 30))
        # Chiusura automatica: dopo questa pausa da aperto si richiude da sola (0 = resta aperto).
        self.pause_time = float(params.get(P_AUTO_CLOSE, 0))
        self.mode = "gate" if self.pause_time > 0 else "door"
        self.close_time = float(params.get(P_CLOSE_TIME, 30))
        self.partial_open_time = float(params.get(P_PARTIAL_OPEN_TIME, 8))
        self.partial_close_time = float(
            params.get(P_PARTIAL_CLOSE_TIME, self.partial_open_time)
        )
        self.partial_position = int(params.get(P_PARTIAL_POSITION, 50))

        self._src = {
            "command": params.get(P_COMMAND),
            "partial": params.get(P_PARTIAL_COMMAND),
            "open": params.get(P_OPEN_SENSOR),
            "closed": params.get(P_CLOSED_SENSOR),
            "photocell": params.get(P_PHOTOCELL),
        }
        self._ids: dict[str, str | None] = {}

        self.pos = CLOSED
        self.motion = IDLE
        self.last_direction: str | None = None  # "open" / "close"
        self.partial_mode = False  # l'ultima apertura e' stata parziale
        self.blocked = False  # chiusura automatica fermata da un impulso

        # Allarme: acceso se, a fine corsa stimata, il sensore non conferma la posizione.
        self.alarm = False
        self.reason: str | None = None
        self._alarm_timer: CALLBACK_TYPE | None = None
        self._alarm_target: str | None = None
        self._alarm_partial = False
        self.calibration: Any = None  # impostato da __init__.py

        self._timer: CALLBACK_TYPE | None = None
        self._timer_cb: Callable[[], None] | None = None
        self._remaining: float | None = None
        self._armed_at: datetime | None = None
        self._frozen = False
        self._pulse_offs: dict[str, CALLBACK_TYPE] = {}
        self._lock = asyncio.Lock()
        self._unsub_states: CALLBACK_TYPE | None = None
        self._unsub_registry: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------------
    # Ciclo di vita
    # ------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        self._track()
        # Dopo un riavvio la stima riparte da "chiuso", salvo sensori che dicano altro.
        if self._on("open") is True and self._on("closed") is not True:
            self.pos = OPEN
        self._frozen = self._photocell_active()

    @callback
    def async_stop(self) -> None:
        self._cancel_timer()
        self._clear_alarm()
        if self.calibration is not None:
            self.calibration.async_stop()
        for cancel in self._pulse_offs.values():
            cancel()
        self._pulse_offs.clear()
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
        self._ids = {k: resolve_source(self.hass, v) for k, v in self._src.items()}
        watched = [self._ids[k] for k in ("command", "partial", "open", "closed", "photocell") if self._ids.get(k)]
        self._unsub_states = async_track_state_change_event(self.hass, watched, self._state_event)
        if self._unsub_registry is None:
            self._unsub_registry = self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_event
            )

    @callback
    def _registry_event(self, event: Event) -> None:
        tracked = set(self._ids.values())
        data = event.data
        if data.get("entity_id") in tracked or data.get("old_entity_id") in tracked:
            self._track()
            self._notify()

    def _on(self, key: str) -> bool | None:
        entity_id = self._ids.get(key)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    def _photocell_active(self) -> bool:
        return self._on("photocell") is True

    @property
    def available(self) -> bool:
        entity_id = self._ids.get("command")
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        return state is not None and state.state != STATE_UNAVAILABLE

    @property
    def has_feedback(self) -> bool:
        return bool(self._src["open"] or self._src["closed"])

    @property
    def has_partial(self) -> bool:
        return bool(self._src["partial"])

    @property
    def calibrating(self) -> bool:
        return self.calibration is not None and self.calibration.active

    # ------------------------------------------------------------------
    # Allarme: a fine corsa stimata il sensore deve confermare la posizione
    # ------------------------------------------------------------------
    def _reached(self, target: str, partial: bool = False) -> bool | None:
        """True se i sensori confermano la posizione, False se la smentiscono, None se non si sa."""
        has_open, has_closed = bool(self._src["open"]), bool(self._src["closed"])
        if target == OPEN:
            if has_open and not partial:
                return self._on("open")
            if has_closed:
                closed = self._on("closed")
                return None if closed is None else not closed
            return None
        if has_closed:
            return self._on("closed")
        if has_open:
            is_open = self._on("open")
            return None if is_open is None else not is_open
        return None

    @callback
    def _cancel_alarm_timer(self) -> None:
        if self._alarm_timer is not None:
            self._alarm_timer()
            self._alarm_timer = None

    @callback
    def _clear_alarm(self) -> None:
        self._cancel_alarm_timer()
        self._alarm_target = None
        self.alarm = False
        self.reason = None

    @callback
    def _watch(self, target: str, partial: bool = False) -> None:
        """Fine corsa stimata: dopo una tolleranza i sensori devono confermare la posizione."""
        self._cancel_alarm_timer()
        if not self.has_feedback or self.calibrating:
            return
        if self._reached(target, partial) is not False:
            return
        self._alarm_target = target
        self._alarm_partial = partial
        self._alarm_timer = async_call_later(
            self.hass, timedelta(seconds=ALARM_MARGIN), self._alarm_fire
        )

    @callback
    def _alarm_fire(self, _now: Any) -> None:
        self._alarm_timer = None
        target = self._alarm_target
        if target is None or self.calibrating:
            return
        if self._reached(target, self._alarm_partial) is False:
            self.alarm = True
            self.reason = REASON_NOT_OPENED if target == OPEN else REASON_NOT_CLOSED
            _LOGGER.warning(
                "Cancello %s: %s entro il tempo stimato", self.recipe.get("name"), self.reason
            )
            self._notify()

    @callback
    def _recheck_alarm(self) -> None:
        """Un sensore ha cambiato stato: se conferma la posizione attesa l'allarme rientra."""
        target = self._alarm_target
        if target is not None and self._reached(target, self._alarm_partial) is True:
            self._clear_alarm()

    # ------------------------------------------------------------------
    # Sensori facoltativi: correggono la stima
    # ------------------------------------------------------------------
    @callback
    def _state_event(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        if entity_id == self._ids.get("photocell"):
            self._photocell_changed()
        elif entity_id == self._ids.get("closed"):
            self._closed_sensor_changed()
        elif entity_id == self._ids.get("open"):
            self._open_sensor_changed()
        self._recheck_alarm()
        self._notify()

    @callback
    def _photocell_changed(self) -> None:
        active = self._photocell_active()
        if active and not self._frozen:
            self._frozen = True
            self._freeze_timer()
        elif not active and self._frozen:
            self._frozen = False
            self._unfreeze_timer()

    @callback
    def _closed_sensor_changed(self) -> None:
        closed = self._on("closed")
        if closed is True:
            self._cancel_timer()
            self.pos, self.motion, self.blocked, self.partial_mode = CLOSED, IDLE, False, False
        elif closed is False and self.pos == CLOSED and self.motion == IDLE:
            # E' stato aperto da fuori (telecomando): la sequenza parte come se fosse un impulso.
            self._begin_open(False)

    @callback
    def _open_sensor_changed(self) -> None:
        if self._on("open") is True:
            self._cancel_timer()
            self.pos, self.motion = OPEN, IDLE
            if self.mode == "gate" and not self.blocked:
                self._begin_pause()

    # ------------------------------------------------------------------
    # Timer congelabile (le fotocellule interrotte allungano i tempi)
    # ------------------------------------------------------------------
    @callback
    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None
        self._timer_cb = None
        self._remaining = None
        self._armed_at = None

    @callback
    def _start_timer(self, seconds: float, cb: Callable[[], None]) -> None:
        self._cancel_timer()
        self._timer_cb = cb
        self._remaining = max(seconds, 0.0)
        if not (self._frozen and self.motion in (CLOSING, PAUSE)):
            self._arm()

    @callback
    def _arm(self) -> None:
        self._armed_at = dt_util.utcnow()
        self._timer = async_call_later(
            self.hass, timedelta(seconds=self._remaining or 0), self._fire
        )

    @callback
    def _freeze_timer(self) -> None:
        if self._timer is None or self.motion not in (CLOSING, PAUSE):
            return
        elapsed = (dt_util.utcnow() - (self._armed_at or dt_util.utcnow())).total_seconds()
        self._remaining = max((self._remaining or 0) - elapsed, 0.0)
        self._timer()
        self._timer = None
        self._armed_at = None

    @callback
    def _unfreeze_timer(self) -> None:
        if self._timer is None and self._timer_cb is not None:
            self._arm()

    @callback
    def _fire(self, _now: Any) -> None:
        cb = self._timer_cb
        self._timer = None
        self._timer_cb = None
        self._remaining = None
        self._armed_at = None
        if cb is not None:
            cb()
        self._notify()

    # ------------------------------------------------------------------
    # Transizioni della stima
    # ------------------------------------------------------------------
    @callback
    def _begin_open(self, partial: bool) -> None:
        self._clear_alarm()
        self.motion = OPENING
        self.last_direction = "open"
        self.partial_mode = partial
        self.blocked = False
        self._start_timer(self.partial_open_time if partial else self.open_time, self._opened)

    @callback
    def _opened(self) -> None:
        self.pos = OPEN
        self._watch(OPEN, self.partial_mode)
        if self.mode == "gate":
            self._begin_pause()
        else:
            self.motion = IDLE

    @callback
    def _begin_pause(self) -> None:
        self.motion = PAUSE
        self._start_timer(self.pause_time, self._begin_close)

    @callback
    def _begin_close(self) -> None:
        self.motion = CLOSING
        self.last_direction = "close"
        self._start_timer(
            self.partial_close_time if self.partial_mode else self.close_time, self._closed
        )

    @callback
    def _closed(self) -> None:
        self.pos = CLOSED
        self.motion = IDLE
        self.partial_mode = False
        self.blocked = False
        self._watch(CLOSED)

    @callback
    def _stop(self) -> None:
        """Un impulso durante la sequenza la ferma."""
        was = self.motion
        self._cancel_timer()
        self._clear_alarm()
        self.motion = IDLE
        if was == PAUSE:
            self.pos = OPEN
            self.blocked = True  # niente chiusura automatica finche' non arriva un altro impulso
        else:
            self.pos = PARTIAL

    @callback
    def _apply_pulse(self) -> None:
        """Cosa fa il prossimo impulso, secondo la stima attuale."""
        self._clear_alarm()
        if self.motion != IDLE:
            self._stop()
        elif self.pos == CLOSED:
            self._begin_open(False)
        elif self.pos == OPEN:
            self._begin_close()
        elif self.last_direction == "open":
            self._begin_close()
        else:
            self._begin_open(self.partial_mode)

    # ------------------------------------------------------------------
    # Impulsi
    # ------------------------------------------------------------------
    def _need(self, key: str) -> str:
        entity_id = self._ids.get(key)
        if not entity_id:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="source_missing_action",
                translation_placeholders={"role": str(self.recipe.get("name") or "")},
            )
        return entity_id

    async def _pulse(self, key: str) -> None:
        """Impulso: accende lo switch e lo spegne dopo la durata configurata (0 = non lo spegne)."""
        entity_id = self._need(key)
        cancel = self._pulse_offs.pop(entity_id, None)
        if cancel is not None:
            cancel()
        await self.hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: entity_id}, blocking=True
        )

        @callback
        def _off(_now: Any) -> None:
            self._pulse_offs.pop(entity_id, None)
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "switch", "turn_off", {ATTR_ENTITY_ID: entity_id}, blocking=True
                )
            )

        if self.pulse_time > 0:  # con 0 l'impulso (e lo spegnimento) li fa gia' lo Shelly
            self._pulse_offs[entity_id] = async_call_later(
                self.hass, timedelta(seconds=self.pulse_time), _off
            )

    async def _pulse_main(self) -> None:
        await self._pulse("command")
        self._apply_pulse()
        self._notify()

    # ------------------------------------------------------------------
    # Comandi dell'entita'
    # ------------------------------------------------------------------
    async def _pause_between_pulses(self) -> None:
        """Attesa tra "ferma" e "riparti": il relè deve aver finito il primo impulso."""
        await asyncio.sleep(max(self.pulse_time, 1.0) + GAP_EXTRA)

    def _satisfied(self, target: str) -> bool:
        if target == "open":
            return self.motion == OPENING or (self.pos == OPEN and self.motion in (IDLE, PAUSE))
        return self.motion == CLOSING or (self.pos == CLOSED and self.motion == IDLE)

    async def _go(self, target: str) -> None:
        async with self._lock:
            for _ in range(3):
                if self._satisfied(target):
                    return
                await self._pulse_main()
                if self._satisfied(target):
                    return
                # Il primo impulso ha fermato il movimento: serve un secondo impulso.
                await self._pause_between_pulses()

    async def async_open(self) -> None:
        await self._go("open")

    async def async_close(self) -> None:
        await self._go("close")

    async def async_stop_motion(self) -> None:
        """Comando "stop" del cancello: un impulso se si sta muovendo o e' in pausa."""
        async with self._lock:
            if self.motion != IDLE:
                await self._pulse_main()

    async def async_partial(self) -> None:
        """Apertura parziale (pedonale): solo da chiuso e fermo."""
        async with self._lock:
            if self.pos != CLOSED or self.motion != IDLE:
                return
            await self._pulse("partial")
            self._begin_open(True)
            self._notify()

    async def async_set_position(self, position: int) -> None:
        """Posizione "a scelta": 0 chiude, fino alla posizione del pedonale apre una sola anta,
        oltre apre del tutto. La posizione e' solo una scelta tra questi tre stati."""
        if position <= 0:
            await self.async_close()
        elif position <= self.partial_position:
            await self.async_partial()
        else:
            await self.async_open()

    @callback
    def async_mark(self, position: str) -> None:
        """Risincronizzazione a mano: segna il cancello chiuso o aperto, senza impulsi."""
        self._cancel_timer()
        self._clear_alarm()
        self.motion = IDLE
        self.pos = position
        self.blocked = position == OPEN
        self.partial_mode = False
        self._notify()

    # ------------------------------------------------------------------
    # Lettura per le entita'
    # ------------------------------------------------------------------
    @property
    def is_opening(self) -> bool:
        return self.motion == OPENING

    @property
    def is_closing(self) -> bool:
        return self.motion == CLOSING

    @property
    def is_closed(self) -> bool:
        return self.pos == CLOSED and self.motion == IDLE

    @property
    def position(self) -> int | None:
        """Posizione stimata: 0 chiuso, la posizione del pedonale, 100 aperto del tutto."""
        if self.motion == IDLE and self.pos == CLOSED:
            return 0
        if self.motion != IDLE or self.pos == OPEN:
            return self.partial_position if self.partial_mode else 100
        return None  # fermo a meta' corsa: non lo sappiamo

    @property
    def phase(self) -> str:
        if self.motion == OPENING:
            return "opening_partial" if self.partial_mode else "opening"
        if self.motion == CLOSING:
            return "closing"
        if self.motion == PAUSE:
            return "pause"
        if self.pos == PARTIAL:
            return "stopped"
        if self.pos == OPEN:
            return "open_blocked" if self.blocked else "open"
        return "closed"
