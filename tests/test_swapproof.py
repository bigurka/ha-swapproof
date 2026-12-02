"""Test di SwapProof su un Home Assistant vero (pytest-homeassistant-custom-component)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockEntityPlatform,
    async_fire_time_changed,
)

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.button import ButtonEntity
from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.swapproof.const import CONF_ROLES, DOMAIN
from custom_components.swapproof.roles import build_roles
from custom_components.swapproof.source import Candidate, propose_matches, source_for

# ----------------------------------------------------------------------
# Hardware finto: entita' vere (con registro e dispositivo) di un'integrazione "fakehw"
# ----------------------------------------------------------------------


class FakeSwitch(SwitchEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid: str, name: str, device: str) -> None:
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_is_on = False
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", device)})

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class FakeSensor(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid, name, device, unit="W", device_class="power", value=100.0):
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = "measurement"
        self._attr_native_value = value
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", device)})


class FakeBinary(BinarySensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid, name, device):
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_is_on = False
        self._attr_device_class = "opening"
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", device)})


class FakeButton(ButtonEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid, name, device):
        self._attr_unique_id = uid
        self._attr_name = name
        self.presses = 0
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", device)})

    async def async_press(self) -> None:
        self.presses += 1


async def add_hardware(
    hass: HomeAssistant, entry: MockConfigEntry, device: str, prefix: str, *, kw: bool = False
) -> dict[str, Any]:
    """Aggiunge uno switch, un sensore, un binary_sensor e un button a un dispositivo."""
    ents = {
        "switch": FakeSwitch(f"{device}_sw", f"{prefix} relay", device),
        "sensor": FakeSensor(
            f"{device}_pw",
            f"{prefix} power",
            device,
            unit="kW" if kw else "W",
            value=0.1 if kw else 100.0,
        ),
        "binary_sensor": FakeBinary(f"{device}_op", f"{prefix} open", device),
        "button": FakeButton(f"{device}_bt", f"{prefix} reset", device),
    }
    for domain, entity in ents.items():
        platform = MockEntityPlatform(hass, domain=domain, platform_name="fakehw")
        platform.config_entry = entry
        await platform.async_add_entities([entity])
    await hass.async_block_till_done()
    return ents


@pytest.fixture
async def hw(hass: HomeAssistant) -> dict[str, Any]:
    for comp in ("switch", "sensor", "binary_sensor", "button"):
        assert await async_setup_component(hass, comp, {})
    entry = MockConfigEntry(domain="fakehw")
    entry.add_to_hass(hass)
    old = await add_hardware(hass, entry, "old", "Boiler")
    new = await add_hardware(hass, entry, "new", "Spare", kw=True)
    dev_reg = dr.async_get(hass)
    return {
        "entry": entry,
        "old": old,
        "new": new,
        "old_device": dev_reg.async_get_device_by_identifier(
            ("fakehw", "old"), entry.entry_id
        ).id,
        "new_device": dev_reg.async_get_device_by_identifier(
            ("fakehw", "new"), entry.entry_id
        ).id,
    }


ORDER = ["switch", "sensor", "binary_sensor", "button"]


def type_key(result) -> str:
    """Nome della riga (con l'entita' fisica tra parentesi) nel passo dei tipi."""
    keys = [str(k) for k in result["data_schema"].schema]
    assert len(keys) == 1 and keys[0].startswith("Boiler relay (")
    return keys[0]


def phys(hw, which: str, domain: str) -> str:
    """entity_id attuale di un'entita' fisica finta ('old' o 'new')."""
    return hw[which][domain].entity_id


def role_ids(hw) -> list[str]:
    return [phys(hw, "old", d) for d in ORDER]


def logical(hass: HomeAssistant, entry: MockConfigEntry, domain: str) -> str:
    """entity_id attuale dell'entita' logica del ruolo (r1..r4 nell'ordine ORDER)."""
    key = f"r{ORDER.index(domain) + 1}"
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")


async def make_shield(
    hass: HomeAssistant, hw, *, adopt: bool = False
) -> MockConfigEntry:
    roles = build_roles(hass, role_ids(hw), adopt=adopt)
    entry = MockConfigEntry(domain=DOMAIN, title="Caldaia", data={CONF_ROLES: roles})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


# ----------------------------------------------------------------------
# Specchi
# ----------------------------------------------------------------------


async def test_mirrors_copy_state_and_attributes(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    assert entry.state is ConfigEntryState.LOADED

    sensor = hass.states.get(logical(hass, entry, "sensor"))
    assert sensor is not None
    assert float(sensor.state) == 100.0
    assert sensor.attributes["unit_of_measurement"] == "W"
    assert sensor.attributes["device_class"] == "power"
    assert sensor.attributes["state_class"] == "measurement"

    binary_id = logical(hass, entry, "binary_sensor")
    assert hass.states.get(binary_id).state == "off"
    assert hass.states.get(binary_id).attributes["device_class"] == "opening"

    hw["old"]["binary_sensor"]._attr_is_on = True
    hw["old"]["binary_sensor"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(binary_id).state == "on"


async def test_switch_forwards_commands_and_button_press(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    sw = logical(hass, entry, "switch")
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    assert hass.states.get(sw).state == "on"

    await hass.services.async_call(
        "button", "press", {"entity_id": logical(hass, entry, "button")}, blocking=True
    )
    assert hw["old"]["button"].presses == 1


async def test_unavailable_follows_source(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    hw["old"]["switch"]._attr_available = False
    hw["old"]["switch"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(logical(hass, entry, "switch")).state == "unavailable"


async def test_follows_source_rename(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    er.async_get(hass).async_update_entity(
        phys(hw, "old", "switch"), new_entity_id="switch.renamed_relay"
    )
    await hass.async_block_till_done()
    hw["old"]["switch"]._attr_is_on = True
    hw["old"]["switch"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(logical(hass, entry, "switch")).state == "on"


async def test_missing_source_raises_repair_issue(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    er.async_get(hass).async_remove(phys(hw, "old", "switch"))
    await hass.async_block_till_done()
    issues = [i for i in ir.async_get(hass).issues.values() if i.domain == DOMAIN]
    assert len(issues) == 1
    assert hass.states.get(logical(hass, entry, "switch")).state == "unavailable"


async def test_device_triggers_and_actions_exist(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    assert await async_setup_component(hass, "device_automation", {})
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, [device.id]
    )
    actions = await async_get_device_automations(
        hass, DeviceAutomationType.ACTION, [device.id]
    )
    assert any(t.get("domain") == "switch" for t in triggers[device.id])
    assert any(a.get("domain") == "switch" for a in actions[device.id])


# ----------------------------------------------------------------------
# Wizard: creazione
# ----------------------------------------------------------------------


async def _create_via_flow(hass, hw, *, adopt: bool, light: bool = False, hide: bool = True):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Caldaia", "device": hw["old_device"]}
    )
    assert result["step_id"] == "roles"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"entities": role_ids(hw), "extra": [], "adopt": adopt, "hide": hide},
    )
    # C'e' un interruttore: il wizard chiede se resta tale o diventa luce.
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "types"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {type_key(result): "light" if light else "switch"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


async def test_flow_create(hass: HomeAssistant, hw) -> None:
    entry = await _create_via_flow(hass, hw, adopt=False)
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.data[CONF_ROLES]) == 4
    # Gli ID fisici non sono cambiati.
    assert er.async_get(hass).async_get(phys(hw, "old", "switch")).platform == "fakehw"


async def test_flow_requires_at_least_one_entity(hass: HomeAssistant, hw) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Vuoto"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"extra": [], "adopt": False}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_roles"}


async def test_flow_create_with_adopt(hass: HomeAssistant, hw) -> None:
    sw_id = phys(hw, "old", "switch")
    pw_id = phys(hw, "old", "sensor")
    entry = await _create_via_flow(hass, hw, adopt=True)
    reg = er.async_get(hass)
    # La logica ha preso l'ID, la fisica e' diventata *_hw.
    assert reg.async_get(sw_id).platform == DOMAIN
    assert reg.async_get(f"{sw_id}_hw").platform == "fakehw"
    assert reg.async_get(pw_id).platform == DOMAIN
    assert all(r["adopted"] for r in entry.data[CONF_ROLES])
    # L'automazione "vecchia" che usa l'ID originale ora comanda l'hardware via logica.
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw_id}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(f"{sw_id}_hw").state == "on"
    assert hass.states.get(sw_id).state == "on"


# ----------------------------------------------------------------------
# Wizard: sostituzione, adozione, rimozione
# ----------------------------------------------------------------------


async def test_replace_device(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "replace_device"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": hw["new_device"]}
    )
    assert result["step_id"] == "map"
    defaults = {
        str(k): k.default() for k in result["data_schema"].schema if hasattr(k, "default")
    }
    assert defaults["Boiler relay"] == phys(hw, "new", "switch")
    assert defaults["Boiler power"] == phys(hw, "new", "sensor")
    assert defaults["Boiler open"] == phys(hw, "new", "binary_sensor")
    assert defaults["Boiler reset"] == phys(hw, "new", "button")

    result = await hass.config_entries.flow.async_configure(result["flow_id"], defaults)
    assert result["step_id"] == "confirm_map"
    # Il sensore passa da W a kW: l'anteprima deve avvisare.
    assert "⚠" in result["description_placeholders"]["changes"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    # Stessi entity_id logici, nuova sorgente.
    hw["new"]["switch"]._attr_is_on = True
    hw["new"]["switch"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(logical(hass, entry, "switch")).state == "on"
    sensor = hass.states.get(logical(hass, entry, "sensor"))
    assert sensor.attributes["unit_of_measurement"] == "kW"


async def test_adopt_then_remove_restores_ids(hass: HomeAssistant, hw) -> None:
    sw_id = phys(hw, "old", "switch")
    entry = await make_shield(hass, hw)
    reg = er.async_get(hass)

    # Adotta dal menu Riconfigura.
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "adopt"}
    )
    picked = [o["value"] for o in result["data_schema"].schema["pick"].config["options"]]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pick": picked}
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert reg.async_get(sw_id).platform == DOMAIN

    # Rimuovi con ripristino degli ID.
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "remove"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"restore": True, "confirm": True}
    )
    assert result["reason"] == "removed"
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(entry.entry_id) is None
    assert reg.async_get(sw_id).platform == "fakehw"
    assert hass.states.get(sw_id) is not None


# ----------------------------------------------------------------------
# Abbinamento automatico (logica pura)
# ----------------------------------------------------------------------


def test_propose_matches_prefers_device_class_and_unit() -> None:
    roles = [
        {"key": "r1", "domain": "sensor", "fp": {"device_class": "power", "unit": "W"}},
        {"key": "r2", "domain": "sensor", "fp": {"device_class": "energy", "unit": "kWh"}},
        {"key": "r3", "domain": "switch", "fp": {}},
    ]
    cands = [
        Candidate("sensor.b", "sensor", {"device_class": "energy", "unit": "kWh"}),
        Candidate("sensor.a", "sensor", {"device_class": "power", "unit": "W"}),
        Candidate("switch.x", "switch", {}),
    ]
    assert propose_matches(roles, cands) == {
        "r1": "sensor.a",
        "r2": "sensor.b",
        "r3": "switch.x",  # unica coppia rimasta nel dominio
    }


# ----------------------------------------------------------------------
# Casi limite aggiuntivi
# ----------------------------------------------------------------------


async def test_sensor_unknown_and_non_numeric_become_unknown(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    sensor_id = logical(hass, entry, "sensor")
    hw["old"]["sensor"]._attr_native_value = None
    hw["old"]["sensor"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(sensor_id).state == "unknown"


async def test_edit_roles_removes_and_adds(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    button_logical = logical(hass, entry, "button")
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "edit_roles"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"remove": ["r4"], "extra": [phys(hw, "new", "button")], "adopt": False},
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    keys = [r["key"] for r in entry.data[CONF_ROLES]]
    # r4 tolto, il nuovo pulsante riprende la prima chiave libera (r4) con nome "Spare reset".
    assert keys == ["r1", "r2", "r3", "r4"]
    assert entry.data[CONF_ROLES][3]["name"] == "Spare reset"
    assert er.async_get(hass).async_get(button_logical) is not None


# ----------------------------------------------------------------------
# v0.1.1: entita' principale, interruttore -> luce, entita' hardware nascoste
# ----------------------------------------------------------------------


async def test_main_entity_takes_device_name(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    reg = er.async_get(hass)
    # Lo switch e' la principale: entity_id dal nome del dispositivo, non dall'hardware.
    assert logical(hass, entry, "switch") == "switch.caldaia"
    assert logical(hass, entry, "sensor") == "sensor.caldaia_boiler_power"
    roles = entry.data[CONF_ROLES]
    assert [r["main"] for r in roles] == [True, False, False, False]
    assert reg.async_get("switch.caldaia").platform == DOMAIN


async def test_switch_exposed_as_light_without_extra_entity(hass: HomeAssistant, hw) -> None:
    entry = await _create_via_flow(hass, hw, adopt=False, light=True)
    reg = er.async_get(hass)
    light_id = reg.async_get_entity_id("light", DOMAIN, f"{entry.entry_id}_r1")
    assert light_id == "light.caldaia"
    assert reg.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_r1") is None
    # Nessun helper "switch_as_x" e nessuna entita' nascosta in piu'.
    assert not [e for e in reg.entities.values() if e.platform == "switch_as_x"]

    sw = phys(hw, "old", "switch")
    await hass.services.async_call("light", "turn_on", {"entity_id": light_id}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(sw).state == "on"
    assert hass.states.get(light_id).state == "on"
    await hass.services.async_call("light", "turn_off", {"entity_id": light_id}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(light_id).state == "off"
    # Adozione non applicabile alla luce.
    assert not entry.data[CONF_ROLES][0]["adopted"]


async def test_hardware_entities_hidden_and_restored(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    entry = await _create_via_flow(hass, hw, adopt=False)
    old_ids = [phys(hw, "old", d) for d in ORDER]
    for eid in old_ids:
        assert reg.async_get(eid).hidden_by is er.RegistryEntryHider.USER
    # Le entita' del dispositivo "nuovo" non sono toccate.
    assert reg.async_get(phys(hw, "new", "switch")).hidden_by is None
    assert len(entry.data["hidden"]) == 4

    # Rimuovendo SwapProof tornano visibili.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "remove"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"restore": True, "confirm": True}
    )
    await hass.async_block_till_done()
    for eid in old_ids:
        assert reg.async_get(eid).hidden_by is None


async def test_hide_can_be_disabled(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    await _create_via_flow(hass, hw, adopt=False, hide=False)
    assert reg.async_get(phys(hw, "old", "switch")).hidden_by is None


async def test_user_hidden_entity_is_not_restored(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    sensor = phys(hw, "old", "sensor")
    reg.async_update_entity(sensor, hidden_by=er.RegistryEntryHider.USER)
    entry = await _create_via_flow(hass, hw, adopt=False)
    assert reg.async_get(sensor).id not in entry.data["hidden"]


async def test_replace_device_moves_hidden_to_new_hardware(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    entry = await _create_via_flow(hass, hw, adopt=False)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "replace_device"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": hw["new_device"]}
    )
    defaults = {
        str(k): k.default() for k in result["data_schema"].schema if hasattr(k, "default")
    }
    result = await hass.config_entries.flow.async_configure(result["flow_id"], defaults)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    for d in ORDER:
        assert reg.async_get(phys(hw, "old", d)).hidden_by is None
        assert reg.async_get(phys(hw, "new", d)).hidden_by is er.RegistryEntryHider.USER


async def test_change_type_switch_to_light(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    reg = er.async_get(hass)
    assert reg.async_get("switch.caldaia") is not None
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "change_types"}
    )
    assert result["step_id"] == "change_types"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {type_key(result): "light"}
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert reg.async_get("switch.caldaia") is None
    assert hass.states.get("light.caldaia") is not None


async def test_change_main_entity(hass: HomeAssistant, hw) -> None:
    entry = await make_shield(hass, hw)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "edit_roles"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"main": "r2", "remove": [], "extra": [], "adopt": False}
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    mains = [r["key"] for r in entry.data[CONF_ROLES] if r["main"]]
    assert mains == ["r2"]


# ----------------------------------------------------------------------
# v0.1.2: altri tipi di entita' per uno switch (ventilatore, serratura, ...)
# ----------------------------------------------------------------------

# tipo -> (stato con switch spento, comando "attiva", servizio attiva, comando "disattiva", servizio disattiva, stato con switch acceso)
EXPOSURES = {
    "fan": ("off", "fan", "turn_on", "turn_off", "on"),
    "siren": ("off", "siren", "turn_on", "turn_off", "on"),
    "lock": ("locked", "lock", "unlock", "lock", "unlocked"),
    "valve": ("closed", "valve", "open_valve", "close_valve", "open"),
    "cover": ("closed", "cover", "open_cover", "close_cover", "open"),
}


@pytest.mark.parametrize("kind", sorted(EXPOSURES))
async def test_switch_exposed_as_other_types(hass: HomeAssistant, hw, kind: str) -> None:
    from custom_components.swapproof.roles import set_exposure

    off_state, domain, on_service, off_service, on_state = EXPOSURES[kind]
    roles = build_roles(hass, [phys(hw, "old", "switch")], adopt=False)
    set_exposure(roles[0], kind)
    entry = MockConfigEntry(domain=DOMAIN, title="Caldaia", data={CONF_ROLES: roles})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(kind, DOMAIN, f"{entry.entry_id}_r1")
    assert eid == f"{kind}.caldaia"
    assert reg.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_r1") is None
    assert hass.states.get(eid).state == off_state

    await hass.services.async_call(domain, on_service, {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    assert hass.states.get(eid).state == on_state

    await hass.services.async_call(domain, off_service, {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "off"
    assert hass.states.get(eid).state == off_state


async def test_types_step_offers_all_types(hass: HomeAssistant, hw) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Caldaia", "device": hw["old_device"]}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"entities": role_ids(hw), "extra": [], "adopt": False, "hide": True},
    )
    assert result["step_id"] == "types"
    selector = next(iter(result["data_schema"].schema.values()))
    assert list(selector.config["options"]) == [
        "switch", "light", "fan", "lock", "siren", "valve", "cover"
    ]
    # Con una valvola come unica "azione", l'entita' principale e' la valvola.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {type_key(result): "valve"}
    )
    entry = result["result"]
    roles = entry.data[CONF_ROLES]
    assert [r["main"] for r in roles] == [True, False, False, False]
    assert roles[0]["as"] == "valve"


# ----------------------------------------------------------------------
# v0.2.0: valvola con feedback e allarme
# ----------------------------------------------------------------------


async def make_valve(
    hass: HomeAssistant,
    hw,
    *,
    open_sensor: bool = True,
    closed_sensor: bool = False,
    open_time: float = 10,
    close_time: float = 20,
) -> MockConfigEntry:
    params: dict[str, Any] = {
        "command": source_for(hass, phys(hw, "old", "switch")),
        "open_time": open_time,
        "close_time": close_time,
    }
    if open_sensor:
        params["open_sensor"] = source_for(hass, phys(hw, "old", "binary_sensor"))
    if closed_sensor:
        params["closed_sensor"] = source_for(hass, phys(hw, "new", "binary_sensor"))
    recipe = {"key": "c1", "type": "valve_feedback", "name": "Caldaia", "params": params}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Caldaia", data={CONF_ROLES: [], "recipes": [recipe]}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def valve_ids(hass: HomeAssistant, entry) -> tuple[str, str]:
    reg = er.async_get(hass)
    valve = reg.async_get_entity_id("valve", DOMAIN, f"{entry.entry_id}_c1")
    problem = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{entry.entry_id}_c1_problem")
    assert valve and problem
    return valve, problem


async def set_binary(hass: HomeAssistant, entity, on: bool) -> None:
    entity._attr_is_on = on
    entity.async_write_ha_state()
    await hass.async_block_till_done()


async def tick(hass: HomeAssistant, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_valve_opens_with_feedback(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw)
    valve, problem = valve_ids(hass, entry)
    assert valve == "valve.caldaia"
    assert hass.states.get(valve).state == "closed"
    assert hass.states.get(problem).state == "off"

    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    assert hass.states.get(valve).state == "opening"

    await set_binary(hass, hw["old"]["binary_sensor"], True)
    assert hass.states.get(valve).state == "open"
    assert hass.states.get(problem).state == "off"


async def test_valve_alarm_when_it_does_not_open(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw)
    valve, problem = valve_ids(hass, entry)
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()

    await tick(hass, 5)
    assert hass.states.get(problem).state == "off"
    assert hass.states.get(valve).state == "opening"

    await tick(hass, 11)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["reason"] == "not_opened"
    assert hass.states.get(valve).state == "unknown"

    # Il feedback arriva in ritardo: tutto rientra.
    await set_binary(hass, hw["old"]["binary_sensor"], True)
    assert hass.states.get(valve).state == "open"
    assert hass.states.get(problem).state == "off"


async def test_valve_alarm_when_it_does_not_close(hass: HomeAssistant, hw) -> None:
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": phys(hw, "old", "switch")}, blocking=True
    )
    await set_binary(hass, hw["old"]["binary_sensor"], True)
    entry = await make_valve(hass, hw)
    valve, problem = valve_ids(hass, entry)
    assert hass.states.get(valve).state == "open"

    await hass.services.async_call("valve", "close_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(valve).state == "closing"
    await tick(hass, 11)  # il tempo per chiudere e' 20: ancora nessun allarme
    assert hass.states.get(problem).state == "off"
    await tick(hass, 21)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["reason"] == "not_closed"

    await set_binary(hass, hw["old"]["binary_sensor"], False)
    assert hass.states.get(valve).state == "closed"
    assert hass.states.get(problem).state == "off"


async def test_valve_new_command_clears_alarm(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw)
    valve, problem = valve_ids(hass, entry)
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await tick(hass, 11)
    assert hass.states.get(problem).state == "on"
    await hass.services.async_call("valve", "close_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    # Lo switch e' tornato spento e il sensore "aperta" e' spento: e' chiusa, allarme azzerato.
    assert hass.states.get(valve).state == "closed"
    assert hass.states.get(problem).state == "off"


async def test_valve_without_feedback_follows_command(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw, open_sensor=False)
    valve, problem = valve_ids(hass, entry)
    assert hass.states.get(valve).state == "closed"
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(valve).state == "open"
    await tick(hass, 120)
    assert hass.states.get(problem).state == "off"


async def test_valve_with_closed_sensor(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw, closed_sensor=True)
    valve, problem = valve_ids(hass, entry)
    # Sensore "chiusa" spento e sensore "aperta" spento, comando spento: non e' chiusa.
    assert hass.states.get(valve).state == "closing"
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    assert hass.states.get(valve).state == "closed"
    assert hass.states.get(problem).state == "off"


async def test_valve_unavailable_when_command_is_unavailable(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw)
    valve, _ = valve_ids(hass, entry)
    hw["old"]["switch"]._attr_available = False
    hw["old"]["switch"].async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(valve).state == "unavailable"


async def test_valve_flow_create_settings_and_remove(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Caldaia", "recipe": "valve_feedback"}
    )
    assert result["step_id"] == "valve"
    # Lo stesso sensore scelto come "aperta" e come "chiusa" e' un errore.
    bad = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "open_sensor": phys(hw, "old", "binary_sensor"),
            "closed_sensor": phys(hw, "old", "binary_sensor"),
            "open_time": 10,
            "close_time": 20,
        },
    )
    assert bad["errors"] == {"base": "same_entity"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "open_sensor": phys(hw, "old", "binary_sensor"),
            "open_time": 12,
            "close_time": 25,
            "hide": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    recipe = entry.data["recipes"][0]
    assert recipe["params"]["open_time"] == 12 and recipe["params"]["close_time"] == 25
    assert reg.async_get(phys(hw, "old", "switch")).hidden_by is er.RegistryEntryHider.USER
    assert reg.async_get(phys(hw, "old", "binary_sensor")).hidden_by is er.RegistryEntryHider.USER

    # Menu di un dispositivo senza specchi: niente voci che riguardano gli specchi.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["recipe_settings", "edit_roles", "events", "remove"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "recipe_settings"}
    )
    assert result["step_id"] == "recipe_settings"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "open_time": 30,
            "close_time": 40,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert entry.data["recipes"][0]["params"]["open_time"] == 30
    assert "open_sensor" not in entry.data["recipes"][0]["params"]
    # Il sensore tolto torna visibile, lo switch resta nascosto.
    assert reg.async_get(phys(hw, "old", "binary_sensor")).hidden_by is None
    assert reg.async_get(phys(hw, "old", "switch")).hidden_by is er.RegistryEntryHider.USER

    # Rimuovendo il dispositivo torna visibile anche lo switch.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "remove"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"restore": True, "confirm": True}
    )
    await hass.async_block_till_done()
    assert reg.async_get(phys(hw, "old", "switch")).hidden_by is None


async def test_valve_repeated_command_does_not_restart_the_clock(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw)
    valve, problem = valve_ids(hass, entry)
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    await tick(hass, 6)
    # Un'automazione ripete lo stesso comando mentre sta ancora aprendo.
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    # Il tempo massimo (10 s) e' contato dal primo comando, non dal secondo.
    await tick(hass, 11)
    assert hass.states.get(problem).state == "on"
    # Dopo l'allarme, un nuovo tentativo riparte da zero e azzera l'allarme.
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(problem).state == "off"
    assert hass.states.get(valve).state == "opening"


# ----------------------------------------------------------------------
# v0.2.0: adozione dell'entity ID di una valvola esistente (helper "switch come valvola")
# ----------------------------------------------------------------------


class FakeValve(ValveEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE
    _attr_reports_position = False

    def __init__(self, uid: str, name: str) -> None:
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_is_closed = True


async def test_valve_recipe_adopts_existing_valve_id_and_gives_it_back(
    hass: HomeAssistant, hw
) -> None:
    assert await async_setup_component(hass, "valve", {})
    platform = MockEntityPlatform(hass, domain="valve", platform_name="fakehw")
    platform.config_entry = hw["entry"]
    await platform.async_add_entities([FakeValve("old_valve", "Valvola ACS")])
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    old_id = "valve.valvola_acs"
    assert reg.async_get(old_id).platform == "fakehw"

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Valvola ACS", "recipe": "valve_feedback"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "open_sensor": phys(hw, "old", "binary_sensor"),
            "open_time": 90,
            "close_time": 400,
            "adopt_entity": old_id,
            "hide": False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()

    # La valvola SwapProof ha preso l'ID; quella vecchia e' diventata *_hw.
    assert reg.async_get(old_id).platform == DOMAIN
    assert reg.async_get(f"{old_id}_hw").platform == "fakehw"
    adopted = entry.data["recipes"][0]["adopted"]
    assert adopted["entity_id"] == old_id and adopted["physical"] == f"{old_id}_hw"
    assert hass.states.get(old_id) is not None
    # Il comando sul vecchio ID ora passa dal motore con feedback.
    await hass.services.async_call("valve", "open_valve", {"entity_id": old_id}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    assert hass.states.get(old_id).state == "opening"

    # Rimuovendo con ripristino, l'ID torna alla valvola originale.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "remove"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"restore": True, "confirm": True}
    )
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(entry.entry_id) is None
    assert reg.async_get(old_id).platform == "fakehw"
    assert reg.async_get(f"{old_id}_hw") is None


# ----------------------------------------------------------------------
# v0.2.1: cancello e portone a impulso, senza feedback
# ----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_gap(monkeypatch) -> None:
    """Niente attesa reale tra due impulsi consecutivi nei test."""
    import custom_components.swapproof.timed_cover as timed_cover

    async def no_wait(self) -> None:
        return None

    # Con l'orologio finto (freezer) asyncio.sleep non finirebbe mai.
    monkeypatch.setattr(timed_cover.TimedCoverController, "_pause_between_pulses", no_wait)


@pytest.fixture(autouse=True)
async def _unload_swapproof(hass: HomeAssistant):
    """A fine prova scarica i dispositivi: ferma i timer ancora in corso."""
    yield
    for entry in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def make_gate(
    hass: HomeAssistant,
    hw,
    *,
    kind: str = "gate_timed",
    partial: bool = False,
    photocell: bool = False,
    closed_sensor: bool = False,
) -> tuple[MockConfigEntry, list[str]]:
    params: dict[str, Any] = {
        "command": source_for(hass, phys(hw, "old", "switch")),
        "pulse_time": 0.1,
        "open_time": 20,
        "auto_close": 0 if kind == "door_timed" else 30,
        "cover_class": "garage" if kind == "door_timed" else "gate",
        "close_time": 25,
        "partial_open_time": 8,
        "partial_close_time": 8,
    }
    if partial:
        params["partial_command"] = source_for(hass, phys(hw, "new", "switch"))
    if photocell:
        params["photocell"] = source_for(hass, phys(hw, "old", "binary_sensor"))
    if closed_sensor:
        params["closed_sensor"] = source_for(hass, phys(hw, "new", "binary_sensor"))
    recipe = {"key": "c1", "type": "pulse_cover", "name": "Cancello", "params": params}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Cancello", data={CONF_ROLES: [], "recipes": [recipe]}, version=2
    )
    entry.add_to_hass(hass)
    pulses: list[str] = []
    original = hw["old"]["switch"].async_turn_on

    async def counting_turn_on(**kwargs: Any) -> None:
        pulses.append("main")
        await original(**kwargs)

    hw["old"]["switch"].async_turn_on = counting_turn_on
    if partial:
        original_partial = hw["new"]["switch"].async_turn_on

        async def counting_partial(**kwargs: Any) -> None:
            pulses.append("partial")
            await original_partial(**kwargs)

        hw["new"]["switch"].async_turn_on = counting_partial
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, pulses


def cover_id(hass: HomeAssistant, entry) -> str:
    eid = er.async_get(hass).async_get_entity_id("cover", DOMAIN, f"{entry.entry_id}_c1")
    assert eid
    return eid


def button_id(hass: HomeAssistant, entry, kind: str) -> str:
    eid = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_c1_{kind}")
    assert eid
    return eid


async def wait_seconds(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def cover_call(hass: HomeAssistant, service: str, eid: str) -> None:
    await hass.services.async_call("cover", service, {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()


def phase(hass: HomeAssistant, eid: str) -> str:
    return hass.states.get(eid).attributes["phase"]


async def test_gate_full_sequence(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    assert eid == "cover.cancello"
    state = hass.states.get(eid)
    assert state.state == "closed"
    assert state.attributes["device_class"] == "gate"
    assert state.attributes["assumed_state"] is True
    assert state.attributes["estimated"] is True

    await cover_call(hass, "open_cover", eid)
    assert pulses == ["main"]
    assert hass.states.get(eid).state == "opening"
    await wait_seconds(hass, freezer, 21)
    assert hass.states.get(eid).state == "open" and phase(hass, eid) == "pause"
    await wait_seconds(hass, freezer, 31)  # pausa finita: chiusura automatica del cancello
    assert hass.states.get(eid).state == "closing"
    assert pulses == ["main"]  # nessun impulso in piu': la chiusura la fa il cancello
    await wait_seconds(hass, freezer, 26)
    assert hass.states.get(eid).state == "closed"


async def test_gate_pulse_during_pause_blocks_then_closes(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 21)
    assert phase(hass, eid) == "pause"

    await cover_call(hass, "stop_cover", eid)  # l'impulso in pausa blocca la chiusura
    assert pulses == ["main", "main"]
    assert hass.states.get(eid).state == "open" and phase(hass, eid) == "open_blocked"
    await wait_seconds(hass, freezer, 300)
    assert hass.states.get(eid).state == "open"  # non si richiude da solo

    await cover_call(hass, "close_cover", eid)  # per chiudere serve un altro impulso
    assert pulses == ["main", "main", "main"]
    assert hass.states.get(eid).state == "closing"
    await wait_seconds(hass, freezer, 26)
    assert hass.states.get(eid).state == "closed"


async def test_gate_stop_midway_then_next_pulse_goes_back(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 5)
    await cover_call(hass, "stop_cover", eid)
    assert phase(hass, eid) == "stopped" and hass.states.get(eid).state == "open"
    await wait_seconds(hass, freezer, 200)
    assert phase(hass, eid) == "stopped"  # fermo: nessun timer in corso
    await cover_call(hass, "close_cover", eid)  # dopo l'apertura, il prossimo impulso richiude
    assert pulses == ["main", "main", "main"]
    assert hass.states.get(eid).state == "closing"


async def test_gate_open_while_closing_stops_then_reopens(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 21)
    await wait_seconds(hass, freezer, 31)
    assert hass.states.get(eid).state == "closing"
    pulses.clear()
    await cover_call(hass, "open_cover", eid)
    assert pulses == ["main", "main"]  # ferma e poi riparte nella direzione opposta
    assert hass.states.get(eid).state == "opening"


async def test_gate_open_command_is_idempotent(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    await cover_call(hass, "open_cover", eid)
    await cover_call(hass, "open_cover", eid)  # gia' in apertura: nessun impulso in piu'
    assert pulses == ["main"]
    await wait_seconds(hass, freezer, 21)
    await cover_call(hass, "open_cover", eid)  # in pausa, e' gia' aperto
    assert pulses == ["main"]


async def test_gate_photocell_freezes_times(hass: HomeAssistant, hw, freezer) -> None:
    entry, _ = await make_gate(hass, hw, photocell=True)
    eid = cover_id(hass, entry)
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 21)  # in pausa (30 s)
    await wait_seconds(hass, freezer, 20)  # ne restano 10
    assert phase(hass, eid) == "pause"
    await set_binary(hass, hw["old"]["binary_sensor"], True)  # fotocellule interrotte
    await wait_seconds(hass, freezer, 120)
    assert phase(hass, eid) == "pause"  # il conto e' congelato
    await set_binary(hass, hw["old"]["binary_sensor"], False)
    await wait_seconds(hass, freezer, 5)
    assert phase(hass, eid) == "pause"
    await wait_seconds(hass, freezer, 6)
    assert hass.states.get(eid).state == "closing"


async def test_door_stays_open_until_next_pulse(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw, kind="door_timed")
    eid = cover_id(hass, entry)
    assert hass.states.get(eid).attributes["device_class"] == "garage"
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 21)
    assert hass.states.get(eid).state == "open" and phase(hass, eid) == "open"
    await wait_seconds(hass, freezer, 3600)
    assert hass.states.get(eid).state == "open"  # il sezionale non si richiude da solo
    await cover_call(hass, "close_cover", eid)
    assert pulses == ["main", "main"]
    assert hass.states.get(eid).state == "closing"
    await wait_seconds(hass, freezer, 26)
    assert hass.states.get(eid).state == "closed"


async def test_gate_partial_opening(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw, partial=True)
    eid = cover_id(hass, entry)
    await hass.services.async_call(
        "button", "press", {"entity_id": button_id(hass, entry, "partial")}, blocking=True
    )
    await hass.async_block_till_done()
    assert pulses == ["partial"]
    assert phase(hass, eid) == "opening_partial"
    await wait_seconds(hass, freezer, 9)
    assert phase(hass, eid) == "pause"
    await wait_seconds(hass, freezer, 31)
    assert hass.states.get(eid).state == "closing"
    await wait_seconds(hass, freezer, 9)  # dopo il pedonale chiude nel tempo parziale
    assert hass.states.get(eid).state == "closed"


async def test_gate_resync_buttons(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    eid = cover_id(hass, entry)
    await hass.services.async_call(
        "button", "press", {"entity_id": button_id(hass, entry, "mark_open")}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "open" and pulses == []
    await hass.services.async_call(
        "button", "press", {"entity_id": button_id(hass, entry, "mark_closed")}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "closed" and pulses == []


async def test_gate_closed_sensor_corrects_the_estimate(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw, closed_sensor=True)
    eid = cover_id(hass, entry)
    assert hass.states.get(eid).attributes["estimated"] is False
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    assert hass.states.get(eid).state == "closed"
    # Aperto da fuori (telecomando): il sensore "chiuso" si spegne e parte la sequenza.
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    assert hass.states.get(eid).state == "opening" and pulses == []
    # Il sensore "chiuso" torna acceso mentre si sta chiudendo: la stima si corregge subito.
    await wait_seconds(hass, freezer, 21)
    await wait_seconds(hass, freezer, 31)
    assert hass.states.get(eid).state == "closing"
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    assert hass.states.get(eid).state == "closed"


async def test_gate_flow_create_settings_and_remove(hass: HomeAssistant, hw) -> None:
    reg = er.async_get(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Cancello", "recipe": "pulse_cover"}
    )
    assert result["step_id"] == "pulse_cover"
    fields = [str(k) for k in result["data_schema"].schema]
    assert {
        "command", "cover_class", "pulse_time", "open_time", "auto_close", "close_time", "photocell"
    } <= set(fields)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "partial_command": phys(hw, "new", "switch"),
            "pulse_time": 1.0,
            "cover_class": "gate",
            "open_time": 18,
            "auto_close": 40,
            "close_time": 22,
            "partial_open_time": 7,
            "partial_close_time": 7,
            "hide": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    params = entry.data["recipes"][0]["params"]
    assert params["auto_close"] == 40 and params["partial_open_time"] == 7
    assert params["cover_class"] == "gate"
    assert entry.version == 2 and entry.data["recipes"][0]["type"] == "pulse_cover"
    assert reg.async_get(phys(hw, "old", "switch")).hidden_by is er.RegistryEntryHider.USER
    assert reg.async_get(phys(hw, "new", "switch")).hidden_by is er.RegistryEntryHider.USER
    assert hass.states.get("cover.cancello").state == "closed"
    # Il pulsante dell'apertura parziale esiste perche' c'e' lo switch parziale.
    assert reg.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_c1_partial")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert result["menu_options"] == ["recipe_settings", "edit_roles", "events", "remove"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "recipe_settings"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"command": phys(hw, "old", "switch"), "cover_class": "garage", "pulse_time": 1.0,
         "open_time": 18, "auto_close": 99, "close_time": 22},
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert entry.data["recipes"][0]["params"]["auto_close"] == 99
    assert entry.data["recipes"][0]["params"]["cover_class"] == "garage"
    # Il pulsante parziale sparisce se togli lo switch parziale; lo switch torna visibile.
    assert reg.async_get(phys(hw, "new", "switch")).hidden_by is None


async def test_pulse_cover_flow_is_one_form_for_gate_and_door(hass: HomeAssistant, hw) -> None:
    """Un solo modulo: la chiusura automatica (0 = nessuna) decide se e' cancello o portone."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    options = [o for o in result["data_schema"].schema["recipe"].config["options"]]
    assert "pulse_cover" in options and "gate_timed" not in options and "door_timed" not in options
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Portone", "recipe": "pulse_cover"}
    )
    keys = {str(k): k for k in result["data_schema"].schema}
    assert "auto_close" in keys and "photocell" in keys
    assert keys["auto_close"].default() == 0  # per default nessuna chiusura automatica
    assert keys["cover_class"].default() == "gate"


async def test_gate_pulse_time_zero_does_not_switch_off(hass: HomeAssistant, hw, freezer) -> None:
    """Con durata 0 l'impulso lo fa lo Shelly: SwapProof accende e basta."""
    entry, pulses = await make_gate(hass, hw)
    # Rifaccio la ricetta con durata 0 ricaricando la entry.
    recipes = [dict(r, params={**r["params"], "pulse_time": 0}) for r in entry.data["recipes"]]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "recipes": recipes})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    eid = cover_id(hass, entry)
    off_calls: list[int] = []
    original_off = hw["old"]["switch"].async_turn_off

    async def counting_off(**kwargs: Any) -> None:
        off_calls.append(1)
        await original_off(**kwargs)

    hw["old"]["switch"].async_turn_off = counting_off
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 5)
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    assert off_calls == []


async def test_gate_set_position_chooses_between_partial_and_full(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw, partial=True)
    eid = cover_id(hass, entry)
    state = hass.states.get(eid)
    assert state.attributes["current_position"] == 0
    assert state.attributes["supported_features"] & 4  # SET_POSITION

    # 50 = pedonale: parte l'impulso dello switch parziale, non quello principale
    await hass.services.async_call(
        "cover", "set_cover_position", {"entity_id": eid, "position": 50}, blocking=True
    )
    await hass.async_block_till_done()
    assert pulses == ["partial"]
    assert phase(hass, eid) == "opening_partial"
    assert hass.states.get(eid).attributes["current_position"] == 50
    await wait_seconds(hass, freezer, 9)  # pausa
    await wait_seconds(hass, freezer, 31)  # chiusura automatica
    await wait_seconds(hass, freezer, 9)
    assert hass.states.get(eid).state == "closed"
    assert hass.states.get(eid).attributes["current_position"] == 0

    # 100 = apertura completa: impulso principale
    pulses.clear()
    await hass.services.async_call(
        "cover", "set_cover_position", {"entity_id": eid, "position": 100}, blocking=True
    )
    await hass.async_block_till_done()
    assert pulses == ["main"]
    assert hass.states.get(eid).attributes["current_position"] == 100
    # Da aperto lo slider sul pedonale non fa nulla.
    await hass.services.async_call(
        "cover", "set_cover_position", {"entity_id": eid, "position": 30}, blocking=True
    )
    await hass.async_block_till_done()
    assert pulses == ["main"]
    # 0 = chiudi (in apertura: ferma e richiude)
    await hass.services.async_call(
        "cover", "set_cover_position", {"entity_id": eid, "position": 0}, blocking=True
    )
    await hass.async_block_till_done()
    assert pulses == ["main", "main", "main"]


async def test_position_is_not_offered_without_partial_switch(hass: HomeAssistant, hw) -> None:
    entry, _ = await make_gate(hass, hw)
    state = hass.states.get(cover_id(hass, entry))
    assert not state.attributes["supported_features"] & 4
    assert "current_position" not in state.attributes


async def test_gate_buttons_have_matching_icons(hass: HomeAssistant, hw) -> None:
    entry, _ = await make_gate(hass, hw, partial=True)
    assert hass.states.get(button_id(hass, entry, "partial")).attributes["icon"] == "mdi:walk"
    assert hass.states.get(button_id(hass, entry, "mark_open")).attributes["icon"] == "mdi:gate-open"
    assert hass.states.get(button_id(hass, entry, "mark_closed")).attributes["icon"] == "mdi:gate"


# ----------------------------------------------------------------------
# v0.3.0: allarme del cancello/portone e calibrazione
# ----------------------------------------------------------------------


def problem_id(hass: HomeAssistant, entry) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_c1_problem"
    )


def cal_button(hass: HomeAssistant, entry, kind: str) -> str:
    eid = er.async_get(hass).async_get_entity_id(
        "button", DOMAIN, f"{entry.entry_id}_c1_cal_{kind}"
    )
    assert eid, kind
    return eid


def cal_sensor(hass: HomeAssistant, entry) -> str:
    eid = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_c1_calibration"
    )
    assert eid
    return eid


async def press(hass: HomeAssistant, eid: str) -> None:
    await hass.services.async_call("button", "press", {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()


async def test_gate_without_sensors_has_no_alarm(hass: HomeAssistant, hw) -> None:
    entry, _ = await make_gate(hass, hw)
    assert problem_id(hass, entry) is None


async def test_gate_alarm_when_closed_sensor_does_not_release(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, _ = await make_gate(hass, hw, closed_sensor=True)
    eid, problem = cover_id(hass, entry), problem_id(hass, entry)
    assert problem
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    await cover_call(hass, "open_cover", eid)
    await wait_seconds(hass, freezer, 21)  # fine corsa stimata: il sensore "chiuso" e' ancora acceso
    assert hass.states.get(problem).state == "off"  # tolleranza
    await wait_seconds(hass, freezer, 6)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["reason"] == "not_opened"
    # Il sensore si rilascia: la posizione e' confermata e l'allarme rientra.
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    assert hass.states.get(problem).state == "off"


async def test_gate_alarm_when_it_does_not_return_to_closed(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, _ = await make_gate(hass, hw, closed_sensor=True)
    eid, problem = cover_id(hass, entry), problem_id(hass, entry)
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    await cover_call(hass, "open_cover", eid)
    await set_binary(hass, hw["new"]["binary_sensor"], False)  # il cancello parte
    await wait_seconds(hass, freezer, 21)
    await wait_seconds(hass, freezer, 31)  # chiusura automatica
    await wait_seconds(hass, freezer, 26)  # fine corsa stimata di chiusura
    assert hass.states.get(problem).state == "off"
    await wait_seconds(hass, freezer, 6)
    assert hass.states.get(problem).state == "on"
    assert hass.states.get(problem).attributes["reason"] == "not_closed"
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    assert hass.states.get(problem).state == "off"
    assert hass.states.get(eid).state == "closed"


async def test_gate_alarm_not_raised_when_sensor_confirms_in_time(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, _ = await make_gate(hass, hw, closed_sensor=True)
    eid, problem = cover_id(hass, entry), problem_id(hass, entry)
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    await cover_call(hass, "open_cover", eid)
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    await wait_seconds(hass, freezer, 21)
    await wait_seconds(hass, freezer, 31)
    await wait_seconds(hass, freezer, 24)
    await set_binary(hass, hw["new"]["binary_sensor"], True)  # arriva prima del tempo stimato
    await wait_seconds(hass, freezer, 30)
    assert hass.states.get(problem).state == "off"


async def test_gate_partial_opening_does_not_alarm_on_closed_sensor(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, _ = await make_gate(hass, hw, partial=True, closed_sensor=True)
    problem = problem_id(hass, entry)
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    await press(hass, button_id(hass, entry, "partial"))
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    await wait_seconds(hass, freezer, 9)
    await wait_seconds(hass, freezer, 10)
    assert hass.states.get(problem).state == "off"


async def test_gate_calibration_full_cycle_and_apply(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw)
    sensor = cal_sensor(hass, entry)
    assert hass.states.get(sensor).state == "idle"

    await press(hass, cal_button(hass, entry, "start"))
    assert pulses == ["main"]
    assert hass.states.get(sensor).state == "wait_open"
    await wait_seconds(hass, freezer, 20.8)
    await press(hass, cal_button(hass, entry, "mark"))
    assert hass.states.get(sensor).state == "wait_pause_end"
    await wait_seconds(hass, freezer, 28.3)
    await press(hass, cal_button(hass, entry, "mark"))
    assert hass.states.get(sensor).state == "wait_closed"
    await wait_seconds(hass, freezer, 20.9)
    await press(hass, cal_button(hass, entry, "mark"))
    state = hass.states.get(sensor)
    assert state.state == "complete"
    assert state.attributes["measured"] == {
        "open_time": 20.8, "auto_close": 28.3, "close_time": 20.9
    }
    assert pulses == ["main"]  # la calibrazione da' un solo impulso, il resto lo fa il cancello
    assert hass.states.get(cover_id(hass, entry)).state == "closed"  # stima riallineata

    await press(hass, cal_button(hass, entry, "apply"))
    await hass.async_block_till_done()
    params = entry.data["recipes"][0]["params"]
    assert (params["open_time"], params["auto_close"], params["close_time"]) == (20.8, 28.3, 20.9)
    assert params["partial_open_time"] == 8  # il pedonale non e' toccato
    assert hass.data[DOMAIN][entry.entry_id]["c1"].open_time == 20.8  # la entry si e' ricaricata


async def test_gate_calibration_needs_closed_gate_and_running_session(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, pulses = await make_gate(hass, hw)
    with pytest.raises(HomeAssistantError):
        await press(hass, cal_button(hass, entry, "mark"))  # nessuna calibrazione in corso
    with pytest.raises(HomeAssistantError):
        await press(hass, cal_button(hass, entry, "apply"))  # niente da applicare
    await cover_call(hass, "open_cover", cover_id(hass, entry))
    with pytest.raises(HomeAssistantError):
        await press(hass, cal_button(hass, entry, "start"))  # il cancello non e' chiuso
    assert pulses == ["main"]  # nessun impulso in piu'
    assert hass.states.get(cal_sensor(hass, entry)).state == "idle"


async def test_gate_calibration_cancel(hass: HomeAssistant, hw) -> None:
    entry, _ = await make_gate(hass, hw)
    await press(hass, cal_button(hass, entry, "start"))
    with pytest.raises(HomeAssistantError):
        await press(hass, cal_button(hass, entry, "start"))  # gia' in corso
    await press(hass, cal_button(hass, entry, "cancel"))
    assert hass.states.get(cal_sensor(hass, entry)).state == "idle"


async def test_gate_partial_calibration_applies_only_partial_times(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry, pulses = await make_gate(hass, hw, partial=True)
    await press(hass, cal_button(hass, entry, "start_partial"))
    assert pulses == ["partial"]
    await wait_seconds(hass, freezer, 16.2)
    await press(hass, cal_button(hass, entry, "mark"))
    await wait_seconds(hass, freezer, 28.6)
    await press(hass, cal_button(hass, entry, "mark"))
    await wait_seconds(hass, freezer, 16.9)
    await press(hass, cal_button(hass, entry, "mark"))
    state = hass.states.get(cal_sensor(hass, entry))
    assert state.state == "complete"
    assert state.attributes["to_apply"] == {"partial_open_time": 16.2, "partial_close_time": 16.9}
    await press(hass, cal_button(hass, entry, "apply"))
    params = entry.data["recipes"][0]["params"]
    assert (params["partial_open_time"], params["partial_close_time"]) == (16.2, 16.9)
    assert params["open_time"] == 20 and params["auto_close"] == 30  # restano come prima


async def test_door_calibration_gives_the_close_pulse(hass: HomeAssistant, hw, freezer) -> None:
    entry, pulses = await make_gate(hass, hw, kind="door_timed")
    sensor = cal_sensor(hass, entry)
    await press(hass, cal_button(hass, entry, "start"))
    await wait_seconds(hass, freezer, 15)
    await press(hass, cal_button(hass, entry, "mark"))
    assert hass.states.get(sensor).state == "wait_close_command"
    await wait_seconds(hass, freezer, 5)
    await press(hass, cal_button(hass, entry, "mark"))  # da' l'impulso di chiusura
    assert pulses == ["main", "main"]
    assert hass.states.get(sensor).state == "wait_closed"
    await wait_seconds(hass, freezer, 12)
    await press(hass, cal_button(hass, entry, "mark"))
    state = hass.states.get(sensor)
    assert state.state == "complete"
    assert state.attributes["to_apply"] == {"open_time": 15.0, "close_time": 12.0}


async def test_calibration_buttons_exist_per_device_type(hass: HomeAssistant, hw) -> None:
    entry, _ = await make_gate(hass, hw, partial=True)
    for kind in ("start", "start_partial", "mark", "cancel", "apply"):
        cal_button(hass, entry, kind)
    entry2 = await make_valve(hass, hw, closed_sensor=True)
    reg = er.async_get(hass)
    kinds = {
        kind
        for kind in ("start", "start_partial", "mark", "cancel", "apply")
        if reg.async_get_entity_id("button", DOMAIN, f"{entry2.entry_id}_c1_cal_{kind}")
    }
    assert kinds == {"start", "cancel", "apply"}  # la valvola misura da sola: niente Segna


async def test_valve_calibration_measures_and_proposes_limits(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry = await make_valve(hass, hw, closed_sensor=True)
    valve, problem = valve_ids(hass, entry)
    sensor = cal_sensor(hass, entry)
    await set_binary(hass, hw["new"]["binary_sensor"], True)  # chiusa
    assert hass.states.get(valve).state == "closed"

    await press(hass, cal_button(hass, entry, "start"))
    assert hass.states.get(sensor).state == "measuring_open"
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    await wait_seconds(hass, freezer, 12)  # oltre il limite di 10 s: in calibrazione non scatta
    assert hass.states.get(problem).state == "off"
    await set_binary(hass, hw["old"]["binary_sensor"], True)
    assert hass.states.get(sensor).state == "measuring_close"  # secondo tratto, in automatico
    assert hass.states.get(phys(hw, "old", "switch")).state == "off"
    await wait_seconds(hass, freezer, 30)
    await set_binary(hass, hw["old"]["binary_sensor"], False)
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    state = hass.states.get(sensor)
    assert state.state == "complete"
    assert state.attributes["measured"] == {"open_time": 12.0, "close_time": 30.0}
    # Limiti di allarme: misura x 1,5, ma almeno 10 secondi in piu'.
    assert state.attributes["to_apply"] == {"open_time": 22.0, "close_time": 45.0}
    assert hass.states.get(valve).state == "closed"  # com'era all'inizio

    await press(hass, cal_button(hass, entry, "apply"))
    params = entry.data["recipes"][0]["params"]
    assert (params["open_time"], params["close_time"]) == (22.0, 45.0)


async def test_valve_calibration_starting_open_closes_first(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry = await make_valve(hass, hw, closed_sensor=True)
    valve, _ = valve_ids(hass, entry)
    await hass.services.async_call("valve", "open_valve", {"entity_id": valve}, blocking=True)
    await set_binary(hass, hw["new"]["binary_sensor"], False)
    await set_binary(hass, hw["old"]["binary_sensor"], True)
    assert hass.states.get(valve).state == "open"
    await press(hass, cal_button(hass, entry, "start"))
    assert hass.states.get(cal_sensor(hass, entry)).state == "measuring_close"


async def test_valve_calibration_needs_feedback(hass: HomeAssistant, hw) -> None:
    entry = await make_valve(hass, hw, open_sensor=False)
    with pytest.raises(HomeAssistantError):
        await press(hass, cal_button(hass, entry, "start"))
    assert hass.states.get(cal_sensor(hass, entry)).state == "idle"


async def test_valve_calibration_leg_timeout_leaves_an_error(
    hass: HomeAssistant, hw, freezer
) -> None:
    entry = await make_valve(hass, hw, closed_sensor=True)
    sensor = cal_sensor(hass, entry)
    await set_binary(hass, hw["new"]["binary_sensor"], True)
    await press(hass, cal_button(hass, entry, "start"))
    await wait_seconds(hass, freezer, 601)  # la valvola non risponde mai
    state = hass.states.get(sensor)
    assert state.state == "error" and state.attributes["error"] in ("leg_timeout", "timeout")


# ----------------------------------------------------------------------
# v0.4.0: luce composita
# ----------------------------------------------------------------------

import asyncio  # noqa: E402

from homeassistant.components.light import ColorMode, LightEntity  # noqa: E402

from custom_components.swapproof.composite_light import (  # noqa: E402
    cascade_levels,
    dim_percent,
    steps_on_count,
)


class FakeLight(LightEntity):
    """Lampada dimmerabile finta (come uno Shelly RGBW2 in bianco)."""

    _attr_should_poll = False
    _attr_has_entity_name = False
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_color_mode = ColorMode.BRIGHTNESS

    def __init__(self, uid: str, name: str) -> None:
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_is_on = False
        self._attr_brightness = None
        self._attr_available = True
        self.calls: list[tuple[str, Any]] = []
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", "lamps")})

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.calls.append(("on", kwargs.get("brightness")))
        self._attr_is_on = True
        self._attr_brightness = kwargs.get("brightness", self._attr_brightness or 255)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.calls.append(("off", None))
        self._attr_is_on = False
        self._attr_brightness = None
        self.async_write_ha_state()

    def set_available(self, value: bool) -> None:
        self._attr_available = value
        self.async_write_ha_state()


async def add_entities(hass: HomeAssistant, hw, domain: str, entities: list) -> None:
    platform = MockEntityPlatform(hass, domain=domain, platform_name="fakehw")
    platform.config_entry = hw["entry"]
    await platform.async_add_entities(entities)
    await hass.async_block_till_done()


async def make_lights(hass: HomeAssistant, hw, count: int) -> list[FakeLight]:
    assert await async_setup_component(hass, "light", {})
    lights = [FakeLight(f"lamp{i}", f"Lamp {i}") for i in range(1, count + 1)]
    await add_entities(hass, hw, "light", lights)
    return lights


async def make_switches(hass: HomeAssistant, hw, count: int) -> list[FakeSwitch]:
    switches = [FakeSwitch(f"lsw{i}", f"Lsw {i}", "lamps") for i in range(1, count + 1)]
    await add_entities(hass, hw, "switch", switches)
    return switches


async def make_light_entry(
    hass: HomeAssistant,
    lamps: list,
    *,
    mode: str,
    switch: str | None = None,
    weights: list[float] | None = None,
    power_timeout: float = 15,
) -> MockConfigEntry:
    params: dict[str, Any] = {
        "light_mode": mode,
        "lamps": [source_for(hass, lamp.entity_id) for lamp in lamps],
        "power_timeout": power_timeout,
    }
    if switch:
        params["power_switch"] = source_for(hass, switch)
    if weights:
        params["weights"] = weights
    recipe = {"key": "c1", "type": "light_composite", "name": "Salotto", "params": params}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Salotto", data={CONF_ROLES: [], "recipes": [recipe]}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def composite_id(hass: HomeAssistant, entry) -> str:
    eid = er.async_get(hass).async_get_entity_id("light", DOMAIN, f"{entry.entry_id}_c1")
    assert eid
    return eid


async def light_call(hass: HomeAssistant, service: str, eid: str, **data: Any) -> None:
    await hass.services.async_call(
        "light", service, {"entity_id": eid, **data}, blocking=True
    )
    await hass.async_block_till_done()


def lamp_pcts(lights: list) -> list[int]:
    """Percentuale di ogni lampada (0 = spenta), come la leggerebbe HA."""
    return [
        round(lamp._attr_brightness / 255 * 100) if lamp._attr_is_on else 0 for lamp in lights
    ]


def test_cascade_levels_with_equal_weights() -> None:
    four = [1.0] * 4
    assert cascade_levels(60, four) == [100, 100, pytest.approx(40), 0]
    assert cascade_levels(26, four) == [100, pytest.approx(4), 0, 0]
    assert cascade_levels(10, four) == [pytest.approx(40), 0, 0, 0]
    assert cascade_levels(100, four) == [100, 100, 100, 100]
    assert cascade_levels(0, four) == [0, 0, 0, 0]
    # La media delle lampade e' sempre il totale.
    for total in (1, 13, 37, 50, 88, 100):
        assert sum(cascade_levels(total, four)) / 4 == pytest.approx(total)


def test_cascade_levels_with_unequal_weights() -> None:
    weights = [1.0, 1.0, 2.0]  # tratti di 25, 25 e 50
    assert cascade_levels(50, weights) == [100, 100, 0]
    assert cascade_levels(75, weights) == [100, 100, pytest.approx(50)]
    for total in (5, 30, 62, 100):
        levels = cascade_levels(total, weights)
        assert sum(w * lvl for w, lvl in zip(weights, levels)) / 4 == pytest.approx(total)


def test_steps_on_count() -> None:
    four = [1.0] * 4
    assert steps_on_count(0, four) == 0
    assert steps_on_count(10, four) == 1  # sopra zero: almeno una lampada
    assert steps_on_count(30, four) == 1
    assert steps_on_count(40, four) == 2
    assert steps_on_count(37.5, four) == 2  # a meta' vince il gradino piu' alto
    assert steps_on_count(100, four) == 4
    two = [1.0, 1.0]
    assert steps_on_count(50, two) == 1
    assert steps_on_count(75, two) == 2
    assert steps_on_count(100, two) == 2
    assert steps_on_count(40, [1.0, 1.0, 2.0]) == 2  # gradini a 25, 50, 100


def test_dim_percent() -> None:
    assert dim_percent(0) == 0
    assert dim_percent(0.2) == 1  # mai sotto l'1% se la lampada deve restare accesa
    assert dim_percent(4.0) == 4
    assert dim_percent(40.2) == 40
    assert dim_percent(100.4) == 100


async def test_uniform_light_sets_every_lamp_and_restores_last(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 3)
    entry = await make_light_entry(hass, lights, mode="uniform")
    eid = composite_id(hass, entry)
    assert eid == "light.salotto"
    assert hass.states.get(eid).state == "off"

    await light_call(hass, "turn_on", eid, brightness_pct=40)
    assert lamp_pcts(lights) == [40, 40, 40]
    state = hass.states.get(eid)
    assert state.state == "on" and round(state.attributes["brightness"] / 255 * 100) == 40
    assert state.attributes["lamp_levels"] == [40, 40, 40]

    await light_call(hass, "turn_off", eid)
    assert lamp_pcts(lights) == [0, 0, 0] and hass.states.get(eid).state == "off"
    await light_call(hass, "turn_on", eid)  # senza valore: ricorda l'ultima luminosita'
    assert lamp_pcts(lights) == [40, 40, 40]


async def test_turn_on_when_already_on_sends_nothing(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_light_entry(hass, lights, mode="uniform")
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=70)
    before = [len(lamp.calls) for lamp in lights]
    await light_call(hass, "turn_on", eid)
    assert [len(lamp.calls) for lamp in lights] == before


async def test_cascade_light_turns_lamps_on_one_after_the_other(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 4)
    entry = await make_light_entry(hass, lights, mode="cascade")
    eid = composite_id(hass, entry)

    await light_call(hass, "turn_on", eid, brightness_pct=60)
    assert lamp_pcts(lights) == [100, 100, 40, 0]
    assert round(hass.states.get(eid).attributes["brightness"] / 255 * 100) == 60

    await light_call(hass, "turn_on", eid, brightness_pct=26)
    assert lamp_pcts(lights) == [100, 4, 0, 0]
    await light_call(hass, "turn_on", eid, brightness_pct=1)
    # HA converte l'1% in 3/255 (1,2%): con 4 lampade e' il 4,7% della prima
    assert lamp_pcts(lights) == [5, 0, 0, 0]
    await light_call(hass, "turn_on", eid, brightness_pct=100)
    assert lamp_pcts(lights) == [100, 100, 100, 100]


async def test_cascade_with_weights(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 3)
    entry = await make_light_entry(hass, lights, mode="cascade", weights=[1, 1, 2])
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=75)
    assert lamp_pcts(lights) == [100, 100, 50]
    assert round(hass.states.get(eid).attributes["brightness"] / 255 * 100) == 75


async def test_state_follows_a_lamp_changed_by_hand(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 4)
    entry = await make_light_entry(hass, lights, mode="cascade")
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=50)
    await light_call(hass, "turn_off", lights[1].entity_id)  # una lampada spenta a mano
    state = hass.states.get(eid)
    assert state.state == "on"
    assert round(state.attributes["brightness"] / 255 * 100) == 25  # la media segue le lampade


async def test_steps_light_with_four_on_off_lamps(hass: HomeAssistant, hw) -> None:
    switches = await make_switches(hass, hw, 4)
    entry = await make_light_entry(hass, switches, mode="steps")
    eid = composite_id(hass, entry)

    def on_count() -> int:
        return sum(1 for s in switches if hass.states.get(s.entity_id).state == "on")

    await light_call(hass, "turn_on", eid, brightness_pct=50)
    assert on_count() == 2
    assert round(hass.states.get(eid).attributes["brightness"] / 255 * 100) == 50
    await light_call(hass, "turn_on", eid, brightness_pct=10)  # sopra zero: almeno una
    assert on_count() == 1
    assert round(hass.states.get(eid).attributes["brightness"] / 255 * 100) == 25
    await light_call(hass, "turn_on", eid, brightness_pct=100)
    assert on_count() == 4
    await light_call(hass, "turn_off", eid)
    assert on_count() == 0 and hass.states.get(eid).state == "off"


async def test_power_switch_waits_for_lamps_then_applies(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    for lamp in lights:  # senza corrente le lampade smart sono irraggiungibili
        lamp.set_available(False)
    power = hw["old"]["switch"]
    entry = await make_light_entry(
        hass, lights, mode="uniform", switch=phys(hw, "old", "switch")
    )
    eid = composite_id(hass, entry)
    assert hass.states.get(eid).state == "off"  # switch spento: la composita e' spenta

    task = hass.async_create_task(
        hass.services.async_call(
            "light", "turn_on", {"entity_id": eid, "brightness_pct": 30}, blocking=True
        )
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert hass.states.get(power.entity_id).state == "on"  # prima corrente...
    assert hass.states.get(eid).state == "on"  # ...e la luce risulta gia' accesa
    assert all(lamp.calls == [] for lamp in lights)  # ...ma nessun comando alle lampade
    for lamp in lights:
        lamp.set_available(True)
    await task
    await hass.async_block_till_done()
    assert lamp_pcts(lights) == [30, 30]

    await light_call(hass, "turn_off", eid)  # spegne togliendo corrente
    assert hass.states.get(power.entity_id).state == "off"
    assert lamp_pcts(lights) == [30, 30]  # le lampade non sono state toccate
    for lamp in lights:
        lamp.set_available(False)
    assert hass.states.get(eid).state == "off"


async def test_power_switch_timeout_still_applies(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 1)
    lights[0].set_available(False)
    entry = await make_light_entry(
        hass, lights, mode="uniform", switch=phys(hw, "old", "switch"), power_timeout=15
    )
    eid = composite_id(hass, entry)
    task = hass.async_create_task(
        hass.services.async_call(
            "light", "turn_on", {"entity_id": eid, "brightness_pct": 50}, blocking=True
        )
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    freezer.tick(timedelta(seconds=16))
    async_fire_time_changed(hass)
    await task
    await hass.async_block_till_done()
    assert hass.states.get(phys(hw, "old", "switch")).state == "on"


async def test_light_flow_create_settings_and_hide(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 3)
    ids = [lamp.entity_id for lamp in lights]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Salotto", "recipe": "light_composite"}
    )
    assert result["step_id"] == "light"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"light_mode": "cascade", "lamps": ids, "power_timeout": 10, "hide": True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    recipe = entry.data["recipes"][0]
    assert recipe["type"] == "light_composite"
    assert recipe["params"]["light_mode"] == "cascade"
    assert recipe["params"]["lamps"] == [source_for(hass, i) for i in ids]
    assert "weights" not in recipe["params"] and "power_switch" not in recipe["params"]
    reg = er.async_get(hass)
    assert all(reg.async_get(i).hidden_by is not None for i in ids)  # lampade nascoste
    assert hass.states.get("light.salotto") is not None

    # Riconfigura: pesi diversi e modo uniforme
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "recipe_settings"}
    )
    assert flow["step_id"] == "recipe_settings"
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "light_mode": "uniform",
            "lamps": ids,
            "weights": "1 1 2",
            "power_timeout": 5,
        },
    )
    assert flow["type"] is FlowResultType.ABORT and flow["reason"] == "reconfigure_successful"
    params = entry.data["recipes"][0]["params"]
    assert params["light_mode"] == "uniform"
    assert params["weights"] == [1.0, 1.0, 2.0]
    assert params["power_timeout"] == 5.0


async def test_light_flow_validation(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    switches = await make_switches(hass, hw, 2)
    lids = [lamp.entity_id for lamp in lights]
    sids = [s.entity_id for s in switches]

    async def submit(data: dict[str, Any]) -> str | None:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"name": "X", "recipe": "light_composite"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"power_timeout": 15, "hide": False, **data}
        )
        if result["type"] is FlowResultType.CREATE_ENTRY:
            return None
        return result["errors"]["base"]

    assert await submit({"light_mode": "uniform", "lamps": []}) == "no_lamps"
    assert await submit({"light_mode": "uniform", "lamps": [lids[0], lids[0]]}) == "same_entity"
    assert await submit({"light_mode": "cascade", "lamps": sids}) == "lamps_need_lights"
    assert await submit({"light_mode": "steps", "lamps": sids[:1]}) == "steps_need_two"
    assert await submit({"light_mode": "uniform", "lamps": lids, "weights": "1 2 3"}) == "weights_mismatch"
    assert await submit({"light_mode": "uniform", "lamps": lids, "weights": "1 abc"}) == "weights_mismatch"
    assert await submit({"light_mode": "steps", "lamps": sids}) is None  # gradini con switch: ok


# ----------------------------------------------------------------------
# v0.5.0: eventi esposti
# ----------------------------------------------------------------------

from homeassistant.components.event import EventDeviceClass, EventEntity  # noqa: E402


class FakeEvent(EventEntity):
    """Pulsante finto (come l'ingresso di uno Shelly): tipi single e long."""

    _attr_should_poll = False
    _attr_has_entity_name = False
    _attr_event_types = ["single", "long"]
    _attr_device_class = EventDeviceClass.BUTTON

    def __init__(self, uid: str, name: str, device: str) -> None:
        self._attr_unique_id = uid
        self._attr_name = name
        self._attr_available = True
        self._attr_device_info = DeviceInfo(identifiers={("fakehw", device)})

    def press(self, kind: str) -> None:
        self._trigger_event(kind)
        self.async_write_ha_state()

    def set_available(self, value: bool) -> None:
        self._attr_available = value
        self.async_write_ha_state()


async def make_event(hass: HomeAssistant, hw, device: str = "old", name: str = "Inserisci ") -> FakeEvent:
    assert await async_setup_component(hass, "event", {})
    event = FakeEvent(f"{device}_ev", name, device)
    await add_entities(hass, hw, "event", [event])
    return event


def mirror_event_id(hass: HomeAssistant, entry, key: str = "r1") -> str:
    eid = er.async_get(hass).async_get_entity_id("event", DOMAIN, f"{entry.entry_id}_{key}")
    assert eid
    return eid


async def tick_events(hass: HomeAssistant, freezer) -> None:
    """Fa passare un attimo, cosi' due scatti hanno orari diversi."""
    freezer.tick(timedelta(seconds=1))
    await hass.async_block_till_done()


async def test_event_mirror_repeats_presses(hass: HomeAssistant, hw, freezer) -> None:
    source = await make_event(hass, hw)
    roles = build_roles(hass, [source.entity_id], adopt=False)
    assert roles[0]["name"] == "Pulsante" and roles[0]["main"] is False
    entry = MockConfigEntry(domain=DOMAIN, title="Lampadario", data={CONF_ROLES: roles})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    eid = mirror_event_id(hass, entry)
    assert eid == "event.lampadario_pulsante"
    state = hass.states.get(eid)
    assert state.attributes["event_types"] == ["single", "long"]
    assert state.attributes["device_class"] == "button"
    assert state.attributes["event_type"] is None  # nessuno scatto ancora

    source.press("long")
    await hass.async_block_till_done()
    first = hass.states.get(eid)
    assert first.attributes["event_type"] == "long"
    await tick_events(hass, freezer)
    source.press("single")
    await hass.async_block_till_done()
    second = hass.states.get(eid)
    assert second.attributes["event_type"] == "single" and second.state != first.state


async def test_event_mirror_ignores_the_old_press_that_comes_back(
    hass: HomeAssistant, hw, freezer
) -> None:
    source = await make_event(hass, hw)
    source.press("long")  # uno scatto vecchio, prima che SwapProof lo guardi
    await hass.async_block_till_done()
    roles = build_roles(hass, [source.entity_id], adopt=False)
    entry = MockConfigEntry(domain=DOMAIN, title="Lampadario", data={CONF_ROLES: roles})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    eid = mirror_event_id(hass, entry)
    assert hass.states.get(eid).attributes["event_type"] is None  # lo scatto vecchio non si ripete

    # Il Shelly si riavvia: non disponibile e poi di nuovo disponibile con lo stesso vecchio scatto.
    source.set_available(False)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "unavailable"
    source.set_available(True)
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] is None

    await tick_events(hass, freezer)
    source.press("single")  # uno scatto vero, invece, passa
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "single"


async def test_events_step_on_a_recipe_device_adds_and_removes(hass: HomeAssistant, hw) -> None:
    source = await make_event(hass, hw)
    lights = await make_lights(hass, hw, 2)
    # Lo switch di alimentazione sta sullo stesso dispositivo fisico del pulsante.
    entry = await make_light_entry(
        hass, lights, mode="uniform", switch=phys(hw, "old", "switch")
    )
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert flow["menu_options"] == ["recipe_settings", "edit_roles", "events", "remove"]
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "events"})
    assert flow["step_id"] == "events"
    keys = {str(k): k for k in flow["data_schema"].schema}
    assert "events" in keys and keys["events"].default() == []
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"events": [source.entity_id], "extra": []}
    )
    assert flow["type"] is FlowResultType.ABORT and flow["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    roles = entry.data[CONF_ROLES]
    assert len(roles) == 1 and roles[0]["domain"] == "event" and roles[0]["main"] is False
    eid = mirror_event_id(hass, entry)
    assert eid.startswith("event.salotto_")
    # La luce composita non perde il suo nome (l'evento non e' mai l'entita' principale).
    assert hass.states.get(composite_id(hass, entry)).attributes["friendly_name"] == "Salotto"

    # Riconfigura di nuovo: l'evento e' gia' spuntato; toglierlo lo elimina.
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "events"})
    keys = {str(k): k for k in flow["data_schema"].schema}
    assert keys["events"].default() == [source.entity_id]
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"events": [], "extra": []})
    await hass.async_block_till_done()
    assert entry.data[CONF_ROLES] == []
    assert er.async_get(hass).async_get(eid) is None


async def test_recipe_flow_offers_the_events_of_the_devices_used(hass: HomeAssistant, hw) -> None:
    source = await make_event(hass, hw)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Cancello", "recipe": "pulse_cover"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "pulse_time": 1,
            "open_time": 20,
            "auto_close": 30,
            "close_time": 20,
            "hide": False,
        },
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "new_events"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"events": [source.entity_id], "extra": []}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    await hass.async_block_till_done()
    assert [r["domain"] for r in entry.data[CONF_ROLES]] == ["event"]
    assert entry.data["recipes"][0]["type"] == "pulse_cover"
    assert hass.states.get("cover.cancello") is not None  # la cover resta l'entita' principale


async def test_recipe_flow_without_events_creates_straight_away(hass: HomeAssistant, hw) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Cancello", "recipe": "pulse_cover"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "command": phys(hw, "old", "switch"),
            "pulse_time": 1,
            "open_time": 20,
            "auto_close": 30,
            "close_time": 20,
            "hide": False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY  # nessun evento sul dispositivo


async def test_replace_event_source_keeps_the_entity(hass: HomeAssistant, hw, freezer) -> None:
    old = await make_event(hass, hw, "old")
    new = await make_event(hass, hw, "new")
    roles = build_roles(hass, [old.entity_id], adopt=False)
    entry = MockConfigEntry(domain=DOMAIN, title="Lampadario", data={CONF_ROLES: roles})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    eid = mirror_event_id(hass, entry)
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "change_sources"}
    )
    assert flow["step_id"] == "map"
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"Pulsante": new.entity_id})
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"hide": False})
    await hass.async_block_till_done()
    assert mirror_event_id(hass, entry) == eid  # stesso entity ID con il nuovo hardware
    await tick_events(hass, freezer)
    old.press("long")  # il vecchio non conta piu'
    new.press("single")
    await hass.async_block_till_done()
    assert hass.states.get(eid).attributes["event_type"] == "single"


