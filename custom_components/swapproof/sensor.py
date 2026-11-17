"""Specchio di un sensor."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from decimal import Decimal, InvalidOperation

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .calibration import STATES
from .carremote import CapturedButton, CarRemoteController
from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    RECIPE_CARREMOTE,
    RECIPE_KEY,
    RECIPE_TYPE,
    RECIPE_VALVE,
    ROLE_DOMAIN,
    TIMED_RECIPES,
)
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[SensorEntity] = [
        MirrorSensor(entry, role)
        for role in entry.data[CONF_ROLES]
        if role[ROLE_DOMAIN] == "sensor"
    ]
    controllers = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        if recipe[RECIPE_TYPE] == RECIPE_VALVE or recipe[RECIPE_TYPE] in TIMED_RECIPES:
            entities.append(CalibrationSensor(entry, recipe, controllers[recipe[RECIPE_KEY]]))
        elif recipe[RECIPE_TYPE] == RECIPE_CARREMOTE:
            controller = controllers[recipe[RECIPE_KEY]]
            entities.append(CarRemoteSyncSensor(entry, recipe, controller))
            # I sensori degli ID nascono a ogni sincronizzazione (e spariscono alla scadenza).
            controller.set_sensor_adder(
                async_add_entities,
                lambda generation, index, button, e=entry, r=recipe, c=controller: CapturedButtonSensor(
                    e, r, c, generation, index, button
                ),
            )
    async_add_entities(entities)


class MirrorSensor(SwapProofMirror, SensorEntity):
    """Sensore che copia valore, unita', classe e state_class della sorgente."""

    @property
    def device_class(self) -> SensorDeviceClass | None:
        value = self.source_attr("device_class")
        try:
            return SensorDeviceClass(value) if value else None
        except ValueError:
            return None

    @property
    def state_class(self) -> SensorStateClass | None:
        value = self.source_attr("state_class")
        try:
            return SensorStateClass(value) if value else None
        except ValueError:
            return None

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self.source_attr("unit_of_measurement")

    @property
    def options(self) -> list[str] | None:
        if self.device_class != SensorDeviceClass.ENUM:
            return None
        return self.source_attr("options")

    @property
    def native_value(self) -> str | Decimal | datetime | date | None:
        state = self.source_state
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        raw = state.state
        device_class = self.device_class
        if device_class == SensorDeviceClass.TIMESTAMP:
            return dt_util.parse_datetime(raw)
        if device_class == SensorDeviceClass.DATE:
            return dt_util.parse_date(raw)
        if device_class == SensorDeviceClass.ENUM:
            return raw
        if self.native_unit_of_measurement is not None or self.state_class is not None:
            try:
                value = Decimal(raw)
            except InvalidOperation:
                return None
            return value if value.is_finite() else None
        return raw


class CalibrationSensor(SensorEntity):
    """Stato della calibrazione: dice cosa fare ora e mostra i tempi misurati."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "calibration"
    _attr_options = STATES
    _attr_icon = "mdi:timer-cog-outline"

    def __init__(self, entry: ConfigEntry, recipe: dict[str, Any], controller: Any) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_calibration"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._controller.calibration.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        return self._controller.calibration.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        calibration = self._controller.calibration
        return {
            "kind": calibration.kind,
            "error": calibration.error,
            "measured": dict(calibration.measured),
            "to_apply": calibration.suggested if calibration.can_apply else {},
        }


class CarRemoteSyncSensor(RestoreEntity, SensorEntity):
    """Data e ora dell'ultima sincronizzazione con l'app CarRemote."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "carremote_last_sync"
    _attr_icon = "mdi:cellphone-sync"

    def __init__(self, entry: ConfigEntry, recipe: dict[str, Any], controller: CarRemoteController) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_last_sync"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._controller.last_sync is None:
            last = await self.async_get_last_state()
            if last is not None and last.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                self._controller.last_sync = dt_util.parse_datetime(last.state)
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        return self._controller.last_sync

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        expires = self._controller.expires_at
        return {
            "buttons": len(self._controller.buttons),
            "ids_expire_at": expires.isoformat() if expires else None,
        }


class CapturedButtonSensor(SensorEntity):
    """Un pulsante dell'app: lo stato e' il suo ID, da copiare. Sparisce dopo 1 ora o al riavvio."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: ConfigEntry,
        recipe: dict[str, Any],
        controller: CarRemoteController,
        generation: int,
        index: int,
        button: CapturedButton,
    ) -> None:
        self._controller = controller
        self._button = button
        self._attr_name = button.name
        self._attr_icon = button.icon or "mdi:webhook"
        self._attr_native_value = button.webhook_id
        # La generazione cambia a ogni sincronizzazione: il vecchio sensore e il nuovo non si incontrano mai.
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}_btn_{generation}_{index}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        expires = self._controller.expires_at
        return {
            "webhook_path": self._button.path,
            "expires_at": expires.isoformat() if expires else None,
        }
