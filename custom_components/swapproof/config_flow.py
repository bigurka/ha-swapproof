"""Wizard di SwapProof: crea, sostituisci hardware, adotta, rimuovi."""

from __future__ import annotations

import re
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .adoption import async_adopt_role, async_unadopt_recipe, async_unadopt_role, logical_entity_id
from .const import (
    CONF_ADOPT,
    CONF_ADOPT_ENTITY,
    CONF_DEVICE,
    CONF_ENTITIES,
    CONF_EXTRA,
    CONF_HIDDEN,
    CONF_HIDE,
    CONF_MAIN,
    CONF_RECIPES,
    CONF_ROLES,
    COVER_CLASSES,
    CONFIG_VERSION,
    DEFAULT_ALERT_FLASHES,
    DEFAULT_COVER_CLASS,
    DEFAULT_SUNRISE_LEVEL,
    DEFAULT_SUNRISE_MINUTES,
    DEFAULT_SUNSET_MINUTES,
    DOMAIN,
    EXPOSURE_TYPES,
    LIGHT_MODES,
    LIGHT_STEPS,
    LIGHT_UNIFORM,
    MIRROR_DOMAINS,
    P_CLOSE_TIME,
    P_CLOSED_SENSOR,
    P_COMMAND,
    P_ALERT_FLASHES,
    P_AUTO_CLOSE,
    P_COVER_CLASS,
    P_LAMPS,
    P_LIGHT_MODE,
    P_OPEN_SENSOR,
    P_POWER_SWITCH,
    P_POWER_OFF_DELAY,
    P_POWER_TIMEOUT,
    P_SUNRISE_LEVEL,
    P_SUNRISE_MINUTES,
    P_SUNSET_MINUTES,
    P_WEIGHTS,
    RECIPE_LIGHT,
    P_OPEN_TIME,
    P_PARTIAL_CLOSE_TIME,
    P_PARTIAL_COMMAND,
    P_PARTIAL_OPEN_TIME,
    P_PARTIAL_POSITION,
    P_PHOTOCELL,
    P_PULSE_TIME,
    P_SYNC_ID,
    RECIPE_CARREMOTE,
    RECIPE_ADOPT_PENDING,
    RECIPE_ADOPT_TARGET,
    RECIPE_ADOPTED,
    RECIPE_KEY,
    RECIPE_NAME,
    RECIPE_PARAMS,
    RECIPE_PULSE_COVER,
    RECIPE_TYPE,
    RECIPE_VALVE,
    ROLE_ADOPTED,
    TIMED_RECIPES,
    ROLE_DOMAIN,
    ROLE_FP,
    ROLE_KEY,
    ROLE_MAIN,
    ROLE_NAME,
    ROLE_SOURCE,
    logical_domain,
)
from .roles import build_roles, ensure_main, set_exposure, set_main
from .source import (
    Candidate,
    describe_differences,
    fingerprint,
    propose_matches,
    resolve_source,
    source_for,
)
from .visibility import (
    device_entity_ids,
    hide_entities,
    restore_entities,
    source_registry_ids,
)

CONF_REMOVE = "remove"
CONF_PICK = "pick"
CONF_CONFIRM = "confirm"
CONF_EVENTS = "events"


def _event_candidates(hass, entity_ids: list[str]) -> list[er.RegistryEntry]:
    """Eventi (abilitati) dei dispositivi fisici a cui appartengono le entita' indicate."""
    registry = er.async_get(hass)
    device_ids = {
        e.device_id for eid in entity_ids if (e := registry.async_get(eid)) is not None and e.device_id
    }
    found: dict[str, er.RegistryEntry] = {}
    for device_id in device_ids:
        for e in er.async_entries_for_device(registry, device_id):
            if e.domain == "event" and e.platform != DOMAIN:
                found[e.entity_id] = e
    return sorted(found.values(), key=lambda e: e.entity_id)


def _event_label(hass, entry: er.RegistryEntry) -> str:
    """Etichetta di un evento: dispositivo, nome ed entity ID."""
    device = dr.async_get(hass).async_get(entry.device_id) if entry.device_id else None
    device_name = (device.name_by_user or device.name) if device else None
    name = (entry.name or entry.original_name or entry.entity_id).strip()
    label = f"{device_name}: {name}" if device_name else name
    return f"{label} ({entry.entity_id})"


def _events_schema(
    hass, candidates: list[er.RegistryEntry], current: list[str]
) -> vol.Schema:
    """Elenco a spunta degli eventi dei dispositivi usati, piu' la scelta libera."""
    fields: dict[Any, Any] = {}
    if candidates:
        fields[vol.Optional(CONF_EVENTS, default=current)] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=e.entity_id, label=_event_label(hass, e))
                    for e in candidates
                ],
                multiple=True,
                mode=selector.SelectSelectorMode.LIST,
            )
        )
    fields[vol.Optional(CONF_EXTRA, default=[])] = selector.EntitySelector(
        selector.EntitySelectorConfig(domain="event", multiple=True)
    )
    return vol.Schema(fields)


def _device_candidates(hass, device_id: str) -> list[er.RegistryEntry]:
    """Entita' (abilitate) di un dispositivo fisico che SwapProof sa specchiare."""
    registry = er.async_get(hass)
    return [
        e
        for e in er.async_entries_for_device(registry, device_id)
        if e.domain in MIRROR_DOMAINS and e.platform != DOMAIN
    ]