# ----------------------------------------------------------------------
# v0.5.0: effetti della luce composita
# ----------------------------------------------------------------------


async def settle(hass: HomeAssistant, loops: int = 40) -> None:
    for _ in range(loops):
        await asyncio.sleep(0)


async def run_clock(hass: HomeAssistant, freezer, seconds: int) -> None:
    """Fa avanzare l'orologio un secondo alla volta, lasciando lavorare l'effetto."""
    for _ in range(seconds):
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        await settle(hass)


async def make_effect_entry(hass: HomeAssistant, lamps: list, **extra: Any) -> MockConfigEntry:
    params: dict[str, Any] = {
        "light_mode": extra.pop("mode", "uniform"),
        "lamps": [source_for(hass, lamp.entity_id) for lamp in lamps],
        "power_timeout": 15,
        **extra,
    }
    if "power_switch" in params:
        params["power_switch"] = source_for(hass, params["power_switch"])
    recipe = {"key": "c1", "type": "light_composite", "name": "Camera", "params": params}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Camera", data={CONF_ROLES: [], "recipes": [recipe]}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_light_offers_the_effects(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights)
    state = hass.states.get(composite_id(hass, entry))
    assert state.attributes["effect_list"] == ["Alba", "Tramonto", "Avviso"]
    assert state.attributes["supported_features"] & 4  # LightEntityFeature.EFFECT


