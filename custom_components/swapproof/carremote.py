"""CarRemote: riceve dall'app Android nomi e ID dei webhook, solo per poterli copiare.

Flusso (deciso con Marco):
1. In HA si preme "Sincronizza": SwapProof registra il webhook di sincronizzazione e resta in attesa
   10 minuti.
2. Dall'app si preme "Sincronizza con Home Assistant": arriva l'elenco dei pulsanti con i loro ID.
   Alla prima sincronizzazione riuscita l'attesa si chiude da sola.
3. Per ogni pulsante nasce un sensore (stato = ID) nel dispositivo. Dopo 1 ora, o al riavvio di HA,
   i sensori spariscono e la loro cronologia viene cancellata.

Gli ID non vengono mai scritti nella configurazione, solo tenuti in memoria. Fuori dall'attesa il
webhook non esiste: HA risponde 200 senza corpo, e l'app lo riconosce dalla mancanza di
`{"carremote": "ok"}`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (
    CARREMOTE_KEEP_SECONDS,
    CARREMOTE_MAX_BUTTONS,
    CARREMOTE_WAIT_SECONDS,
    DOMAIN,
    P_SYNC_ID,
    RECIPE_KEY,
    RECIPE_PARAMS,
)

_LOGGER = logging.getLogger(__name__)

_ICON = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
_MAX_NAME = 60
_MAX_ID = 300


@dataclass(frozen=True)
class CapturedButton:
    """Un pulsante dell'app, come arriva nella sincronizzazione."""

    name: str
    webhook_id: str
    icon: str | None = None

    @property
    def path(self) -> str:
        """Percorso (o indirizzo completo, se l'app ha un pulsante su un altro server)."""
        if self.webhook_id.startswith(("http://", "https://")):
            return self.webhook_id
        return f"/api/webhook/{self.webhook_id}"


def parse_payload(data: Any) -> list[CapturedButton]:
    """Controlla il JSON dell'app. Lancia ValueError se non e' nel formato atteso."""
    if not isinstance(data, dict):
        raise ValueError("not_an_object")
    items = data.get("buttons")
    if not isinstance(items, list) or not 1 <= len(items) <= CARREMOTE_MAX_BUTTONS:
        raise ValueError("buttons")
    seen: dict[str, int] = {}
    result: list[CapturedButton] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("button")
        name, webhook_id = item.get("name"), item.get("id")
        if not isinstance(name, str) or not isinstance(webhook_id, str):
            raise ValueError("button")
        name = name.strip()[:_MAX_NAME] or "Pulsante"
        webhook_id = webhook_id.strip()
        if not webhook_id or len(webhook_id) > _MAX_ID or any(c.isspace() for c in webhook_id):
            raise ValueError("id")
        count = seen.get(name.casefold(), 0) + 1
        seen[name.casefold()] = count
        if count > 1:
            name = f"{name} {count}"
        icon = item.get("icon")
        result.append(
            CapturedButton(
                name=name,
                webhook_id=webhook_id,
                icon=f"mdi:{icon}" if isinstance(icon, str) and _ICON.fullmatch(icon) else None,
            )
        )
    return result