CONF_RECIPE_CHOICE = "recipe"
RECIPE_COPY = "copy"


_SENSOR_KEYS = (P_OPEN_SENSOR, P_CLOSED_SENSOR)


def _recipe_source_keys(rtype: str) -> tuple[str, ...]:
    """Parametri che puntano a entita' fisiche (si nascondono e si controllano a coppie)."""
    if rtype == RECIPE_CARREMOTE:
        return ()
    if rtype == RECIPE_LIGHT:
        return (P_POWER_SWITCH,)  # piu' l'elenco delle lampade (vedi _recipe_entity_ids)
    if rtype in TIMED_RECIPES:
        return (P_COMMAND, P_PARTIAL_COMMAND, P_OPEN_SENSOR, P_CLOSED_SENSOR, P_PHOTOCELL)
    return (P_COMMAND, P_OPEN_SENSOR, P_CLOSED_SENSOR)


def _recipe_entity_ids(rtype: str, user_input: dict[str, Any]) -> list[str]:
    """Le entita' fisiche indicate nel modulo (per nasconderle e per controllare i doppioni)."""
    ids = [user_input[k] for k in _recipe_source_keys(rtype) if user_input.get(k)]
    if rtype == RECIPE_LIGHT:
        ids += list(user_input.get(P_LAMPS) or [])
    return ids


def _stored_entity_ids(hass, recipe: dict[str, Any]) -> list[str]:
    """Le entita' fisiche di una ricetta gia' salvata (entity_id attuali)."""
    params = recipe[RECIPE_PARAMS]
    sources = [params.get(k) for k in _recipe_source_keys(recipe[RECIPE_TYPE]) if params.get(k)]
    if recipe[RECIPE_TYPE] == RECIPE_LIGHT:
        sources += list(params.get(P_LAMPS) or [])
    return [eid for src in sources if (eid := resolve_source(hass, src))]


def _parse_weights(text: str | None) -> list[float] | None:
    """Pesi scritti come numeri separati da spazio, virgola o punto e virgola."""
    if not text or not text.strip():
        return None
    return [float(part) for part in re.split(r"[\s,;]+", text.strip()) if part]


def _light_schema(
    hass, params: dict[str, Any] | None, *, with_hide: bool, with_adopt: bool
) -> vol.Schema:
    """Modulo della luce composita."""
    params = params or {}
    fields: dict[Any, Any] = {}
    fields[vol.Required(P_LIGHT_MODE, default=params.get(P_LIGHT_MODE, LIGHT_UNIFORM))] = (
        selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=LIGHT_MODES,
                translation_key="light_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    )
    switch = resolve_source(hass, params.get(P_POWER_SWITCH)) if params.get(P_POWER_SWITCH) else None
    fields[
        vol.Optional(P_POWER_SWITCH, description={"suggested_value": switch})
        if switch
        else vol.Optional(P_POWER_SWITCH)
    ] = selector.EntitySelector(selector.EntitySelectorConfig(domain="switch"))
    lamps = [eid for src in params.get(P_LAMPS, []) if (eid := resolve_source(hass, src))]
    fields[vol.Required(P_LAMPS, default=lamps) if lamps else vol.Required(P_LAMPS)] = (
        selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["light", "switch"], multiple=True)
        )
    )
    weights = params.get(P_WEIGHTS)
    weights_text = " ".join(f"{w:g}" for w in weights) if weights else None
    fields[
        vol.Optional(P_WEIGHTS, description={"suggested_value": weights_text})
        if weights_text
        else vol.Optional(P_WEIGHTS)
    ] = selector.TextSelector()
    fields[vol.Required(P_POWER_TIMEOUT, default=params.get(P_POWER_TIMEOUT, 15))] = _time_selector(
        minimum=0, maximum=120
    )
    fields[vol.Required(P_POWER_OFF_DELAY, default=params.get(P_POWER_OFF_DELAY, 0))] = (
        _minutes_selector(minimum=0, maximum=1440)
    )
    fields[
        vol.Required(
            P_SUNRISE_MINUTES, default=params.get(P_SUNRISE_MINUTES, DEFAULT_SUNRISE_MINUTES)
        )
    ] = _minutes_selector()
    fields[
        vol.Required(P_SUNRISE_LEVEL, default=params.get(P_SUNRISE_LEVEL, DEFAULT_SUNRISE_LEVEL))
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=1,
            max=100,
            step=1,
            unit_of_measurement="%",
            mode=selector.NumberSelectorMode.BOX,
        )
    )
    fields[
        vol.Required(
            P_SUNSET_MINUTES, default=params.get(P_SUNSET_MINUTES, DEFAULT_SUNSET_MINUTES)
        )
    ] = _minutes_selector()
    fields[
        vol.Required(P_ALERT_FLASHES, default=params.get(P_ALERT_FLASHES, DEFAULT_ALERT_FLASHES))
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=20, step=1, mode=selector.NumberSelectorMode.BOX)
    )
    if with_adopt:
        fields[vol.Optional(CONF_ADOPT_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="light")
        )
    if with_hide:
        fields[vol.Optional(CONF_HIDE, default=True)] = selector.BooleanSelector()
    return vol.Schema(fields)


