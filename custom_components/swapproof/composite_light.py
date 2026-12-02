"""Luce composita: una sola luce che comanda piu' lampade (e, se c'e', uno switch di alimentazione).

Tre modi:

* ``uniform``: la percentuale va uguale a tutte le lampade dimmerabili.
* ``cascade``: la percentuale e' sul totale e le lampade si accendono una dopo l'altra.
  Con 4 lampade uguali, 0-25% porta la prima da 0 a 100%, 25-50% la seconda, e cosi' via.
  Con pesi diversi (lampade di potenza diversa) i tratti sono proporzionali ai pesi.
* ``steps``: lampade solo accese/spente, che insieme diventano una luce dimmerabile: ogni
  lampada e' un gradino (2 lampade: 0, 50, 100%; 4 lampade: 0, 25, 50, 75, 100%).

Lo stato letto e' la media (pesata) del livello delle lampade, quindi coincide con la
percentuale chiesta. Con lo switch di alimentazione: si accende lo switch, si aspetta che le
lampade tornino disponibili (al massimo ``power_timeout`` secondi) e poi si applica la
luminosita'; per spegnere basta togliere corrente. Con ``power_off_delay`` (minuti) lo spegnimento
spegne le lampade e toglie corrente solo dopo il ritardo: se si riaccende prima, le lampade sono
gia' collegate e rispondono subito.

Effetti (scelti dal menu "effetto" della luce):

* ``Alba``: parte dall'1% e sale piano fino al livello finale in ``sunrise_minutes``.
* ``Tramonto``: scende piano dal livello attuale e alla fine spegne, in ``sunset_minutes``.
* ``Avviso``: lampeggia ``alert_flashes`` volte e poi torna com'era (anche spenta).

Un qualsiasi comando manuale ferma l'effetto e lascia la luce com'e' in quel momento.
Se qualcuno toglie corrente (per esempio il pulsante del Shelly) l'effetto si ferma da solo.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_ALERT_FLASHES,
    DEFAULT_SUNRISE_LEVEL,
    DEFAULT_SUNRISE_MINUTES,
    DEFAULT_SUNSET_MINUTES,
    EFFECT_ALERT,
    EFFECT_SUNRISE,
    EFFECT_SUNSET,
    EFFECTS,
    LIGHT_CASCADE,
    LIGHT_STEPS,
    LIGHT_UNIFORM,
    P_ALERT_FLASHES,
    P_LAMPS,
    P_LIGHT_MODE,
    P_POWER_OFF_DELAY,
    P_POWER_SWITCH,
    P_POWER_TIMEOUT,
    P_SUNRISE_LEVEL,
    P_SUNRISE_MINUTES,
    P_SUNSET_MINUTES,
    P_WEIGHTS,
)
from .source import resolve_source

_LOGGER = logging.getLogger(__name__)

# Effetti: livello di partenza dell'alba (le lampade lavorano a passi interi dell'1%), tempo
# minimo tra due passi (per non inondare le lampade di comandi), durata di un lampeggio e
# transizione massima chiesta alle lampade (gli Shelly arrivano a 5 s).
EFFECT_START_LEVEL = 1.0
EFFECT_MIN_STEP_SECONDS = 2.0
FLASH_ON_SECONDS = 0.4
FLASH_OFF_SECONDS = 0.4
TRANSITION_MAX_SECONDS = 5.0

# Modi colore di una lampada che la rendono "a colori" (la temperatura e' un modo a parte).
COLOR_MODES = frozenset({"hs", "rgb", "rgbw", "rgbww", "xy"})

# Colore: ("ct", kelvin) oppure ("hs", tinta, saturazione).
Color = tuple


@dataclass(frozen=True)
class Capabilities:
    """Cosa sanno fare tutte le lampade insieme: temperatura e/o colore."""

    ct: bool = False
    color: bool = False
    min_kelvin: int | None = None
    max_kelvin: int | None = None


# ----------------------------------------------------------------------
# Calcoli (funzioni pure)
# ----------------------------------------------------------------------
def cascade_levels(total: float, weights: list[float]) -> list[float]:
    """Livello (0-100) di ogni lampada quando il totale e' ``total`` (0-100)."""
    weight_sum = sum(weights)
    levels: list[float] = []
    start = 0.0
    for weight in weights:
        span = 100.0 * weight / weight_sum
        levels.append(max(0.0, min(100.0, (total - start) / span * 100.0)))
        start += span
    return levels


