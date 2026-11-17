"""Immagine con il QR di sincronizzazione del dispositivo CarRemote."""

from __future__ import annotations

from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .carremote import qr_text, render_qr_png
from .const import CONF_RECIPES, DOMAIN, P_SYNC_ID, RECIPE_CARREMOTE, RECIPE_KEY, RECIPE_PARAMS, RECIPE_TYPE


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        CarRemoteQr(hass, entry, recipe)
        for recipe in entry.data.get(CONF_RECIPES, [])
        if recipe[RECIPE_TYPE] == RECIPE_CARREMOTE
    )


class CarRemoteQr(ImageEntity):
    """QR da inquadrare dall'app CarRemote: contiene l'ID di sincronizzazione (e il server, se noto)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "carremote_qr"
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, recipe: dict[str, Any]) -> None:
        super().__init__(hass)
        self._sync_id: str = recipe[RECIPE_PARAMS][P_SYNC_ID]
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_qr"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})
        self._attr_image_last_updated = dt_util.utcnow()
        self._png: bytes | None = None

    def _server(self) -> str | None:
        try:
            return get_url(self.hass, allow_internal=False, allow_ip=False, prefer_external=True)
        except NoURLAvailableError:
            return None

    async def async_image(self) -> bytes | None:
        if self._png is None:
            text = qr_text(self._sync_id, self._server())
            self._png = await self.hass.async_add_executor_job(render_qr_png, text)
        return self._png