def _light_params(hass, user_input: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {
        P_LIGHT_MODE: user_input.get(P_LIGHT_MODE, LIGHT_UNIFORM),
        P_LAMPS: [source_for(hass, eid) for eid in user_input.get(P_LAMPS, [])],
        P_POWER_TIMEOUT: float(user_input.get(P_POWER_TIMEOUT, 15)),
        P_POWER_OFF_DELAY: float(user_input.get(P_POWER_OFF_DELAY, 0)),
        P_SUNRISE_MINUTES: float(user_input.get(P_SUNRISE_MINUTES, DEFAULT_SUNRISE_MINUTES)),
        P_SUNRISE_LEVEL: float(user_input.get(P_SUNRISE_LEVEL, DEFAULT_SUNRISE_LEVEL)),
        P_SUNSET_MINUTES: float(user_input.get(P_SUNSET_MINUTES, DEFAULT_SUNSET_MINUTES)),
        P_ALERT_FLASHES: int(user_input.get(P_ALERT_FLASHES, DEFAULT_ALERT_FLASHES)),
    }
    if user_input.get(P_POWER_SWITCH):
        params[P_POWER_SWITCH] = source_for(hass, user_input[P_POWER_SWITCH])
    weights = _parse_weights(user_input.get(P_WEIGHTS))
    if weights and len(set(weights)) > 1:  # pesi tutti uguali = nessun peso
        params[P_WEIGHTS] = weights
    return params


def _light_error(user_input: dict[str, Any]) -> str | None:
    lamps = list(user_input.get(P_LAMPS) or [])
    if not lamps:
        return "no_lamps"
    ids = lamps + ([user_input[P_POWER_SWITCH]] if user_input.get(P_POWER_SWITCH) else [])
    if len(ids) != len(set(ids)):
        return "same_entity"
    mode = user_input.get(P_LIGHT_MODE, LIGHT_UNIFORM)
    if mode != LIGHT_STEPS and any(not eid.startswith("light.") for eid in lamps):
        return "lamps_need_lights"
    if mode == LIGHT_STEPS and len(lamps) < 2:
        return "steps_need_two"
    try:
        weights = _parse_weights(user_input.get(P_WEIGHTS))
    except ValueError:
        return "weights_mismatch"
    if weights is not None and (len(weights) != len(lamps) or any(w <= 0 for w in weights)):
        return "weights_mismatch"
    return None


def _time_selector(*, minimum: float = 1, maximum: float = 600, step: float = 1) -> Any:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement="s",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _minutes_selector(*, minimum: float = 1, maximum: float = 120) -> Any:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=1,
            unit_of_measurement="min",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _recipe_schema(
    hass, rtype: str, params: dict[str, Any] | None, *, with_hide: bool, with_adopt: bool = True
) -> vol.Schema:
    """Modulo di una ricetta: comando, sensori, tempi (e nascondere l'hardware, adottare l'ID)."""
    if rtype == RECIPE_LIGHT:
        return _light_schema(hass, params, with_hide=with_hide, with_adopt=with_adopt)
    params = params or {}
    timed = rtype in TIMED_RECIPES

    def current(key: str) -> str | None:
        return resolve_source(hass, params.get(key)) if params.get(key) else None

    def optional_entity(key: str, domain: str) -> None:
        value = current(key)
        fields[
            vol.Optional(key, description={"suggested_value": value}) if value else vol.Optional(key)
        ] = selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))

    fields: dict[Any, Any] = {}
    command = current(P_COMMAND)
    fields[
        vol.Required(P_COMMAND, default=command) if command else vol.Required(P_COMMAND)
    ] = selector.EntitySelector(selector.EntitySelectorConfig(domain="switch"))
    if timed:
        fields[
            vol.Required(P_COVER_CLASS, default=params.get(P_COVER_CLASS, DEFAULT_COVER_CLASS))
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=COVER_CLASSES,
                translation_key="cover_class",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        fields[vol.Required(P_PULSE_TIME, default=params.get(P_PULSE_TIME, 1.0))] = _time_selector(
            minimum=0, maximum=10, step=0.1
        )
        fields[vol.Required(P_OPEN_TIME, default=params.get(P_OPEN_TIME, 20))] = _time_selector()
        fields[vol.Required(P_AUTO_CLOSE, default=params.get(P_AUTO_CLOSE, 0))] = _time_selector(
            minimum=0
        )
        fields[vol.Required(P_CLOSE_TIME, default=params.get(P_CLOSE_TIME, 20))] = _time_selector()
        optional_entity(P_PARTIAL_COMMAND, "switch")
        fields[vol.Optional(P_PARTIAL_POSITION, default=params.get(P_PARTIAL_POSITION, 50))] = (
            selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=99,
                    step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
        )
        fields[vol.Optional(P_PARTIAL_OPEN_TIME, default=params.get(P_PARTIAL_OPEN_TIME, 8))] = _time_selector()
        fields[vol.Optional(P_PARTIAL_CLOSE_TIME, default=params.get(P_PARTIAL_CLOSE_TIME, 8))] = _time_selector()
        optional_entity(P_OPEN_SENSOR, "binary_sensor")
        optional_entity(P_CLOSED_SENSOR, "binary_sensor")
        optional_entity(P_PHOTOCELL, "binary_sensor")
    else:
        optional_entity(P_OPEN_SENSOR, "binary_sensor")
        optional_entity(P_CLOSED_SENSOR, "binary_sensor")
        for key in (P_OPEN_TIME, P_CLOSE_TIME):
            fields[vol.Required(key, default=params.get(key, 30))] = _time_selector()
    if with_adopt:
        fields[vol.Optional(CONF_ADOPT_ENTITY)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="cover" if timed else "valve")
        )
    if with_hide:
        fields[vol.Optional(CONF_HIDE, default=True)] = selector.BooleanSelector()
    return vol.Schema(fields)