def steps_on_count(total: float, weights: list[float]) -> int:
    """Quante lampade accendere (le prime) per avvicinarsi a ``total``: almeno una se total > 0."""
    if total <= 0:
        return 0
    weight_sum = sum(weights)
    cumulative = 0.0
    best = 1
    best_diff = None
    for count, weight in enumerate(weights, start=1):
        cumulative += weight
        diff = abs(100.0 * cumulative / weight_sum - total)
        # A parita' di distanza vince il gradino piu' alto.
        if best_diff is None or diff <= best_diff:
            best, best_diff = count, diff
    return best


def dim_percent(level: float) -> int:
    """Percentuale intera per una lampada dimmerabile: 0 = spenta, altrimenti almeno 1.

    Le lampade (per esempio gli Shelly RGBW2) lavorano a passi interi dell'1%: un valore sotto
    non accenderebbe nulla, anche se la lampada risulta "accesa".
    """
    if level <= 0:
        return 0
    return max(1, min(100, round(level)))


# ----------------------------------------------------------------------
class CompositeLightController:
    """Stato e comandi di una luce composita."""

    def __init__(self, hass: HomeAssistant, entry_id: str, recipe: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.recipe = recipe
        params = recipe["params"]
        self.mode: str = params.get(P_LIGHT_MODE, LIGHT_UNIFORM)
        self._src_switch: str | None = params.get(P_POWER_SWITCH)
        self._src_lamps: list[str] = list(params.get(P_LAMPS, []))
        count = len(self._src_lamps)
        weights = [float(w) for w in params.get(P_WEIGHTS) or []]
        if len(weights) != count or any(w <= 0 for w in weights):
            weights = [1.0] * count
        self.weights = weights
        self.power_timeout = float(params.get(P_POWER_TIMEOUT, 15))
        # Ritardo (secondi) tra "tutte le lampade spente" e "tolgo corrente"; 0 = subito.
        self.power_off_delay = max(0.0, float(params.get(P_POWER_OFF_DELAY, 0))) * 60.0
        self.power_off_at: datetime | None = None  # quando toglie corrente (None = non programmato)
        self._cut_unsub: CALLBACK_TYPE | None = None
        self._restored_off_at: datetime | None = None
        self.sunrise_minutes = float(params.get(P_SUNRISE_MINUTES, DEFAULT_SUNRISE_MINUTES))
        self.sunrise_level = float(params.get(P_SUNRISE_LEVEL, DEFAULT_SUNRISE_LEVEL))
        self.sunset_minutes = float(params.get(P_SUNSET_MINUTES, DEFAULT_SUNSET_MINUTES))
        self.alert_flashes = int(params.get(P_ALERT_FLASHES, DEFAULT_ALERT_FLASHES))
        self.effect: str | None = None  # effetto in corso (None = nessuno)
        self._effect_task: asyncio.Task[None] | None = None
        self._freeze_last = False  # durante Tramonto/Avviso l'ultima luminosita' non cambia
        self._ending = False  # l'effetto sta chiudendo: lo spegnimento finale non lo ferma
        self.last_color: Color | None = None  # ultimo colore/temperatura usato (se le lampade ce l'hanno)
        # Capacita' di ogni lampada (per posizione): (temperatura, colore, kelvin min, kelvin max).
        # Si ricordano anche quando la lampada non risponde (senza corrente).
        self._lamp_caps: dict[int, tuple[bool, bool, int | None, int | None]] = {}
        self._restored_caps: Capabilities | None = None

        self._switch_id: str | None = None
        self._lamp_ids: list[str | None] = []
        self.last_percent = 100.0
        self._busy = False
        self.powering = False
        self._lock = asyncio.Lock()
        self._ready: asyncio.Future[bool] | None = None
        self._unsub_states: CALLBACK_TYPE | None = None
        self._unsub_registry: CALLBACK_TYPE | None = None
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------------
    # Ciclo di vita
    # ------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        self._track()
        self._refresh_caps()
        self._unsub_registry = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_event
        )
        total = self.percent
        if total and total > 0:
            self.last_percent = total
        self.sync_power_cut()

    @callback
    def async_stop(self) -> None:
        self._cancel_power_cut()
        if self._effect_task is not None and not self._effect_task.done():
            self._effect_task.cancel()
        if self._unsub_states is not None:
            self._unsub_states()
            self._unsub_states = None
        if self._unsub_registry is not None:
            self._unsub_registry()
            self._unsub_registry = None
        if self._ready is not None and not self._ready.done():
            self._ready.set_result(False)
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
        self._switch_id = resolve_source(self.hass, self._src_switch)
        self._lamp_ids = [resolve_source(self.hass, src) for src in self._src_lamps]
        watched = [i for i in [self._switch_id, *self._lamp_ids] if i]
        self._unsub_states = async_track_state_change_event(self.hass, watched, self._state_event)

    @callback
    def _registry_event(self, event: Event) -> None:
        tracked = {self._switch_id, *self._lamp_ids}
        data = event.data
        if data.get("entity_id") in tracked or data.get("old_entity_id") in tracked:
            self._track()
            self._notify()

    @callback
    def _state_event(self, _event: Event) -> None:
        self._refresh_caps()
        if not self._busy and not self._freeze_last:
            total = self.percent
            if total and total > 0 and self.is_on:
                self.last_percent = total
                self._remember_color()
        if self._ready is not None and not self._ready.done() and self._lamps_ready():
            self._ready.set_result(True)
        self._stop_effect_if_power_lost()
        self.sync_power_cut()
        self._notify()

    # ------------------------------------------------------------------
    # Ritardo prima di togliere corrente
    # ------------------------------------------------------------------
    @callback
    def _cancel_power_cut(self) -> None:
        if self._cut_unsub is not None:
            self._cut_unsub()
            self._cut_unsub = None
        self.power_off_at = None

    def _lamps_all_off(self) -> bool:
        """Tutte le lampade rispondono e sono spente (una non disponibile o sconosciuta no)."""
        return all(self._state(i) == STATE_OFF for i in self._lamp_ids if i)

    @callback
    def sync_power_cut(self) -> None:
        """Con il ritardo: corrente data e lampade tutte spente = programma il taglio; altrimenti lo annulla.

        Non fa nulla mentre un comando o un effetto e' in corso: lo richiama chi finisce.
        """
        if self.power_off_delay <= 0 or not self._switch_id:
            self._cancel_power_cut()
            return
        task = self._effect_task
        if self._busy or self.powering or (task is not None and not task.done()):
            return
        if self._state(self._switch_id) != STATE_ON:
            self._cancel_power_cut()
            return
        if not self._lamps_all_off():
            if any(self._state(i) == STATE_ON for i in self._lamp_ids if i):
                self._restored_off_at = None  # qualcuno l'ha accesa: il vecchio orario non vale piu'
            self._cancel_power_cut()
            return
        if self._cut_unsub is not None:
            return
        delay = self.power_off_delay
        if self._restored_off_at is not None:  # dopo un riavvio: il tempo gia' passato conta
            delay = max(0.0, (self._restored_off_at - dt_util.utcnow()).total_seconds())
            self._restored_off_at = None
        self.power_off_at = dt_util.utcnow() + timedelta(seconds=delay)
        self._cut_unsub = async_call_later(self.hass, delay, self._power_cut_due)

    @callback
    def restore_power_cut(self, value: Any) -> None:
        """Dopo un riavvio riprende l'orario in cui si doveva togliere corrente."""
        parsed = dt_util.parse_datetime(value) if isinstance(value, str) else None
        if parsed is None:
            return
        self._restored_off_at = dt_util.as_utc(parsed)
        self.sync_power_cut()

    @callback
    def _power_cut_due(self, _now: Any) -> None:
        self._cut_unsub = None
        self.hass.async_create_task(self._cut_power())

    async def _cut_power(self) -> None:
        async with self._lock:
            self.power_off_at = None
            if (
                self.power_off_delay > 0
                and self._switch_id
                and self._state(self._switch_id) == STATE_ON
                and self._lamps_all_off()
            ):
                await self._call("switch", "turn_off", {ATTR_ENTITY_ID: self._switch_id})
            self._notify()

    @callback
    def _stop_effect_if_power_lost(self) -> None:
        """Se qualcuno toglie corrente mentre un effetto e' in corso, l'effetto finisce."""
        task = self._effect_task
        if task is None or task.done() or self.powering or self._ending:
            return
        switch_off = bool(self._switch_id) and self._state(self._switch_id) != STATE_ON
        if switch_off or not self.available:
            task.cancel()

    def _state(self, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        return state.state if state is not None else None

    def _lamps_ready(self) -> bool:
        return all(
            (state := self._state(i)) is not None and state != STATE_UNAVAILABLE
            for i in self._lamp_ids
            if i
        )

    # ------------------------------------------------------------------
    # Colore e temperatura
    # ------------------------------------------------------------------
    @callback
    def _refresh_caps(self) -> None:
        """Aggiorna le capacita' delle lampade che rispondono."""
        for index, entity_id in enumerate(self._lamp_ids):
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if state is None or state.state == STATE_UNAVAILABLE:
                continue
            if not entity_id.startswith("light."):
                self._lamp_caps[index] = (False, False, None, None)
                continue
            modes = set(state.attributes.get("supported_color_modes") or [])
            self._lamp_caps[index] = (
                "color_temp" in modes,
                bool(modes & COLOR_MODES),
                state.attributes.get("min_color_temp_kelvin"),
                state.attributes.get("max_color_temp_kelvin"),
            )

    @callback
    def restore_capabilities(self, attributes: Any) -> None:
        """Riprende le capacita' dall'ultimo stato salvato (le lampade senza corrente non le dicono)."""
        modes = set(attributes.get("supported_color_modes") or [])
        self._restored_caps = Capabilities(
            "color_temp" in modes,
            bool(modes & COLOR_MODES),
            attributes.get("min_color_temp_kelvin"),
            attributes.get("max_color_temp_kelvin"),
        )

    @property
    def capabilities(self) -> Capabilities:
        """Quello che sanno fare tutte le lampade insieme."""
        indexes = [i for i, entity_id in enumerate(self._lamp_ids) if entity_id]
        if indexes and all(i in self._lamp_caps for i in indexes):
            caps = [self._lamp_caps[i] for i in indexes]
            ct = all(c[0] for c in caps)
            color = all(c[1] for c in caps)
            min_k = max((c[2] for c in caps if c[2]), default=None)
            max_k = min((c[3] for c in caps if c[3]), default=None)
            if ct and min_k and max_k and min_k > max_k:
                ct = False  # i campi delle lampade non si sovrappongono
            return Capabilities(ct, color, min_k, max_k)
        return self._restored_caps or Capabilities()

    def _lit_attributes(self) -> Any:
        """Attributi della prima lampada accesa (None se nessuna lo e')."""
        for entity_id in self._lamp_ids:
            state = self.hass.states.get(entity_id) if entity_id else None
            if state is not None and state.state == STATE_ON:
                return state.attributes
        return None

    @property
    def color_mode(self) -> str | None:
        """'color_temp' o 'hs' secondo la prima lampada accesa (None se non si sa)."""
        attrs = self._lit_attributes()
        mode = attrs.get("color_mode") if attrs else None
        if mode == "color_temp":
            return "color_temp"
        if mode in COLOR_MODES:
            return "hs"
        return None

    @property
    def color_temp_kelvin(self) -> int | None:
        attrs = self._lit_attributes()
        return attrs.get("color_temp_kelvin") if attrs else None

    @property
    def hs_color(self) -> tuple[float, float] | None:
        attrs = self._lit_attributes()
        value = attrs.get("hs_color") if attrs else None
        return (value[0], value[1]) if value else None

    @callback
    def _remember_color(self) -> None:
        """Ricorda il colore o la temperatura con cui sono accese le lampade."""
        caps = self.capabilities
        if self.color_mode == "color_temp" and caps.ct and self.color_temp_kelvin:
            self.last_color = ("ct", int(self.color_temp_kelvin))
        elif self.color_mode == "hs" and caps.color and self.hs_color:
            self.last_color = ("hs", self.hs_color[0], self.hs_color[1])

    def _color_data(self, color: Color | None) -> dict[str, Any]:
        """Dati del servizio per un colore, solo se tutte le lampade lo sanno fare."""
        if not color:
            return {}
        caps = self.capabilities
        if color[0] == "ct" and caps.ct:
            return {"color_temp_kelvin": int(color[1])}
        if color[0] == "hs" and caps.color:
            return {"hs_color": [color[1], color[2]]}
        return {}

    # ------------------------------------------------------------------
    # Lettura
    # ------------------------------------------------------------------
    def lamp_level(self, index: int) -> float:
        """Livello 0-100 di una lampada (0 se spenta o non disponibile)."""
        entity_id = self._lamp_ids[index] if index < len(self._lamp_ids) else None
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state != STATE_ON:
            return 0.0
        if self.mode == LIGHT_STEPS:
            return 100.0
        brightness = state.attributes.get("brightness")
        if brightness is None:  # lampada accesa senza luminosita': la contiamo piena
            return 100.0
        return max(0.0, min(100.0, float(brightness) / 255.0 * 100.0))

    @property
    def levels(self) -> list[float]:
        return [self.lamp_level(i) for i in range(len(self._src_lamps))]

    @property
    def percent(self) -> float | None:
        """Percentuale totale: media pesata del livello delle lampade."""
        if not self._src_lamps:
            return None
        weight_sum = sum(self.weights)
        return sum(w * lvl for w, lvl in zip(self.weights, self.levels)) / weight_sum

    @property
    def available(self) -> bool:
        if self._switch_id:
            state = self._state(self._switch_id)
            return state is not None and state != STATE_UNAVAILABLE
        return any(
            (state := self._state(i)) is not None and state != STATE_UNAVAILABLE
            for i in self._lamp_ids
            if i
        )

    @property
    def is_on(self) -> bool:
        if self.powering:
            return True
        if self._switch_id and self._state(self._switch_id) != STATE_ON:
            return False
        return any(level > 0 for level in self.levels)

    @property
    def brightness(self) -> int | None:
        """Luminosita' 1-255 (None se spenta)."""
        total = self.percent
        if not self.is_on or total is None:
            return None
        return max(1, min(255, round(total / 100.0 * 255.0)))

    # ------------------------------------------------------------------
    # Comandi
    # ------------------------------------------------------------------
    def _targets(self, total: float) -> list[tuple[str, float]]:
        """(entity_id, livello 0-100) per ogni lampada raggiungibile."""
        if self.mode == LIGHT_CASCADE:
            levels = cascade_levels(total, self.weights)
        elif self.mode == LIGHT_STEPS:
            count = steps_on_count(total, self.weights)
            levels = [100.0 if i < count else 0.0 for i in range(len(self.weights))]
        else:
            levels = [total] * len(self.weights)
        return [(eid, lvl) for eid, lvl in zip(self._lamp_ids, levels) if eid]

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        await self.hass.services.async_call(domain, service, data, blocking=True)

    async def _apply(
        self, total: float, transition: float | None = None, color: Color | None = None
    ) -> None:
        calls = []
        for entity_id, level in self._targets(total):
            domain = entity_id.split(".", 1)[0]
            state = self._state(entity_id)
            # Una lampada che si sta accendendo prende il colore chiesto, o l'ultimo usato, cosi'
            # tutte le lampade accese hanno lo stesso colore. Una gia' accesa lo tiene.
            lamp_color = self._color_data(color or (self.last_color if state != STATE_ON else None))
            if self.mode == LIGHT_STEPS:
                wanted = STATE_ON if level > 0 else STATE_OFF
                if state == wanted and not (color and level > 0 and domain == "light"):
                    continue
                data = {ATTR_ENTITY_ID: entity_id}
                if level > 0 and domain == "light":
                    data.update(lamp_color)
                calls.append(self._call(domain, "turn_on" if level > 0 else "turn_off", data))
                continue
            percent = dim_percent(level)
            if percent == 0:
                if state in (STATE_OFF, STATE_UNAVAILABLE, None):
                    continue
                calls.append(self._call(domain, "turn_off", {ATTR_ENTITY_ID: entity_id}))
            else:
                data = {ATTR_ENTITY_ID: entity_id, "brightness_pct": percent, **lamp_color}
                if transition:
                    # Le lampade che non la supportano la ignorano (lo fa HA).
                    data["transition"] = round(min(transition, TRANSITION_MAX_SECONDS), 1)
                calls.append(self._call(domain, "turn_on", data))
        results = await asyncio.gather(*calls, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def _power_up(self) -> bool:
        """Se c'e' lo switch di alimentazione ed e' spento: dà corrente e attende le lampade.

        Va chiamata con il lucchetto preso. Chi la chiama azzera ``powering`` quando ha finito.
        Ritorna True se ha dato corrente: le lampade ripartono dal loro colore di default, quindi
        va rimesso quello ricordato.
        """
        self._cancel_power_cut()
        if self._switch_id and self._state(self._switch_id) != STATE_ON:
            self.powering = True
            self._notify()
            await self._call("switch", "turn_on", {ATTR_ENTITY_ID: self._switch_id})
            await self._wait_lamps()
            return True
        return False

    async def _off(self) -> None:
        """Spegne (lucchetto gia' preso): toglie corrente, o spegne le lampade se non c'e' lo switch
        (o se c'e' il ritardo prima di togliere corrente)."""
        if self._switch_id and self.power_off_delay <= 0:
            await self._call("switch", "turn_off", {ATTR_ENTITY_ID: self._switch_id})
            return
        # Senza switch, o con il ritardo: si spengono le lampade (la corrente la toglie sync_power_cut).
        calls = []
        for entity_id in self._lamp_ids:
            if entity_id and self._state(entity_id) not in (STATE_OFF, STATE_UNAVAILABLE, None):
                calls.append(
                    self._call(entity_id.split(".", 1)[0], "turn_off", {ATTR_ENTITY_ID: entity_id})
                )
        results = await asyncio.gather(*calls, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def _wait_lamps(self) -> None:
        """Dopo aver dato corrente: attende (al massimo power_timeout) che le lampade rispondano."""
        if self._lamps_ready() or self.power_timeout <= 0:
            return
        future: asyncio.Future[bool] = self.hass.loop.create_future()
        self._ready = future

        @callback
        def _timeout(_now: Any) -> None:
            if not future.done():
                _LOGGER.warning(
                    "Luce %s: le lampade non sono tornate disponibili entro %s s",
                    self.recipe.get("name"),
                    self.power_timeout,
                )
                future.set_result(False)

        cancel = async_call_later(self.hass, timedelta(seconds=self.power_timeout), _timeout)
        try:
            await future
        finally:
            cancel()
            self._ready = None

    async def async_turn_on(
        self, percent: float | None = None, color: Color | None = None
    ) -> None:
        """Accende (con una percentuale 1-100, o con l'ultima usata). Ferma l'effetto in corso.

        ``color`` e' ("ct", kelvin) o ("hs", tinta, saturazione): va a tutte le lampade.
        """
        if percent is None and color is None and self.is_on:
            return  # gia' accesa: nessun comando
        await self._cancel_effect()
        if percent is not None:
            target = percent
        elif self.is_on and self.percent:
            target = self.percent  # solo il colore cambia: la luminosita' resta
        else:
            target = self.last_percent
        target = max(1.0, min(100.0, target))
        async with self._lock:
            self._busy = True
            try:
                powered = await self._power_up()
                await self._apply(
                    target, color=color or (self.last_color if powered else None)
                )
                self.last_percent = target
                if self._color_data(color):
                    self.last_color = color
            finally:
                self._busy = False
                self.powering = False
                self._notify()

    async def async_turn_off(self) -> None:
        """Spegne: con lo switch di alimentazione toglie corrente, altrimenti spegne le lampade."""
        await self._cancel_effect()
        async with self._lock:
            self._busy = True
            try:
                await self._off()
            finally:
                self._busy = False
                self.sync_power_cut()
                self._notify()

    # ------------------------------------------------------------------
    # Effetti
    # ------------------------------------------------------------------
    async def _cancel_effect(self) -> None:
        """Ferma l'effetto in corso (se c'e') e attende che abbia finito."""
        task = self._effect_task
        if task is None or task.done():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._effect_finished(task)

    @callback
    def _effect_finished(self, task: asyncio.Task[None]) -> None:
        """L'effetto e' finito (o e' stato fermato): azzera lo stato. Si puo' chiamare piu' volte."""
        if self._effect_task is not task:
            return
        self._effect_task = None
        self.effect = None
        self.powering = False
        self._freeze_last = False
        self._ending = False
        self.sync_power_cut()
        self._notify()

    async def async_start_effect(self, effect: str, percent: float | None = None) -> None:
        """Avvia un effetto in sottofondo e ritorna subito.

        ``percent`` (da ``brightness`` di ``light.turn_on``) e' il livello finale dell'Alba.
        """
        if effect not in EFFECTS:
            raise ValueError(f"Effetto sconosciuto: {effect}")
        await self._cancel_effect()
        # Com'e' la luce adesso (prima di darle corrente): Tramonto e Avviso partono da qui.
        was_on = self.is_on
        # Fino a quando l'effetto ha preparato la luce, un cambio di stato non lo deve fermare.
        self.powering = True
        self.effect = effect
        self._notify()
        task = self.hass.async_create_background_task(
            self._run_effect(effect, percent, was_on),
            f"swapproof {self.recipe.get('name')} {effect}",
        )
        self._effect_task = task
        task.add_done_callback(self._effect_finished)

    async def _run_effect(self, effect: str, percent: float | None, was_on: bool) -> None:
        try:
            async with self._lock:
                if effect == EFFECT_SUNRISE:
                    await self._sunrise(percent)
                elif effect == EFFECT_SUNSET:
                    await self._sunset(was_on)
                else:
                    await self._alert(was_on)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - un effetto che fallisce non deve rompere altro
            _LOGGER.exception(
                "Luce %s: effetto %s interrotto da un errore", self.recipe.get("name"), effect
            )

    async def _sleep(self, seconds: float) -> None:
        """Attesa che segue l'orologio di HA (e quindi i test con il tempo finto)."""
        future: asyncio.Future[None] = self.hass.loop.create_future()

        @callback
        def _done(_now: Any) -> None:
            if not future.done():
                future.set_result(None)

        cancel = async_call_later(self.hass, timedelta(seconds=seconds), _done)
        try:
            await future
        finally:
            cancel()

    @staticmethod
    def _ramp(start: float, end: float, duration: float) -> tuple[int, float]:
        """Quanti passi e quanti secondi tra uno e l'altro per andare da start a end."""
        steps = int(round(abs(end - start)))
        steps = max(1, min(steps, int(duration // EFFECT_MIN_STEP_SECONDS)))
        return steps, duration / steps

    async def _sunrise(self, percent: float | None) -> None:
        end = max(EFFECT_START_LEVEL, min(100.0, percent if percent is not None else self.sunrise_level))
        duration = max(self.sunrise_minutes * 60.0, 1.0)
        try:
            powered = await self._power_up()
            await self._apply(EFFECT_START_LEVEL, color=self.last_color if powered else None)
        finally:
            self.powering = False
        steps, interval = self._ramp(EFFECT_START_LEVEL, end, duration)
        for i in range(1, steps + 1):
            level = EFFECT_START_LEVEL + (end - EFFECT_START_LEVEL) * i / steps
            await self._apply(level, transition=interval)
            if i < steps:
                await self._sleep(interval)
        self.last_percent = end

    async def _sunset(self, was_on: bool) -> None:
        self.powering = False
        if not was_on:
            return  # niente da spegnere
        start = max(EFFECT_START_LEVEL, self.percent or self.last_percent)
        self.last_percent = start  # dopo il tramonto la luce si riaccende com'era prima
        self._freeze_last = True
        duration = max(self.sunset_minutes * 60.0, 1.0)
        steps, interval = self._ramp(start, EFFECT_START_LEVEL, duration)
        for i in range(1, steps + 1):
            level = start + (EFFECT_START_LEVEL - start) * i / steps
            await self._apply(level, transition=interval)
            await self._sleep(interval)
        self._ending = True
        await self._off()

    async def _alert(self, was_on: bool) -> None:
        prior =max(EFFECT_START_LEVEL, self.percent or self.last_percent) if was_on else None
        self._freeze_last = True
        try:
            powered = await self._power_up()
        finally:
            self.powering = False
        for n in range(max(1, self.alert_flashes)):
            await self._apply(100.0, color=self.last_color if powered and n == 0 else None)
            await self._sleep(FLASH_ON_SECONDS)
            await self._apply(0.0)
            await self._sleep(FLASH_OFF_SECONDS)
        if prior is not None:
            await self._apply(prior)
        else:
            self._ending = True
            await self._off()