async def test_sunrise_rises_slowly_to_the_final_level(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, sunrise_minutes=1, sunrise_level=80)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba")
    await settle(hass)
    assert hass.states.get(eid).attributes["effect"] == "Alba"
    assert lights[0].calls[0] == ("on", 3)  # parte dall'1% (HA lo converte in 3/255)
    assert 1 <= lamp_pcts(lights)[0] <= 5  # e subito dopo comincia a salire
    await run_clock(hass, freezer, 30)
    middle = lamp_pcts(lights)[0]
    assert 1 < middle < 80  # a meta' strada
    await run_clock(hass, freezer, 40)
    assert lamp_pcts(lights) == [80, 80]
    state = hass.states.get(eid)
    assert state.attributes["effect"] is None  # a fine alba l'effetto si chiude...
    assert state.state == "on"  # ...e la luce resta accesa al livello finale
    await light_call(hass, "turn_off", eid)
    await light_call(hass, "turn_on", eid)
    assert lamp_pcts(lights) == [80, 80]  # e quello e' il livello ricordato


async def test_sunrise_uses_the_brightness_of_the_call_as_final_level(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights = await make_lights(hass, hw, 1)
    entry = await make_effect_entry(hass, lights, sunrise_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba", brightness_pct=40)
    await run_clock(hass, freezer, 70)
    assert lamp_pcts(lights) == [40]


async def test_sunrise_with_cascade_turns_the_lamps_on_one_by_one(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights = await make_lights(hass, hw, 4)
    entry = await make_effect_entry(hass, lights, mode="cascade", sunrise_minutes=2)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba")
    await run_clock(hass, freezer, 20)
    levels = lamp_pcts(lights)
    assert levels[0] > 0 and levels[3] == 0  # prima si accende la prima lampada
    await run_clock(hass, freezer, 130)
    assert lamp_pcts(lights) == [100, 100, 100, 100]


async def test_manual_command_stops_the_sunrise(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, sunrise_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba")
    await run_clock(hass, freezer, 10)
    await light_call(hass, "turn_on", eid, brightness_pct=50)
    assert hass.states.get(eid).attributes["effect"] is None
    assert lamp_pcts(lights) == [50, 50]
    await run_clock(hass, freezer, 70)
    assert lamp_pcts(lights) == [50, 50]  # l'alba non e' ripartita da sola


async def test_turn_off_stops_the_sunrise(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, sunrise_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba")
    await run_clock(hass, freezer, 10)
    await light_call(hass, "turn_off", eid)
    await run_clock(hass, freezer, 70)
    assert lamp_pcts(lights) == [0, 0]
    assert hass.states.get(eid).state == "off"


async def test_plain_turn_on_does_not_stop_the_effect(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 1)
    entry = await make_effect_entry(hass, lights, sunrise_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Alba")
    await run_clock(hass, freezer, 5)
    await light_call(hass, "turn_on", eid)  # luce gia' accesa: non fa nulla
    assert hass.states.get(eid).attributes["effect"] == "Alba"


async def test_sunset_dims_and_turns_off_then_remembers_the_old_level(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, sunset_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=60)
    await light_call(hass, "turn_on", eid, effect="Tramonto")
    await settle(hass)
    assert hass.states.get(eid).attributes["effect"] == "Tramonto"
    await run_clock(hass, freezer, 30)
    middle = lamp_pcts(lights)[0]
    assert 1 <= middle < 60  # sta scendendo
    await run_clock(hass, freezer, 40)
    state = hass.states.get(eid)
    assert state.state == "off" and state.attributes["effect"] is None
    assert lamp_pcts(lights) == [0, 0]
    await light_call(hass, "turn_on", eid)
    assert lamp_pcts(lights) == [60, 60]  # non e' rimasta all'1% del tramonto


async def test_sunset_on_a_light_that_is_off_does_nothing(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 1)
    entry = await make_effect_entry(hass, lights, sunset_minutes=1)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Tramonto")
    await settle(hass)
    assert hass.states.get(eid).state == "off" and lights[0].calls == []
    assert hass.states.get(eid).attributes["effect"] is None


async def test_alert_flashes_and_goes_back_off(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, alert_flashes=2)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, effect="Avviso")
    await run_clock(hass, freezer, 5)
    assert [kind for kind, _ in lights[0].calls] == ["on", "off", "on", "off"]
    assert hass.states.get(eid).state == "off"
    assert hass.states.get(eid).attributes["effect"] is None
    await light_call(hass, "turn_on", eid)
    assert lamp_pcts(lights) == [100, 100]  # l'avviso non ha cambiato l'ultima luminosita'


async def test_alert_restores_the_previous_level(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(hass, lights, alert_flashes=3)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=40)
    await light_call(hass, "turn_on", eid, effect="Avviso")
    await run_clock(hass, freezer, 10)
    assert lamp_pcts(lights) == [40, 40]
    assert hass.states.get(eid).state == "on" and hass.states.get(eid).attributes["effect"] is None
    await light_call(hass, "turn_off", eid)
    await light_call(hass, "turn_on", eid)
    assert lamp_pcts(lights) == [40, 40]


async def test_alert_with_power_switch_powers_up_and_cuts_power_again(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights = await make_lights(hass, hw, 1)
    lights[0].set_available(False)
    entry = await make_effect_entry(
        hass, lights, alert_flashes=1, power_switch=phys(hw, "old", "switch")
    )
    eid = composite_id(hass, entry)
    power = phys(hw, "old", "switch")
    await light_call(hass, "turn_on", eid, effect="Avviso")
    await settle(hass)
    assert hass.states.get(power).state == "on"  # prima corrente
    assert lights[0].calls == []  # le lampade non rispondono ancora
    lights[0].set_available(True)
    await settle(hass)
    await run_clock(hass, freezer, 3)
    assert [kind for kind, _ in lights[0].calls] == ["on", "off"]  # un lampeggio
    assert hass.states.get(power).state == "off"  # e di nuovo senza corrente
    assert hass.states.get(eid).attributes["effect"] is None


async def test_losing_power_stops_the_sunrise(hass: HomeAssistant, hw, freezer) -> None:
    lights = await make_lights(hass, hw, 2)
    entry = await make_effect_entry(
        hass, lights, sunrise_minutes=1, power_switch=phys(hw, "old", "switch")
    )
    eid = composite_id(hass, entry)
    power = phys(hw, "old", "switch")
    await light_call(hass, "turn_on", eid, effect="Alba")
    await settle(hass)
    await run_clock(hass, freezer, 5)
    assert hass.states.get(eid).attributes["effect"] == "Alba"
    # Il pulsante del Shelly toglie corrente.
    await hass.services.async_call("switch", "turn_off", {"entity_id": power}, blocking=True)
    await settle(hass)
    assert hass.states.get(eid).attributes["effect"] is None
    before = [len(lamp.calls) for lamp in lights]
    await run_clock(hass, freezer, 30)
    assert [len(lamp.calls) for lamp in lights] == before  # nessun altro comando alle lampade


async def test_effect_off_is_a_normal_turn_on(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 1)
    entry = await make_effect_entry(hass, lights)
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=30, effect="off")
    assert lamp_pcts(lights) == [30]


async def test_light_flow_has_the_effect_settings(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    ids = [lamp.entity_id for lamp in lights]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Camera", "recipe": "light_composite"}
    )
    keys = {str(k): k for k in result["data_schema"].schema}
    for name in ("sunrise_minutes", "sunrise_level", "sunset_minutes", "alert_flashes"):
        assert name in keys
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "light_mode": "uniform",
            "lamps": ids,
            "power_timeout": 10,
            "sunrise_minutes": 30,
            "sunrise_level": 70,
            "sunset_minutes": 20,
            "alert_flashes": 5,
            "hide": False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    params = result["result"].data["recipes"][0]["params"]
    assert params["sunrise_minutes"] == 30.0 and params["sunrise_level"] == 70.0
    assert params["sunset_minutes"] == 20.0 and params["alert_flashes"] == 5


# ----------------------------------------------------------------------
# v0.6.0: temperatura e colore nella luce composita
# ----------------------------------------------------------------------

from homeassistant.core import State  # noqa: E402
from pytest_homeassistant_custom_component.common import mock_restore_cache  # noqa: E402


class FakeColorLight(FakeLight):
    """Lampada con temperatura (2700-6500 K) e/o colore, come uno Shelly Duo o RGBW."""

    def __init__(
        self,
        uid: str,
        name: str,
        *,
        ct: bool = True,
        color: bool = False,
        min_k: int = 2700,
        max_k: int = 6500,
    ) -> None:
        super().__init__(uid, name)
        modes = set()
        if ct:
            modes.add(ColorMode.COLOR_TEMP)
        if color:
            modes.add(ColorMode.HS)
        self._attr_supported_color_modes = modes or {ColorMode.BRIGHTNESS}
        self._attr_min_color_temp_kelvin = min_k
        self._attr_max_color_temp_kelvin = max_k
        self._attr_color_mode = ColorMode.COLOR_TEMP if ct else ColorMode.HS
        self._attr_color_temp_kelvin = min_k if ct else None
        self._attr_hs_color = None if ct else (0.0, 0.0)
        self.params: list[dict[str, Any]] = []

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.params.append(dict(kwargs))
        if "color_temp_kelvin" in kwargs:
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_color_temp_kelvin = kwargs["color_temp_kelvin"]
            self._attr_hs_color = None
        if "hs_color" in kwargs:
            self._attr_color_mode = ColorMode.HS
            self._attr_hs_color = tuple(kwargs["hs_color"])
            self._attr_color_temp_kelvin = None
        await super().async_turn_on(**kwargs)


async def make_color_lights(hass: HomeAssistant, hw, specs: list[dict[str, Any]]) -> list[FakeColorLight]:
    assert await async_setup_component(hass, "light", {})
    lights = [FakeColorLight(f"clamp{i}", f"Clamp {i}", **spec) for i, spec in enumerate(specs, 1)]
    await add_entities(hass, hw, "light", lights)
    return lights


def attrs(hass: HomeAssistant, eid: str) -> dict[str, Any]:
    return dict(hass.states.get(eid).attributes)


async def test_composite_offers_temperature_when_every_lamp_has_it(hass: HomeAssistant, hw) -> None:
    lights = await make_color_lights(hass, hw, [{"min_k": 2700, "max_k": 6500}, {"min_k": 2200, "max_k": 6000}])
    entry = await make_light_entry(hass, lights, mode="uniform")
    eid = composite_id(hass, entry)
    state = attrs(hass, eid)
    assert state["supported_color_modes"] == ["color_temp"]
    # Il campo e' quello che tutte le lampade hanno in comune.
    assert state["min_color_temp_kelvin"] == 2700 and state["max_color_temp_kelvin"] == 6000

    await light_call(hass, "turn_on", eid, color_temp_kelvin=4000, brightness_pct=50)
    for lamp in lights:
        assert lamp.params[-1]["color_temp_kelvin"] == 4000
    state = attrs(hass, eid)
    assert state["color_mode"] == "color_temp" and state["color_temp_kelvin"] == 4000
    assert round(state["brightness"] / 255 * 100) == 50

    # Solo la temperatura: la luminosita' resta.
    await light_call(hass, "turn_on", eid, color_temp_kelvin=3000)
    assert attrs(hass, eid)["color_temp_kelvin"] == 3000
    assert round(attrs(hass, eid)["brightness"] / 255 * 100) == 50


async def test_composite_is_brightness_only_when_a_lamp_has_no_temperature(
    hass: HomeAssistant, hw
) -> None:
    plain = await make_lights(hass, hw, 1)
    colored = await make_color_lights(hass, hw, [{}])
    entry = await make_light_entry(hass, [*plain, *colored], mode="uniform")
    assert attrs(hass, composite_id(hass, entry))["supported_color_modes"] == ["brightness"]


async def test_composite_with_color_lamps(hass: HomeAssistant, hw) -> None:
    lights = await make_color_lights(hass, hw, [{"ct": False, "color": True}] * 2)
    entry = await make_light_entry(hass, lights, mode="uniform")
    eid = composite_id(hass, entry)
    assert attrs(hass, eid)["supported_color_modes"] == ["hs"]
    await light_call(hass, "turn_on", eid, hs_color=[30, 80], brightness_pct=60)
    for lamp in lights:
        assert lamp.params[-1]["hs_color"] == (30.0, 80.0) or lamp.params[-1]["hs_color"] == [30.0, 80.0]
    state = attrs(hass, eid)
    assert state["color_mode"] == "hs" and tuple(state["hs_color"]) == (30.0, 80.0)


async def test_composite_with_lamps_that_do_both(hass: HomeAssistant, hw) -> None:
    lights = await make_color_lights(hass, hw, [{"ct": True, "color": True}] * 2)
    entry = await make_light_entry(hass, lights, mode="uniform")
    eid = composite_id(hass, entry)
    assert sorted(attrs(hass, eid)["supported_color_modes"]) == ["color_temp", "hs"]
    await light_call(hass, "turn_on", eid, color_temp_kelvin=5000)
    assert attrs(hass, eid)["color_mode"] == "color_temp"
    await light_call(hass, "turn_on", eid, hs_color=[200, 50])
    assert attrs(hass, eid)["color_mode"] == "hs"


async def test_cascade_gives_every_lamp_that_turns_on_the_same_temperature(
    hass: HomeAssistant, hw
) -> None:
    lights = await make_color_lights(hass, hw, [{}] * 4)
    entry = await make_light_entry(hass, lights, mode="cascade")
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=30, color_temp_kelvin=3500)
    assert lamp_pcts(lights)[2:] == [0, 0]  # ne sono accese solo due
    await light_call(hass, "turn_on", eid, brightness_pct=80)  # ora se ne accendono altre
    for lamp in lights:
        assert lamp._attr_color_temp_kelvin == 3500  # tutte con la stessa temperatura


async def test_composite_remembers_the_temperature_across_power_cuts(hass: HomeAssistant, hw) -> None:
    lights = await make_color_lights(hass, hw, [{}])
    entry = await make_light_entry(
        hass, lights, mode="uniform", switch=phys(hw, "old", "switch")
    )
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=70, color_temp_kelvin=4200)
    await light_call(hass, "turn_off", eid)  # toglie corrente
    lights[0].set_available(False)
    lights[0]._attr_color_temp_kelvin = 2700  # alla riaccensione la lampada riparte dal suo default
    task = hass.async_create_task(
        hass.services.async_call("light", "turn_on", {"entity_id": eid}, blocking=True)
    )
    for _ in range(5):
        await asyncio.sleep(0)
    lights[0].set_available(True)
    await task
    await hass.async_block_till_done()
    assert lights[0].params[-1]["color_temp_kelvin"] == 4200  # e SwapProof gli rida' l'ultimo
    assert lamp_pcts(lights) == [70]


async def test_capabilities_survive_a_restart_with_the_lamps_without_power(
    hass: HomeAssistant, hw
) -> None:
    lights = await make_color_lights(hass, hw, [{"min_k": 2700, "max_k": 6500}])
    lights[0].set_available(False)  # lo switch di alimentazione e' spento: nessuna risposta
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Studio",
        data={
            CONF_ROLES: [],
            "recipes": [
                {
                    "key": "c1",
                    "type": "light_composite",
                    "name": "Studio",
                    "params": {
                        "light_mode": "uniform",
                        "lamps": [source_for(hass, lights[0].entity_id)],
                        "power_switch": source_for(hass, phys(hw, "old", "switch")),
                        "power_timeout": 15,
                    },
                }
            ],
        },
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registered = registry.async_get_or_create(
        "light", DOMAIN, f"{entry.entry_id}_c1", config_entry=entry, suggested_object_id="studio"
    )
    # Lo stato dell'ultima esecuzione, come lo salva HA (per ID di registro).
    from homeassistant.helpers import restore_state as rs  # noqa: PLC0415

    rs.async_get(hass).last_states_by_entity_registry_id[registered.id] = rs.StoredState(
        State(
            "light.studio",
            "off",
            {
                "supported_color_modes": ["color_temp"],
                "min_color_temp_kelvin": 2700,
                "max_color_temp_kelvin": 6500,
            },
        ),
        None,
        dt_util.utcnow(),
        registered.id,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = attrs(hass, "light.studio")
    assert state["supported_color_modes"] == ["color_temp"]
    assert state["min_color_temp_kelvin"] == 2700 and state["max_color_temp_kelvin"] == 6500


async def test_steps_mode_with_switches_has_no_color(hass: HomeAssistant, hw) -> None:
    switches = await make_switches(hass, hw, 2)
    entry = await make_light_entry(hass, switches, mode="steps")
    assert attrs(hass, composite_id(hass, entry))["supported_color_modes"] == ["brightness"]


async def test_color_only_when_already_on_keeps_the_lamps_off_in_cascade(
    hass: HomeAssistant, hw
) -> None:
    lights = await make_color_lights(hass, hw, [{}] * 4)
    entry = await make_light_entry(hass, lights, mode="cascade")
    eid = composite_id(hass, entry)
    await light_call(hass, "turn_on", eid, brightness_pct=20)
    before = lamp_pcts(lights)
    assert before[2:] == [0, 0]
    await light_call(hass, "turn_on", eid, color_temp_kelvin=5000)
    assert lamp_pcts(lights) == before  # il cambio di temperatura non cambia le lampade accese
    assert lights[0]._attr_color_temp_kelvin == 5000
    assert lights[3]._attr_color_temp_kelvin != 5000  # e non tocca le lampade spente


# ----------------------------------------------------------------------
# v0.7.0: una sola ricetta "cover a impulso" (cancello e portone migrati)
# ----------------------------------------------------------------------

from custom_components.swapproof.migrate import migrate_recipe  # noqa: E402


def _old_gate(command: str) -> dict[str, Any]:
    return {
        "key": "c1",
        "type": "gate_timed",
        "name": "Cancello",
        "params": {
            "command": command,
            "pulse_time": 1.0,
            "open_time": 20.8,
            "pause_time": 28.5,
            "close_time": 20.9,
            "partial_open_time": 16.2,
            "partial_close_time": 16.9,
        },
    }


def _old_door(command: str) -> dict[str, Any]:
    return {
        "key": "c1",
        "type": "door_timed",
        "name": "Portone",
        "params": {"command": command, "pulse_time": 1.0, "open_time": 10, "close_time": 25},
    }


def test_migrate_recipe_maps_gate_door_and_leaves_the_rest() -> None:
    gate = migrate_recipe(_old_gate("x"))
    assert gate["type"] == "pulse_cover" and gate["key"] == "c1"
    assert gate["params"]["auto_close"] == 28.5 and gate["params"]["cover_class"] == "gate"
    assert "pause_time" not in gate["params"] and gate["params"]["open_time"] == 20.8
    door = migrate_recipe(_old_door("x"))
    assert door["type"] == "pulse_cover"
    assert door["params"]["auto_close"] == 0 and door["params"]["cover_class"] == "garage"
    other = {"key": "c1", "type": "valve_feedback", "name": "V", "params": {"command": "x"}}
    assert migrate_recipe(other) is other
    old = _old_gate("x")
    migrate_recipe(old)
    assert old["type"] == "gate_timed" and "pause_time" in old["params"]  # l'originale non cambia


async def test_stored_entries_are_migrated_and_keep_their_entities(hass: HomeAssistant, hw) -> None:
    gate_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Cancello",
        data={CONF_ROLES: [], "recipes": [_old_gate(source_for(hass, phys(hw, "old", "switch")))]},
    )
    door_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Portone",
        data={CONF_ROLES: [], "recipes": [_old_door(source_for(hass, phys(hw, "new", "switch")))]},
    )
    assert gate_entry.version == 1
    for entry in (gate_entry, door_entry):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert gate_entry.version == 2 and door_entry.version == 2
    gate = gate_entry.data["recipes"][0]
    assert gate["type"] == "pulse_cover" and gate["params"]["auto_close"] == 28.5
    assert door_entry.data["recipes"][0]["params"]["auto_close"] == 0
    # Stessi entity ID e stessa classe di prima.
    assert hass.states.get("cover.cancello").attributes["device_class"] == "gate"
    assert hass.states.get("cover.portone").attributes["device_class"] == "garage"
    # E lo stesso comportamento: il cancello ha la pausa, il portone no.
    await cover_call(hass, "open_cover", "cover.portone")
    assert phase(hass, "cover.portone") == "opening"
    await cover_call(hass, "open_cover", "cover.cancello")
    assert phase(hass, "cover.cancello") == "opening"
    assert hass.config_entries.async_get_entry(gate_entry.entry_id).state is ConfigEntryState.LOADED


async def test_migrated_gate_waits_then_closes_and_door_stays_open(
    hass: HomeAssistant, hw, freezer
) -> None:
    gate_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Cancello",
        data={CONF_ROLES: [], "recipes": [_old_gate(source_for(hass, phys(hw, "old", "switch")))]},
    )
    door_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Portone",
        data={CONF_ROLES: [], "recipes": [_old_door(source_for(hass, phys(hw, "new", "switch")))]},
    )
    for entry in (gate_entry, door_entry):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await cover_call(hass, "open_cover", "cover.cancello")
    await cover_call(hass, "open_cover", "cover.portone")
    await wait_seconds(hass, freezer, 21)
    assert phase(hass, "cover.cancello") == "pause" and phase(hass, "cover.portone") == "open"
    await wait_seconds(hass, freezer, 29)
    assert phase(hass, "cover.cancello") == "closing"  # la chiusura automatica
    assert phase(hass, "cover.portone") == "open"  # il portone resta aperto
    await wait_seconds(hass, freezer, 25)
    assert phase(hass, "cover.cancello") == "closed" and phase(hass, "cover.portone") == "open"