def _recipe_params(hass, rtype: str, user_input: dict[str, Any]) -> dict[str, Any]:
    """Parametri da salvare: le sorgenti con l'ID interno del registro."""
    if rtype == RECIPE_LIGHT:
        return _light_params(hass, user_input)
    params: dict[str, Any] = {P_COMMAND: source_for(hass, user_input[P_COMMAND])}
    numbers = (
        (P_PULSE_TIME, P_OPEN_TIME, P_AUTO_CLOSE, P_CLOSE_TIME, P_PARTIAL_OPEN_TIME, P_PARTIAL_CLOSE_TIME, P_PARTIAL_POSITION)
        if rtype in TIMED_RECIPES
        else (P_OPEN_TIME, P_CLOSE_TIME)
    )
    for key in numbers:
        if user_input.get(key) is not None:
            params[key] = float(user_input[key])
    if rtype in TIMED_RECIPES:
        params[P_COVER_CLASS] = user_input.get(P_COVER_CLASS) or DEFAULT_COVER_CLASS
    for key in _recipe_source_keys(rtype)[1:]:
        if user_input.get(key):
            params[key] = source_for(hass, user_input[key])
    return params


def _recipe_error(rtype: str, user_input: dict[str, Any]) -> str | None:
    if rtype == RECIPE_LIGHT:
        return _light_error(user_input)
    ids = [user_input.get(k) for k in _recipe_source_keys(rtype) if user_input.get(k)]
    if len(ids) != len(set(ids)):
        return "same_entity"
    return None


def _recipe_domain(rtype: str) -> str:
    """Dominio dell'entita' principale logica di una ricetta."""
    if rtype == RECIPE_LIGHT:
        return "light"
    return "cover" if rtype in TIMED_RECIPES else "valve"


def _registry_entries(hass, entity_ids: list[str]) -> list[er.RegistryEntry]:
    registry = er.async_get(hass)
    return [e for eid in entity_ids if (e := registry.async_get(eid)) is not None]


def _set_adoption(hass, recipe: dict[str, Any], entity_id: str | None) -> None:
    """Segna l'adozione da eseguire all'avvio (solo se l'entita' ha una voce nel registro)."""
    if not entity_id:
        return
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None:
        recipe[RECIPE_ADOPT_TARGET] = entry.id
        recipe[RECIPE_ADOPT_PENDING] = True


def _type_label(hass, role: dict[str, Any]) -> str:
    """Etichetta della riga: nome del ruolo e, tra parentesi, l'entita' fisica."""
    source = resolve_source(hass, role[ROLE_SOURCE])
    return f"{role[ROLE_NAME]} ({source})" if source else role[ROLE_NAME]


def _types_schema(hass, roles: list[dict[str, Any]]) -> vol.Schema:
    """Una riga per interruttore: resta interruttore o diventa luce, ventilatore, ecc."""
    return vol.Schema(
        {
            vol.Required(_type_label(hass, r), default=logical_domain(r)): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=EXPOSURE_TYPES,
                    translation_key="exposure",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
            for r in roles
        }
    )


def _label(entry: er.RegistryEntry) -> str:
    return f"{entry.name or entry.original_name or entry.entity_id} ({entry.entity_id})"


