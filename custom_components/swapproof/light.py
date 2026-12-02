"""Luce logica che comanda e specchia un interruttore (on/off) fisico."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .composite_light import CompositeLightController
from .const import (
    CONF_RECIPES,
    CONF_ROLES,
    DOMAIN,
    EFFECTS,
    RECIPE_KEY,
    RECIPE_LIGHT,
    RECIPE_NAME,
    RECIPE_TYPE,
    ROLE_MAIN,
    logical_domain,
)
from .entity import SwapProofMirror


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entities: list[LightEntity] = [
        MirrorLight(entry, role)
        for role in entry.data[CONF_ROLES]
        if logical_domain(role) == "light"
    ]
    has_main_role = any(role.get(ROLE_MAIN) for role in entry.data[CONF_ROLES])
    controllers = hass.data[DOMAIN][entry.entry_id]
    for recipe in entry.data.get(CONF_RECIPES, []):
        if recipe[RECIPE_TYPE] == RECIPE_LIGHT:
            entities.append(
                CompositeLight(entry, recipe, controllers[recipe[RECIPE_KEY]], not has_main_role)
            )
    async_add_entities(entities)


class MirrorLight(SwapProofMirror, LightEntity):
    """Luce on/off che gira i comandi allo switch sorgente.

    E' la stessa cosa del "Mostra come: Luce" di HA, ma senza creare un helper in piu'
    ne' nascondere l'originale: l'entita' resta una sola, dentro il dispositivo astratto.
    """

    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_color_mode = ColorMode.ONOFF

    @property
    def is_on(self) -> bool | None:
        state = self.source_state
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_call_source("switch", "turn_off")


_DEFAULT_MIN_KELVIN = 2000
_DEFAULT_MAX_KELVIN = 6535


class CompositeLight(RestoreEntity, LightEntity):
    """Luce che comanda piu' lampade (vedi composite_light.py).

    Temperatura e colore compaiono solo se tutte le lampade li sanno fare: la composita offre
    quello che le lampade hanno in comune.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = EFFECTS

    def __init__(
        self,
        entry: ConfigEntry,
        recipe: dict[str, Any],
        controller: CompositeLightController,
        is_main: bool,
    ) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{recipe[RECIPE_KEY]}"
        self._attr_name = None if is_main else recipe[RECIPE_NAME]
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Senza corrente le lampade non dicono cosa sanno fare: si riparte dall'ultimo stato.
        if (last := await self.async_get_last_state()) is not None:
            self._controller.restore_capabilities(last.attributes)
            self._controller.restore_power_cut(last.attributes.get("power_off_at"))
        self.async_on_remove(self._controller.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._controller.available

    @property
    def is_on(self) -> bool:
        return self._controller.is_on

    @property
    def brightness(self) -> int | None:
        return self._controller.brightness

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        caps = self._controller.capabilities
        modes: set[ColorMode] = set()
        if caps.ct:
            modes.add(ColorMode.COLOR_TEMP)
        if caps.color:
            modes.add(ColorMode.HS)
        return modes or {ColorMode.BRIGHTNESS}

    @property
    def color_mode(self) -> ColorMode:
        modes = self.supported_color_modes
        wanted = self._controller.color_mode
        if wanted == "color_temp" and ColorMode.COLOR_TEMP in modes:
            return ColorMode.COLOR_TEMP
        if wanted == "hs" and ColorMode.HS in modes:
            return ColorMode.HS
        for mode in (ColorMode.COLOR_TEMP, ColorMode.HS, ColorMode.BRIGHTNESS):
            if mode in modes:
                return mode
        return ColorMode.BRIGHTNESS

    @property
    def color_temp_kelvin(self) -> int | None:
        if self.color_mode != ColorMode.COLOR_TEMP:
            return None
        return self._controller.color_temp_kelvin

    @property
    def hs_color(self) -> tuple[float, float] | None:
        if self.color_mode != ColorMode.HS:
            return None
        return self._controller.hs_color

    @property
    def min_color_temp_kelvin(self) -> int:
        return self._controller.capabilities.min_kelvin or _DEFAULT_MIN_KELVIN

    @property
    def max_color_temp_kelvin(self) -> int:
        return self._controller.capabilities.max_kelvin or _DEFAULT_MAX_KELVIN

    @property
    def effect(self) -> str | None:
        return self._controller.effect

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes: dict[str, Any] = {
            "mode": self._controller.mode,
            "lamp_levels": [round(level) for level in self._controller.levels],
        }
        if self._controller.power_off_at is not None:
            attributes["power_off_at"] = self._controller.power_off_at.isoformat()
        return attributes

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        percent = None if brightness is None else brightness / 255.0 * 100.0
        kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        hs = kwargs.get(ATTR_HS_COLOR)
        color: tuple | None = None
        if kelvin:
            color = ("ct", int(kelvin))
        elif hs:
            color = ("hs", hs[0], hs[1])
        effect = kwargs.get(ATTR_EFFECT)
        if effect and str(effect).lower() not in ("off", "none"):
            if color:
                self._controller.last_color = color  # l'effetto parte con questo colore
            # Alba: la luminosita' indicata e' il livello finale. Gli altri la ignorano.
            await self._controller.async_start_effect(effect, percent)
            return
        await self._controller.async_turn_on(percent, color)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._controller.async_turn_off()