async def test_pulse_cover_class_and_auto_close_are_independent(
    hass: HomeAssistant, hw, freezer
) -> None:
    """Un portone puo' richiudersi da solo e un cancello restare aperto: lo decidono le impostazioni."""
    recipe = {
        "key": "c1",
        "type": "pulse_cover",
        "name": "Garage",
        "params": {
            "command": source_for(hass, phys(hw, "old", "switch")),
            "pulse_time": 0.1,
            "open_time": 10,
            "auto_close": 15,
            "close_time": 10,
            "cover_class": "garage",
        },
    }
    entry = MockConfigEntry(
        domain=DOMAIN, title="Garage", data={CONF_ROLES: [], "recipes": [recipe]}, version=2
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").attributes["device_class"] == "garage"
    await cover_call(hass, "open_cover", "cover.garage")
    await wait_seconds(hass, freezer, 11)
    assert phase(hass, "cover.garage") == "pause"  # un garage con chiusura automatica
    await wait_seconds(hass, freezer, 16)
    assert phase(hass, "cover.garage") == "closing"


async def test_unknown_cover_class_falls_back_to_gate(hass: HomeAssistant, hw) -> None:
    recipe = {
        "key": "c1",
        "type": "pulse_cover",
        "name": "Strano",
        "params": {
            "command": source_for(hass, phys(hw, "old", "switch")),
            "pulse_time": 0.1,
            "open_time": 10,
            "auto_close": 0,
            "close_time": 10,
            "cover_class": "spaceship",
        },
    }
    entry = MockConfigEntry(
        domain=DOMAIN, title="Strano", data={CONF_ROLES: [], "recipes": [recipe]}, version=2
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("cover.strano").attributes["device_class"] == "gate"


async def test_entry_from_a_newer_version_is_not_touched(hass: HomeAssistant, hw) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Futuro", data={CONF_ROLES: []}, version=3)
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert entry.version == 3 and entry.data == {CONF_ROLES: []}  # nessuna modifica ai dati
    await hass.config_entries.async_remove(entry.entry_id)  # (la prova di scarico non la gestisce)


async def set_available(hass: HomeAssistant, entity, available: bool) -> None:
    entity._attr_available = available
    entity.async_write_ha_state()
    await hass.async_block_till_done()


@pytest.mark.parametrize("recipe", ["gate", "valve"])
async def test_recipe_buttons_follow_command_that_arrives_late(
    hass: HomeAssistant, hw, recipe
) -> None:
    """All'avvio il rele' di comando arriva dopo: i pulsanti non devono restare grigi."""
    if recipe == "gate":
        entry, _ = await make_gate(hass, hw, partial=True)
    else:
        entry = await make_valve(hass, hw)
    command = hw["old"]["switch"]
    buttons = [
        e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "button"
    ]
    assert buttons

    await set_available(hass, command, False)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert {hass.states.get(b).state for b in buttons} == {"unavailable"}

    await set_available(hass, command, True)
    assert "unavailable" not in {hass.states.get(b).state for b in buttons}

    await set_available(hass, command, False)
    assert {hass.states.get(b).state for b in buttons} == {"unavailable"}

async def jump(hass: HomeAssistant, freezer, seconds: float) -> None:
    """Salta avanti nel tempo (anche di minuti) e lascia lavorare HA."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await settle(hass)
    await hass.async_block_till_done()


async def make_delayed_light(hass: HomeAssistant, hw, **extra: Any):
    lights = await make_lights(hass, hw, 2)
    power = phys(hw, "old", "switch")
    entry = await make_effect_entry(hass, lights, power_switch=power, **extra)
    return lights, power, entry, composite_id(hass, entry)


async def test_power_off_delay_keeps_power_then_cuts(hass: HomeAssistant, hw, freezer) -> None:
    lights, power, _, eid = await make_delayed_light(hass, hw, power_off_delay=5)
    await light_call(hass, "turn_on", eid, brightness_pct=40)
    assert hass.states.get(power).state == "on" and lamp_pcts(lights) == [40, 40]

    await light_call(hass, "turn_off", eid)
    await settle(hass)
    assert hass.states.get(eid).state == "off"  # per chi guarda e' spenta subito
    assert lamp_pcts(lights) == [0, 0]
    assert hass.states.get(power).state == "on"  # ma la corrente c'e' ancora
    assert "power_off_at" in hass.states.get(eid).attributes

    await jump(hass, freezer, 240)
    assert hass.states.get(power).state == "on"
    await jump(hass, freezer, 61)
    assert hass.states.get(power).state == "off"
    assert "power_off_at" not in hass.states.get(eid).attributes


async def test_turning_on_during_the_delay_keeps_power_and_restarts_the_count(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights, power, _, eid = await make_delayed_light(hass, hw, power_off_delay=5)
    await light_call(hass, "turn_on", eid, brightness_pct=40)
    await light_call(hass, "turn_off", eid)
    await jump(hass, freezer, 120)
    changed = hass.states.get(power).last_changed

    await light_call(hass, "turn_on", eid)  # prima che scada: le lampade rispondono subito
    assert lamp_pcts(lights) == [40, 40]
    assert hass.states.get(power).last_changed == changed  # il rele' non e' stato toccato
    assert "power_off_at" not in hass.states.get(eid).attributes
    await jump(hass, freezer, 600)
    assert hass.states.get(power).state == "on" and lamp_pcts(lights) == [40, 40]

    await light_call(hass, "turn_off", eid)  # un nuovo spegnimento riparte dal ritardo intero
    await jump(hass, freezer, 240)
    assert hass.states.get(power).state == "on"
    await jump(hass, freezer, 61)
    assert hass.states.get(power).state == "off"


async def test_lamp_lit_by_hand_during_the_delay_is_not_cut(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights, power, _, eid = await make_delayed_light(hass, hw, power_off_delay=5)
    await light_call(hass, "turn_on", eid, brightness_pct=40)
    await light_call(hass, "turn_off", eid)
    await jump(hass, freezer, 120)

    await lights[0].async_turn_on(brightness=128)  # accesa dalla sua entita', non dalla composita
    await settle(hass)
    await jump(hass, freezer, 400)
    assert hass.states.get(power).state == "on"  # non si taglia la corrente a una lampada accesa

    await lights[0].async_turn_off()
    await settle(hass)
    await jump(hass, freezer, 240)
    assert hass.states.get(power).state == "on"
    await jump(hass, freezer, 61)
    assert hass.states.get(power).state == "off"


async def test_power_cut_time_survives_a_restart(hass: HomeAssistant, hw, freezer) -> None:
    _, power, entry, eid = await make_delayed_light(hass, hw, power_off_delay=500)
    await light_call(hass, "turn_on", eid, brightness_pct=40)
    await light_call(hass, "turn_off", eid)
    await settle(hass)
    controller = hass.data[DOMAIN][entry.entry_id]["c1"]
    assert hass.states.get(power).state == "on" and controller.power_off_at is not None
    deadline = hass.states.get(eid).attributes["power_off_at"]
    assert dt_util.parse_datetime(deadline) > dt_util.utcnow() + timedelta(minutes=499)

    # Riavvio: il timer si perde, l'orario salvato dice che era gia' scaduto.
    controller._cancel_power_cut()
    controller.restore_power_cut((dt_util.utcnow() - timedelta(minutes=1)).isoformat())
    await jump(hass, freezer, 1)
    assert hass.states.get(power).state == "off"


async def test_alert_with_delay_leaves_power_on_until_the_delay_ends(
    hass: HomeAssistant, hw, freezer
) -> None:
    lights, power, _, eid = await make_delayed_light(hass, hw, power_off_delay=2, alert_flashes=1)
    await light_call(hass, "turn_on", eid, effect="Avviso")
    await settle(hass)
    await run_clock(hass, freezer, 3)
    assert [kind for kind, _ in lights[0].calls] == ["on", "off"]
    assert hass.states.get(power).state == "on"  # niente taglio subito
    await jump(hass, freezer, 125)
    assert hass.states.get(power).state == "off"


async def test_light_flow_accepts_power_off_delay_in_minutes(hass: HomeAssistant, hw) -> None:
    lights = await make_lights(hass, hw, 2)
    ids = [lamp.entity_id for lamp in lights]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Salotto", "recipe": "light_composite"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "light_mode": "uniform",
            "lamps": ids,
            "power_switch": phys(hw, "old", "switch"),
            "power_off_delay": 500,
            "hide": False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].data["recipes"][0]["params"]["power_off_delay"] == 500.0
