"""Specchio di un binary_sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actuator import ValveController
from .carremote import CarRemoteController
from .timed_cover import TimedCoverController
from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    RECIPE_CARREMOTE,
    RECIPE_KEY,
    RECIPE_TYPE,
    RECIPE_VALVE,
    TIMED_RECIPES,
    ROLE_DOMAIN,
)
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[BinarySensorEntity] = [
        MirrorBinarySensor(entry, role)
        for role in entry.data[CONF_ROLES]
        if role[ROLE_DOMAIN] == "binary_sensor"
    ]
    controllers = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        controller = controllers[recipe[RECIPE_KEY]]
        if recipe[RECIPE_TYPE] == RECIPE_CARREMOTE:
            entities.append(CarRemoteWaiting(entry, recipe, controller))
        elif recipe[RECIPE_TYPE] == RECIPE_VALVE:
            entities.append(ProblemSensor(entry, recipe, controller))
        elif recipe[RECIPE_TYPE] in TIMED_RECIPES and controller.has_feedback:
            # Cancello/portone: l'allarme esiste solo se c'e' almeno un sensore aperto/chiuso.
            entities.append(ProblemSensor(entry, recipe, controller))
    async_add_entities(entities)


class MirrorBinarySensor(SwapProofMirror, BinarySensorEntity):
    """Binary sensor che copia stato e classe della sorgente."""

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        value = self.source_attr("device_class")
        try:
            return BinarySensorDeviceClass(value) if value else None
        except ValueError:
            return None

    @property
    def is_on(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON


class ProblemSensor(BinarySensorEntity):
    """Allarme: acceso se la valvola/il cancello non raggiunge la posizione entro il tempo."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "problem"

    def __init__(
        self,
        entry: ConfigEntry,
        recipe: dict[str, Any],
        controller: ValveController | TimedCoverController,
    ) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_problem"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    @property
    def is_on(self) -> bool:
        return self._controller.alarm

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"reason": self._controller.reason}


class CarRemoteWaiting(BinarySensorEntity):
    """Acceso mentre HA aspetta gli ID dall'app CarRemote."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "carremote_waiting"
    _attr_icon = "mdi:timer-sand"

    def __init__(self, entry: ConfigEntry, recipe: dict[str, Any], controller: CarRemoteController) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_waiting"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self._controller.waiting

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self._controller.waiting_until
        return {"until": until.isoformat() if until else None}