class SwapProofConfigFlow(ConfigFlow, domain=DOMAIN):
    """Gestione della configurazione (creazione e Riconfigura)."""

    VERSION = CONFIG_VERSION

    def __init__(self) -> None:
        self._name: str = ""
        self._device_id: str | None = None
        self._proposal: dict[str, str] = {}
        self._new_sources: dict[str, str] = {}
        self._new_device: str | None = None
        self._roles: list[dict[str, Any]] = []
        self._hide: bool = True
        self._pending: dict[str, Any] | None = None  # dispositivo a ricetta in attesa degli eventi
        self._pending_physical: list[str] = []

    # ------------------------------------------------------------------
    # Creazione
    # ------------------------------------------------------------------
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._name = user_input[CONF_NAME].strip()
            self._device_id = user_input.get(CONF_DEVICE)
            choice = user_input.get(CONF_RECIPE_CHOICE)
            if choice == RECIPE_VALVE:
                return await self.async_step_valve()
            if choice == RECIPE_PULSE_COVER:
                return await self.async_step_pulse_cover()
            if choice == RECIPE_LIGHT:
                return await self.async_step_light()
            if choice == RECIPE_CARREMOTE:
                return await self.async_step_carremote()
            return await self.async_step_roles()
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): str,
                vol.Optional(CONF_RECIPE_CHOICE, default=RECIPE_COPY): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[RECIPE_COPY, RECIPE_VALVE, RECIPE_PULSE_COVER, RECIPE_LIGHT, RECIPE_CARREMOTE],
                        translation_key="recipe",
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_DEVICE): selector.DeviceSelector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_roles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        candidates = (
            _device_candidates(self.hass, self._device_id) if self._device_id else []
        )
        if user_input is not None:
            chosen = list(user_input.get(CONF_ENTITIES, [])) + list(
                user_input.get(CONF_EXTRA, [])
            )
            roles = build_roles(
                self.hass, chosen, adopt=bool(user_input.get(CONF_ADOPT, False))
            )
            if not roles:
                errors["base"] = "no_roles"
            else:
                self._roles = roles
                self._hide = bool(user_input.get(CONF_HIDE, True))
                if any(r[ROLE_DOMAIN] == "switch" for r in roles):
                    return await self.async_step_types()
                return self._create()

        fields: dict[Any, Any] = {}
        if candidates:
            default = [
                e.entity_id
                for e in candidates
                if e.entity_category is None and e.hidden_by is None
            ]
            fields[vol.Optional(CONF_ENTITIES, default=default)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value=e.entity_id, label=_label(e))
                        for e in sorted(candidates, key=lambda e: e.entity_id)
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        fields[vol.Optional(CONF_EXTRA, default=[])] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=MIRROR_DOMAINS, multiple=True)
        )
        fields[vol.Optional(CONF_ADOPT, default=False)] = selector.BooleanSelector()
        fields[vol.Optional(CONF_HIDE, default=True)] = selector.BooleanSelector()
        return self.async_show_form(
            step_id="roles", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_types(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Per ogni interruttore: restare interruttore o diventare luce."""
        switches = [r for r in self._roles if r[ROLE_DOMAIN] == "switch"]
        if user_input is not None:
            for role in switches:
                set_exposure(role, user_input.get(_type_label(self.hass, role), "switch"))
            ensure_main(self._roles, force=True)
            return self._create()
        return self.async_show_form(
            step_id="types", data_schema=_types_schema(self.hass, switches)
        )

    async def async_step_valve(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Creazione: valvola con feedback."""
        return await self._recipe_step("valve", RECIPE_VALVE, user_input)

    async def async_step_pulse_cover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Creazione: cover a impulso (cancello, portone, garage...)."""
        return await self._recipe_step("pulse_cover", RECIPE_PULSE_COVER, user_input)

    async def async_step_light(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Creazione: luce composita."""
        return await self._recipe_step("light", RECIPE_LIGHT, user_input)

    async def async_step_carremote(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Creazione: dispositivo CarRemote. Mostra l'ID di sincronizzazione da scrivere nell'app."""
        if self._pending is None:
            self._pending = {
                CONF_ROLES: [],
                CONF_RECIPES: [
                    {
                        RECIPE_KEY: "c1",
                        RECIPE_TYPE: RECIPE_CARREMOTE,
                        RECIPE_NAME: self._name,
                        RECIPE_PARAMS: {P_SYNC_ID: secrets.token_hex(24)},
                        RECIPE_ADOPTED: None,
                    }
                ],
                CONF_HIDE: False,
                CONF_HIDDEN: [],
            }
        if user_input is not None:
            return self.async_create_entry(title=self._name, data=self._pending)
        sync_id = self._pending[CONF_RECIPES][0][RECIPE_PARAMS][P_SYNC_ID]
        return self.async_show_form(
            step_id="carremote",
            data_schema=vol.Schema({}),
            description_placeholders={"sync_id": sync_id},
        )

    async def _recipe_step(
        self, step_id: str, rtype: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            error = _recipe_error(rtype, user_input)
            if error:
                errors["base"] = error
            else:
                recipe = {
                    RECIPE_KEY: "c1",
                    RECIPE_TYPE: rtype,
                    RECIPE_NAME: self._name,
                    RECIPE_PARAMS: _recipe_params(self.hass, rtype, user_input),
                    RECIPE_ADOPTED: None,
                }
                _set_adoption(self.hass, recipe, user_input.get(CONF_ADOPT_ENTITY))
                hide = bool(user_input.get(CONF_HIDE, True))
                hidden: list[str] = []
                ids = _recipe_entity_ids(rtype, user_input)
                if hide:
                    hidden = hide_entities(
                        self.hass,
                        device_entity_ids(self.hass, self._device_id)
                        + [e.id for e in _registry_entries(self.hass, ids)],
                    )
                data = {
                    CONF_ROLES: [],
                    CONF_RECIPES: [recipe],
                    CONF_HIDE: hide,
                    CONF_HIDDEN: hidden,
                }
                # Se i dispositivi fisici hanno eventi (pulsanti), si chiede quali esporre.
                if _event_candidates(self.hass, ids):
                    self._pending = data
                    self._pending_physical = ids
                    return await self.async_step_new_events()
                return self.async_create_entry(title=self._name, data=data)
        return self.async_show_form(
            step_id=step_id,
            data_schema=_recipe_schema(self.hass, rtype, None, with_hide=True),
            errors=errors,
        )

    async def async_step_new_events(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Creazione: quali eventi dei dispositivi fisici esporre (nessuno per default)."""
        if self._pending is None:
            return self.async_abort(reason="nothing_to_change")
        if user_input is not None:
            chosen = list(user_input.get(CONF_EVENTS, [])) + list(user_input.get(CONF_EXTRA, []))
            roles = build_roles(self.hass, chosen, adopt=False)
            ensure_main(roles)
            data = {**self._pending, CONF_ROLES: roles}
            return self.async_create_entry(title=self._name, data=data)
        candidates = _event_candidates(self.hass, self._pending_physical)
        return self.async_show_form(
            step_id="new_events", data_schema=_events_schema(self.hass, candidates, [])
        )

    def _create(self) -> ConfigFlowResult:
        hidden: list[str] = []
        if self._hide:
            hidden = hide_entities(
                self.hass,
                device_entity_ids(self.hass, self._device_id)
                + source_registry_ids(self.hass, self._roles),
            )
        return self.async_create_entry(
            title=self._name,
            data={CONF_ROLES: self._roles, CONF_HIDE: self._hide, CONF_HIDDEN: hidden},
        )

    # ------------------------------------------------------------------
    # Riconfigura: menu
    # ------------------------------------------------------------------
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        options: list[str] = []
        if entry.data.get(CONF_RECIPES):
            options.append("recipe_settings")
        if entry.data[CONF_ROLES]:
            options += ["replace_device", "change_sources"]
        options += ["edit_roles", "events"]
        if any(r[ROLE_DOMAIN] == "switch" for r in entry.data[CONF_ROLES]):
            options.append("change_types")
        if entry.data[CONF_ROLES]:
            options.append("adopt")
        options.append("remove")
        return self.async_show_menu(step_id="reconfigure", menu_options=options)

    # ----- impostazioni della ricetta ---------------------------------
    async def async_step_recipe_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        recipes = [dict(r) for r in entry.data.get(CONF_RECIPES, [])]
        recipe = recipes[0] if recipes else None
        if recipe is None:
            return self.async_abort(reason="nothing_to_change")
        rtype = recipe[RECIPE_TYPE]
        if rtype == RECIPE_CARREMOTE:
            return await self.async_step_carremote_settings()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = _recipe_error(rtype, user_input)
            if error:
                errors["base"] = error
            else:
                old_ids = {
                    r.id
                    for r in _registry_entries(self.hass, _stored_entity_ids(self.hass, recipe))
                }
                recipe[RECIPE_PARAMS] = _recipe_params(self.hass, rtype, user_input)
                if not recipe.get(RECIPE_ADOPTED):
                    _set_adoption(self.hass, recipe, user_input.get(CONF_ADOPT_ENTITY))
                new_ids = {
                    r.id
                    for r in _registry_entries(self.hass, _recipe_entity_ids(rtype, user_input))
                }
                hidden = list(entry.data.get(CONF_HIDDEN, []))
                removed = old_ids - new_ids
                restore_entities(self.hass, removed)
                hidden = [h for h in hidden if h not in removed]
                if entry.data.get(CONF_HIDE, True):
                    hidden += hide_entities(self.hass, new_ids - old_ids)
                recipes = [recipe if r[RECIPE_KEY] == recipe[RECIPE_KEY] else r for r in recipes]
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_RECIPES: recipes, CONF_HIDDEN: hidden},
                    reason="reconfigure_successful",
                )
        return self.async_show_form(
            step_id="recipe_settings",
            data_schema=_recipe_schema(
                self.hass,
                rtype,
                recipe[RECIPE_PARAMS],
                with_hide=False,
                with_adopt=not recipe.get(RECIPE_ADOPTED),
            ),
            errors=errors,
        )

    async def async_step_carremote_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Riconfigura CarRemote: mostra l'ID di sincronizzazione e permette di rigenerarlo."""
        entry = self._get_reconfigure_entry()
        recipes = [dict(r) for r in entry.data.get(CONF_RECIPES, [])]
        recipe = next((r for r in recipes if r[RECIPE_TYPE] == RECIPE_CARREMOTE), None)
        if recipe is None:
            return self.async_abort(reason="nothing_to_change")
        if user_input is not None:
            if not user_input.get("regenerate"):
                return self.async_abort(reason="cancelled")
            recipe[RECIPE_PARAMS] = {**recipe[RECIPE_PARAMS], P_SYNC_ID: secrets.token_hex(24)}
            recipes = [recipe if r[RECIPE_KEY] == recipe[RECIPE_KEY] else r for r in recipes]
            return self.async_update_reload_and_abort(
                entry, data={**entry.data, CONF_RECIPES: recipes}, reason="reconfigure_successful"
            )
        return self.async_show_form(
            step_id="carremote_settings",
            data_schema=vol.Schema({vol.Required("regenerate", default=False): selector.BooleanSelector()}),
            description_placeholders={"sync_id": recipe[RECIPE_PARAMS][P_SYNC_ID]},
        )

    # ----- eventi esposti ---------------------------------------------
    async def async_step_events(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sceglie quali eventi dei dispositivi fisici (pulsanti) esporre."""
        entry = self._get_reconfigure_entry()
        roles = [dict(r) for r in entry.data[CONF_ROLES]]
        event_roles = [r for r in roles if r[ROLE_DOMAIN] == "event"]
        current = [
            eid for r in event_roles if (eid := resolve_source(self.hass, r[ROLE_SOURCE]))
        ]
        physical = [
            eid
            for r in roles
            if r[ROLE_DOMAIN] != "event" and (eid := resolve_source(self.hass, r[ROLE_SOURCE]))
        ]
        for recipe in entry.data.get(CONF_RECIPES, []):
            physical += _stored_entity_ids(self.hass, recipe)
        candidates = _event_candidates(self.hass, physical)
        known = {c.entity_id for c in candidates}
        registry = er.async_get(self.hass)
        # Anche gli eventi gia' esposti restano nell'elenco, anche se di un altro dispositivo.
        candidates += [e for eid in current if eid not in known and (e := registry.async_get(eid))]
        if user_input is not None:
            chosen = list(dict.fromkeys(
                list(user_input.get(CONF_EVENTS, [])) + list(user_input.get(CONF_EXTRA, []))
            ))
            chosen_sources = {source_for(self.hass, eid) for eid in chosen}
            removed = [r for r in event_roles if r[ROLE_SOURCE] not in chosen_sources]
            kept = [r for r in roles if r not in removed]
            for role in removed:
                await async_unadopt_role(self.hass, entry.entry_id, role)
                logical = logical_entity_id(self.hass, entry.entry_id, role)
                if logical:
                    registry.async_remove(logical)
            added = build_roles(self.hass, chosen, adopt=False, existing=kept)
            everyone = kept + added
            ensure_main(everyone)
            return self.async_update_reload_and_abort(
                entry,
                data={**entry.data, CONF_ROLES: everyone},
                reason="reconfigure_successful",
            )
        return self.async_show_form(
            step_id="events",
            data_schema=_events_schema(
                self.hass, candidates, [eid for eid in current if eid in {c.entity_id for c in candidates}]
            ),
        )

    # ----- sostituisci dispositivo fisico -----------------------------
    async def async_step_replace_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        roles = entry.data[CONF_ROLES]
        if user_input is not None:
            candidates = [
                Candidate(e.entity_id, e.domain, fingerprint(self.hass, e.entity_id))
                for e in _device_candidates(self.hass, user_input[CONF_DEVICE])
            ]
            self._proposal = propose_matches(roles, candidates)
            self._new_device = user_input[CONF_DEVICE]
            return await self.async_step_map()
        return self.async_show_form(
            step_id="replace_device",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE): selector.DeviceSelector()}),
        )

    async def async_step_change_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        self._new_device = None
        self._proposal = {
            role[ROLE_KEY]: eid
            for role in entry.data[CONF_ROLES]
            if (eid := resolve_source(self.hass, role[ROLE_SOURCE])) is not None
        }
        return await self.async_step_map()

    async def async_step_map(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Modulo con una riga per ruolo: la nuova sorgente, gia' proposta."""
        entry = self._get_reconfigure_entry()
        roles = entry.data[CONF_ROLES]
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen: dict[str, str] = {}
            for role in roles:
                value = user_input.get(role[ROLE_NAME])
                if not value:
                    errors["base"] = "map_incomplete"
                    break
                chosen[role[ROLE_KEY]] = value
            if not errors:
                self._new_sources = chosen
                return await self.async_step_confirm_map()
            self._proposal = {
                k: v for k, v in ((r[ROLE_KEY], user_input.get(r[ROLE_NAME])) for r in roles) if v
            }

        fields: dict[Any, Any] = {}
        for role in roles:
            proposed = self._proposal.get(role[ROLE_KEY])
            key = (
                vol.Required(role[ROLE_NAME], default=proposed)
                if proposed
                else vol.Required(role[ROLE_NAME])
            )
            fields[key] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=role[ROLE_DOMAIN])
            )
        return self.async_show_form(
            step_id="map", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_confirm_map(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Anteprima prima/dopo con gli avvisi sulle differenze."""
        entry = self._get_reconfigure_entry()
        roles = entry.data[CONF_ROLES]
        lines: list[str] = []
        new_roles: list[dict[str, Any]] = []
        for role in roles:
            new_id = self._new_sources[role[ROLE_KEY]]
            old_id = resolve_source(self.hass, role[ROLE_SOURCE]) or "?"
            new_fp = fingerprint(self.hass, new_id)
            notes = describe_differences(role.get(ROLE_FP) or {}, new_fp)
            suffix = f"  ⚠ {'; '.join(notes)}" if notes else ""
            lines.append(f"- **{role[ROLE_NAME]}**: `{old_id}` → `{new_id}`{suffix}")
            new_roles.append(
                {**role, ROLE_SOURCE: source_for(self.hass, new_id), ROLE_FP: new_fp}
            )
        hide_default = bool(entry.data.get(CONF_HIDE, True))
        if user_input is not None:
            hide = bool(user_input.get(CONF_HIDE, hide_default))
            old_hidden = list(entry.data.get(CONF_HIDDEN, []))
            restore_entities(self.hass, old_hidden)
            hidden: list[str] = []
            if hide:
                new_source_ids = source_registry_ids(self.hass, new_roles)
                if self._new_device:
                    wanted = device_entity_ids(self.hass, self._new_device) + new_source_ids
                else:
                    old_sources = set(source_registry_ids(self.hass, roles))
                    keep = [
                        h
                        for h in old_hidden
                        if h not in old_sources or h in new_source_ids
                    ]
                    wanted = keep + new_source_ids
                hidden = hide_entities(self.hass, wanted)
            return self.async_update_reload_and_abort(
                entry,
                data={
                    **entry.data,
                    CONF_ROLES: new_roles,
                    CONF_HIDE: hide,
                    CONF_HIDDEN: hidden,
                },
                reason="reconfigure_successful",
            )
        return self.async_show_form(
            step_id="confirm_map",
            data_schema=vol.Schema(
                {vol.Optional(CONF_HIDE, default=hide_default): selector.BooleanSelector()}
            ),
            description_placeholders={"changes": "\n".join(lines)},
        )

    # ----- modifica ruoli ---------------------------------------------
    async def async_step_edit_roles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        roles = [dict(r) for r in entry.data[CONF_ROLES]]
        errors: dict[str, str] = {}
        if user_input is not None:
            to_remove = set(user_input.get(CONF_REMOVE, []))
            kept = [r for r in roles if r[ROLE_KEY] not in to_remove]
            hidden = list(entry.data.get(CONF_HIDDEN, []))
            if not kept and not user_input.get(CONF_EXTRA):
                errors["base"] = "no_roles"
            else:
                for role in roles:
                    if role[ROLE_KEY] in to_remove:
                        sources = source_registry_ids(self.hass, [role])
                        restore_entities(self.hass, sources)
                        hidden = [h for h in hidden if h not in sources]
                        await async_unadopt_role(self.hass, entry.entry_id, role)
                        logical = logical_entity_id(self.hass, entry.entry_id, role)
                        if logical:
                            er.async_get(self.hass).async_remove(logical)
                added = build_roles(
                    self.hass,
                    list(user_input.get(CONF_EXTRA, [])),
                    adopt=bool(user_input.get(CONF_ADOPT, False)),
                    existing=kept,
                )
                if entry.data.get(CONF_HIDE, True):
                    hidden += hide_entities(
                        self.hass, source_registry_ids(self.hass, added)
                    )
                everyone = kept + added
                if user_input.get(CONF_MAIN):
                    set_main(everyone, user_input[CONF_MAIN])
                ensure_main(everyone)
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_ROLES: everyone, CONF_HIDDEN: hidden},
                    reason="reconfigure_successful",
                )
        current_main = next((r[ROLE_KEY] for r in roles if r.get(ROLE_MAIN)), None)
        role_options = [
            selector.SelectOptionDict(value=r[ROLE_KEY], label=r[ROLE_NAME])
            for r in roles
            if r[ROLE_DOMAIN] != "event"
        ]
        main_field = (
            vol.Optional(CONF_MAIN, default=current_main)
            if current_main
            else vol.Optional(CONF_MAIN)
        )
        schema = vol.Schema(
            {
                main_field: selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=role_options, mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Optional(CONF_REMOVE, default=[]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=r[ROLE_KEY], label=r[ROLE_NAME]
                            )
                            for r in roles
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(CONF_EXTRA, default=[]): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=MIRROR_DOMAINS, multiple=True)
                ),
                vol.Optional(CONF_ADOPT, default=False): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="edit_roles", data_schema=schema, errors=errors)

    # ----- cambia tipo (interruttore <-> luce) ------------------------
    async def async_step_change_types(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        roles = [dict(r) for r in entry.data[CONF_ROLES]]
        # Se l'entita' ha gia' adottato un entity ID non puo' cambiare dominio.
        editable = [
            r for r in roles if r[ROLE_DOMAIN] == "switch" and not r.get(ROLE_ADOPTED)
        ]
        if not editable:
            return self.async_abort(reason="nothing_to_change")
        if user_input is not None:
            registry = er.async_get(self.hass)
            for role in editable:
                wanted = user_input.get(_type_label(self.hass, role), logical_domain(role))
                if wanted == logical_domain(role):
                    continue
                logical = logical_entity_id(self.hass, entry.entry_id, role)
                if logical:
                    registry.async_remove(logical)
                set_exposure(role, wanted)
            return self.async_update_reload_and_abort(
                entry,
                data={**entry.data, CONF_ROLES: roles},
                reason="reconfigure_successful",
            )
        return self.async_show_form(
            step_id="change_types", data_schema=_types_schema(self.hass, editable)
        )

    # ----- adotta -----------------------------------------------------
    async def async_step_adopt(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        roles = entry.data[CONF_ROLES]
        todo = [
            r
            for r in roles
            if not r.get(ROLE_ADOPTED) and logical_domain(r) == r[ROLE_DOMAIN]
        ]
        if not todo:
            return self.async_abort(reason="nothing_to_adopt")
        if user_input is not None:
            picked = set(user_input.get(CONF_PICK, []))
            updated = []
            for role in roles:
                if role[ROLE_KEY] in picked:
                    result = await async_adopt_role(self.hass, entry.entry_id, role)
                    role = {**role, ROLE_ADOPTED: result}
                updated.append(role)
            return self.async_update_reload_and_abort(
                entry,
                data={**entry.data, CONF_ROLES: updated},
                reason="reconfigure_successful",
            )
        registry_ids = {
            r[ROLE_KEY]: resolve_source(self.hass, r[ROLE_SOURCE]) or "?" for r in todo
        }
        schema = vol.Schema(
            {
                vol.Required(CONF_PICK, default=[r[ROLE_KEY] for r in todo]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=r[ROLE_KEY],
                                label=f"{r[ROLE_NAME]} ({registry_ids[r[ROLE_KEY]]})",
                            )
                            for r in todo
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(step_id="adopt", data_schema=schema)

    # ----- rimuovi scudo ----------------------------------------------
    async def async_step_remove(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            if user_input.get(CONF_CONFIRM):
                if user_input.get("restore", True):
                    for role in entry.data[CONF_ROLES]:
                        await async_unadopt_role(self.hass, entry.entry_id, role)
                if user_input.get("restore", True):
                    for recipe in entry.data.get(CONF_RECIPES, []):
                        await async_unadopt_recipe(
                            self.hass, entry.entry_id, recipe, _recipe_domain(recipe[RECIPE_TYPE])
                        )
                restore_entities(self.hass, entry.data.get(CONF_HIDDEN, []))
                self.hass.async_create_task(
                    self.hass.config_entries.async_remove(entry.entry_id)
                )
                return self.async_abort(reason="removed")
            return self.async_abort(reason="cancelled")
        schema = vol.Schema(
            {
                vol.Required("restore", default=True): selector.BooleanSelector(),
                vol.Required(CONF_CONFIRM, default=False): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="remove", data_schema=schema)