class CarRemoteController:
    """Attesa della sincronizzazione e ID catturati (solo in memoria)."""

    available = True

    def __init__(self, hass: HomeAssistant, entry_id: str, recipe: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.key: str = recipe[RECIPE_KEY]
        self.sync_id: str = recipe[RECIPE_PARAMS][P_SYNC_ID]
        self.waiting_until: datetime | None = None
        self.last_sync: datetime | None = None
        self.expires_at: datetime | None = None
        self.buttons: list[CapturedButton] = []
        self._generation = 0
        self._entities: list[Any] = []
        self._registered = False
        self._listeners: set[CALLBACK_TYPE] = set()
        self._unsub_wait: CALLBACK_TYPE | None = None
        self._unsub_keep: CALLBACK_TYPE | None = None
        self._sensor_adder: Callable[[list[Any]], None] | None = None
        self.make_sensor: Callable[[int, int, CapturedButton], Any] | None = None

    # ----- ascoltatori delle entita' ---------------------------------------
    @callback
    def add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def set_sensor_adder(
        self,
        adder: Callable[[list[Any]], None],
        make_sensor: Callable[[int, int, CapturedButton], Any],
    ) -> None:
        """La piattaforma sensor dice come aggiungere (e creare) i sensori degli ID."""
        self._sensor_adder = adder
        self.make_sensor = make_sensor

    @property
    def waiting(self) -> bool:
        return self.waiting_until is not None

    @property
    def _unique_prefix(self) -> str:
        return f"{self.entry_id}_{self.key}_btn_"

    # ----- ciclo di vita ----------------------------------------------------
    @callback
    def async_start(self) -> None:
        """Toglie gli ID rimasti da un'esecuzione precedente (riavvio di HA)."""
        registry = er.async_get(self.hass)
        leftovers = [
            e
            for e in er.async_entries_for_config_entry(registry, self.entry_id)
            if e.platform == DOMAIN and (e.unique_id or "").startswith(self._unique_prefix)
        ]
        entity_ids = [e.entity_id for e in leftovers]
        for e in leftovers:
            registry.async_remove(e.entity_id)
        self._purge_history(entity_ids)

    @callback
    def async_stop(self) -> None:
        """Scarico della entry: chiude l'attesa e dimentica gli ID."""
        self._cancel_wait()
        if self._unsub_keep is not None:
            self._unsub_keep()
            self._unsub_keep = None
        registry = er.async_get(self.hass)
        entity_ids = []
        for entity in self._entities:
            if entity.entity_id and registry.async_get(entity.entity_id) is not None:
                entity_ids.append(entity.entity_id)
                registry.async_remove(entity.entity_id)
        self._entities = []
        self.buttons = []
        self._purge_history(entity_ids)

    # ----- attesa -----------------------------------------------------------
    @callback
    def async_wait(self) -> None:
        """Apre il webhook di sincronizzazione per 10 minuti."""
        if self._unsub_wait is not None:
            self._unsub_wait()
        if not self._registered:
            webhook.async_register(
                self.hass,
                DOMAIN,
                "SwapProof CarRemote",
                self.sync_id,
                self._handle,
                local_only=False,
                allowed_methods=["POST"],
            )
            self._registered = True
        self.waiting_until = dt_util.utcnow() + timedelta(seconds=CARREMOTE_WAIT_SECONDS)
        self._unsub_wait = async_call_later(self.hass, CARREMOTE_WAIT_SECONDS, self._wait_timeout)
        self._notify()

    @callback
    def async_cancel_wait(self) -> None:
        self._cancel_wait()
        self._notify()

    @callback
    def _cancel_wait(self) -> None:
        if self._unsub_wait is not None:
            self._unsub_wait()
            self._unsub_wait = None
        if self._registered:
            webhook.async_unregister(self.hass, self.sync_id)
            self._registered = False
        self.waiting_until = None

    @callback
    def _wait_timeout(self, _now: datetime) -> None:
        self._unsub_wait = None
        self._cancel_wait()
        self._notify()

    # ----- arrivo degli ID --------------------------------------------------
    async def _handle(
        self, hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        try:
            buttons = parse_payload(await request.json())
        except ValueError as err:  # include l'errore di json.loads
            return web.json_response({"carremote": "error", "reason": str(err)}, status=400)
        await self._capture(buttons)
        _LOGGER.info("CarRemote: ricevuti %d pulsanti", len(buttons))
        return web.json_response({"carremote": "ok", "received": len(buttons)})

    async def _capture(self, buttons: list[CapturedButton]) -> None:
        await self._clear_entities()
        self._cancel_wait()  # la finestra si chiude alla prima sincronizzazione riuscita
        now = dt_util.utcnow()
        self.buttons = buttons
        self.last_sync = now
        self.expires_at = now + timedelta(seconds=CARREMOTE_KEEP_SECONDS)
        self._generation += 1
        if self._unsub_keep is not None:
            self._unsub_keep()
        self._unsub_keep = async_call_later(self.hass, CARREMOTE_KEEP_SECONDS, self._keep_timeout)
        if self._sensor_adder is not None and self.make_sensor is not None:
            self._entities = [
                self.make_sensor(self._generation, index, button)
                for index, button in enumerate(buttons)
            ]
            self._sensor_adder(self._entities)
        self._notify()

    # ----- scadenza ---------------------------------------------------------
    @callback
    def _keep_timeout(self, _now: datetime) -> None:
        self._unsub_keep = None
        self.hass.async_create_task(self.async_forget())

    async def async_forget(self) -> None:
        """Dimentica gli ID (scadenza di 1 ora)."""
        await self._clear_entities()
        self.buttons = []
        self.expires_at = None
        self._notify()

    async def _clear_entities(self) -> None:
        """Toglie i sensori degli ID, il loro registro e la loro cronologia."""
        registry = er.async_get(self.hass)
        entity_ids: list[str] = []
        for entity in self._entities:
            entity_id = entity.entity_id
            if entity_id:
                entity_ids.append(entity_id)
            await entity.async_remove()
            if entity_id and registry.async_get(entity_id) is not None:
                registry.async_remove(entity_id)
        self._entities = []
        self._purge_history(entity_ids)

    @callback
    def _purge_history(self, entity_ids: list[str]) -> None:
        """Cancella dallo storico gli stati di quelle entita' (contenevano gli ID)."""
        if not entity_ids:
            return

        async def purge(_hass: HomeAssistant) -> None:
            if self.hass.services.has_service("recorder", "purge_entities"):
                await self.hass.services.async_call(
                    "recorder",
                    "purge_entities",
                    {"entity_id": entity_ids, "keep_days": 0},
                )

        async_at_started(self.hass, purge)


# ----- QR di sincronizzazione ---------------------------------------------
def qr_text(sync_id: str, server: str | None) -> str:
    """Testo del QR: carremote://sync?id=...&server=... (il server solo se HA conosce il suo indirizzo esterno)."""
    from urllib.parse import quote

    text = f"carremote://sync?id={quote(sync_id, safe='')}"
    if server:
        text += f"&server={quote(server.rstrip('/'), safe='')}"
    return text


def render_qr_png(text: str) -> bytes:
    """PNG del QR (libreria segno, solo Python). Da eseguire fuori dal ciclo di eventi."""
    import io

    import segno

    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="png", scale=8, border=4)
    return out.getvalue()
