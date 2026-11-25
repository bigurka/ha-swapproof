"""Specchio di un button."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .carremote import CarRemoteController
from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    P_PARTIAL_COMMAND,
    RECIPE_CARREMOTE,
    RECIPE_KEY,
    RECIPE_TYPE,
    RECIPE_VALVE,
    ROLE_DOMAIN,
    TIMED_RECIPES,
)
from .entity import SwapProofMirror
from .timed_cover import CLOSED, OPEN, TimedCoverController


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[ButtonEntity] = [
        MirrorButton(entry, role)
        for role in entry.data[CONF_ROLES]
        if role[ROLE_DOMAIN] == "button"
    ]
    controllers = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        controller = controllers[recipe[RECIPE_KEY]]
        if recipe[RECIPE_TYPE] == RECIPE_CARREMOTE:
            entities.append(CarRemoteSyncButton(entry, recipe, controller))
            continue
        if recipe[RECIPE_TYPE] == RECIPE_VALVE:
            kinds = ["start", "cancel", "apply"]
        elif recipe[RECIPE_TYPE] in TIMED_RECIPES:
            if recipe["params"].get(P_PARTIAL_COMMAND):
                entities.append(TimedButton(entry, recipe, controller, "partial"))
            entities.append(TimedButton(entry, recipe, controller, "mark_closed"))
            entities.append(TimedButton(entry, recipe, controller, "mark_open"))
            kinds = ["start", "mark", "cancel", "apply"]
            if recipe["params"].get(P_PARTIAL_COMMAND):
                kinds.insert(1, "start_partial")
        else:
            continue
        entities.extend(CalibrationButton(entry, recipe, controller, kind) for kind in kinds)
    async_add_entities(entities)


class MirrorButton(SwapProofMirror, ButtonEntity):
    """Pulsante che gira la pressione al pulsante fisico."""

    @property
    def device_class(self) -> ButtonDeviceClass | None:
        value = self.source_attr("device_class")
        try:
            return ButtonDeviceClass(value) if value else None
        except ValueError:
            return None

    async def async_press(self) -> None:
        if self._source_id is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="source_missing_action",
                translation_placeholders={"role": self.name or ""},
            )
        await self.hass.services.async_call(
            "button",
            "press",
            {ATTR_ENTITY_ID: self._source_id},
            blocking=True,
            context=self._context,
        )


class TimedButton(ButtonEntity):
    """Pulsanti del cancello: apertura parziale e risincronizzazione della stima."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, entry: ConfigEntry, recipe: dict, controller: TimedCoverController, kind: str
    ) -> None:
        self._controller = controller
        self._kind = kind
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_{kind}"
        self._attr_translation_key = kind
        self._attr_icon = {
            "partial": "mdi:walk",  # passaggio pedonale: una sola anta
            "mark_closed": "mdi:gate",
            "mark_open": "mdi:gate-open",
        }[kind]
        if kind != "partial":
            self._attr_entity_category = EntityCategory.CONFIG
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        # Il comando puo' arrivare dopo (avvio di HA): senza questo restano grigi.
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    async def async_press(self) -> None:
        if self._kind == "partial":
            await self._controller.async_partial()
        elif self._kind == "mark_closed":
            self._controller.async_mark(CLOSED)
        else:
            self._controller.async_mark(OPEN)


class CalibrationButton(ButtonEntity):
    """Comandi di calibrazione (stanno nella sezione "Configurazione" del dispositivo)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG
    _ICONS = {
        "start": "mdi:timer-play-outline",
        "start_partial": "mdi:timer-play-outline",
        "mark": "mdi:gesture-tap-button",
        "cancel": "mdi:timer-off-outline",
        "apply": "mdi:content-save-check-outline",
    }

    def __init__(self, entry: ConfigEntry, recipe: dict, controller: Any, kind: str) -> None:
        self._controller = controller
        self._kind = kind
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_cal_{kind}"
        self._attr_translation_key = f"calibration_{kind}"
        self._attr_icon = self._ICONS[kind]
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    async def async_press(self) -> None:
        calibration = self._controller.calibration
        if self._kind == "start":
            await calibration.async_start()
        elif self._kind == "start_partial":
            await calibration.async_start(partial=True)
        elif self._kind == "mark":
            await calibration.async_mark()
        elif self._kind == "cancel":
            calibration.async_cancel()
        else:
            await calibration.async_apply()


class CarRemoteSyncButton(ButtonEntity):
    """Mette HA in attesa degli ID per 10 minuti: poi si preme Sincronizza nell'app."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "carremote_sync"
    _attr_icon = "mdi:cellphone-arrow-down"

    def __init__(self, entry: ConfigEntry, recipe: dict, controller: CarRemoteController) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_sync"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_press(self) -> None:
        self._controller.async_wait()
