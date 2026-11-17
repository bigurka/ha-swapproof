"""Test del dispositivo CarRemote (ID dei webhook catturati dall'app Android)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.swapproof.carremote import parse_payload
from custom_components.swapproof.const import (
    CARREMOTE_KEEP_SECONDS,
    CARREMOTE_WAIT_SECONDS,
    CONF_ROLES,
    DOMAIN,
)

SYNC_ID = "s" * 48
PAYLOAD = {
    "app": "carremote",
    "version": "0.5.0",
    "buttons": [
        {"name": "Cancello casa", "id": "id-cancello-AAAA", "icon": "gate"},
        {"name": "Luce giardino", "id": "id-luce-BBBB", "icon": "lightbulb"},
    ],
}


def make_entry(hass: HomeAssistant, sync_id: str = SYNC_ID) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CarRemote",
        version=2,
        data={
            CONF_ROLES: [],
            "recipes": [
                {
                    "key": "c1",
                    "type": "carremote",
                    "name": "CarRemote",
                    "params": {"sync_id": sync_id},
                    "adopted": None,
                }
            ],
        },
    )
    entry.add_to_hass(hass)
    return entry


def entity_id(hass: HomeAssistant, entry: MockConfigEntry, domain: str, suffix: str) -> str:
    found = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_c1_{suffix}")
    assert found is not None, f"manca {domain} {suffix}"
    return found


async def setup(hass: HomeAssistant, sync_id: str = SYNC_ID) -> MockConfigEntry:
    entry = make_entry(hass, sync_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def press_sync(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id(hass, entry, "button", "sync")}, blocking=True
    )
    await hass.async_block_till_done()


def id_sensors(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Sensori degli ID: {nome: stato}."""
    registry = er.async_get(hass)
    result = {}
    for e in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (e.unique_id or "").startswith(f"{entry.entry_id}_c1_btn_"):
            state = hass.states.get(e.entity_id)
            assert state is not None
            result[state.attributes["friendly_name"]] = state
    return result


def tick(hass: HomeAssistant, freezer, seconds: int) -> Any:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    return hass.async_block_till_done()


# ----------------------------------------------------------------------
# Lettura del JSON dell'app
# ----------------------------------------------------------------------


def test_parse_payload_reads_names_ids_and_icons() -> None:
    buttons = parse_payload(PAYLOAD)
    assert [(b.name, b.webhook_id, b.icon) for b in buttons] == [
        ("Cancello casa", "id-cancello-AAAA", "mdi:gate"),
        ("Luce giardino", "id-luce-BBBB", "mdi:lightbulb"),
    ]
    assert buttons[0].path == "/api/webhook/id-cancello-AAAA"


def test_parse_payload_full_urls_stay_as_they_are() -> None:
    (button,) = parse_payload({"buttons": [{"name": "Altro", "id": "https://altro.example/api/webhook/x"}]})
    assert button.path == "https://altro.example/api/webhook/x"
    assert button.icon is None


def test_parse_payload_makes_names_unique_and_drops_bad_icons() -> None:
    buttons = parse_payload(
        {
            "buttons": [
                {"name": "Luce", "id": "a", "icon": "../etc"},
                {"name": " luce ", "id": "b"},
                {"name": "", "id": "c"},
            ]
        }
    )
    assert [b.name for b in buttons] == ["Luce", "luce 2", "Pulsante"]
    assert buttons[0].icon is None


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"buttons": []},
        {"buttons": "x"},
        {"buttons": [1]},
        {"buttons": [{"name": "A"}]},
        {"buttons": [{"name": "A", "id": ""}]},
        {"buttons": [{"name": "A", "id": "con spazio"}]},
        {"buttons": [{"name": 5, "id": "x"}]},
        {"buttons": [{"name": "A", "id": "x" * 301}]},
        {"buttons": [{"name": f"B{i}", "id": f"i{i}"} for i in range(51)]},
    ],
)
def test_parse_payload_rejects_bad_data(data: Any) -> None:
    with pytest.raises(ValueError):
        parse_payload(data)


# ----------------------------------------------------------------------
# Dispositivo
# ----------------------------------------------------------------------


async def test_device_has_button_waiting_and_last_sync(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "off"
    assert hass.states.get(entity_id(hass, entry, "sensor", "last_sync")).state == "unknown"
    assert hass.states.get(entity_id(hass, entry, "button", "sync")) is not None
    assert id_sensors(hass, entry) == {}


async def test_webhook_is_closed_until_the_button_is_pressed(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    # HA risponde 200 senza corpo a un webhook non registrato: l'app lo riconosce dal corpo vuoto.
    response = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert response.status == 200
    assert await response.text() == ""
    assert id_sensors(hass, entry) == {}
    assert hass.states.get(entity_id(hass, entry, "sensor", "last_sync")).state == "unknown"


async def test_sync_captures_buttons_and_closes_the_window(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    waiting = hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting"))
    assert waiting.state == "on" and waiting.attributes["until"]

    response = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert response.status == 200
    assert await response.json() == {"carremote": "ok", "received": 2}
    await hass.async_block_till_done()

    sensors = id_sensors(hass, entry)
    assert set(sensors) == {"CarRemote Cancello casa", "CarRemote Luce giardino"}
    assert sensors["CarRemote Cancello casa"].state == "id-cancello-AAAA"
    assert sensors["CarRemote Cancello casa"].attributes["webhook_path"] == "/api/webhook/id-cancello-AAAA"
    assert sensors["CarRemote Cancello casa"].attributes["icon"] == "mdi:gate"
    assert sensors["CarRemote Luce giardino"].state == "id-luce-BBBB"
    # nome pulito: nessun suffisso _2 sugli entity ID
    assert hass.states.get("sensor.carremote_cancello_casa") is not None

    # sincronizzazione registrata, attesa chiusa
    last = hass.states.get(entity_id(hass, entry, "sensor", "last_sync"))
    assert last.state != "unknown" and last.attributes["buttons"] == 2
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "off"
    # alla seconda richiesta il webhook e' di nuovo chiuso
    again = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert await again.text() == ""


async def test_the_ids_are_not_saved_in_the_config_entry(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    await hass.async_block_till_done()
    assert "id-cancello-AAAA" not in str(entry.data)


async def test_bad_payload_is_refused_and_the_window_stays_open(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    for body in ({"buttons": []}, {"nope": 1}):
        response = await client.post(f"/api/webhook/{SYNC_ID}", json=body)
        assert response.status == 400
        assert (await response.json())["carremote"] == "error"
    response = await client.post(
        f"/api/webhook/{SYNC_ID}", data="non json", headers={"Content-Type": "application/json"}
    )
    assert response.status == 400
    assert id_sensors(hass, entry) == {}
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "on"
    # ora quella giusta
    ok = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert (await ok.json())["carremote"] == "ok"


async def test_the_window_closes_by_itself_after_ten_minutes(
    hass: HomeAssistant, hass_client_no_auth, freezer
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await tick(hass, freezer, CARREMOTE_WAIT_SECONDS - 5)
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "on"
    await tick(hass, freezer, 10)
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "off"
    response = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert await response.text() == ""
    assert id_sensors(hass, entry) == {}


async def test_pressing_sync_again_restarts_the_ten_minutes(
    hass: HomeAssistant, hass_client_no_auth, freezer
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await tick(hass, freezer, 400)
    await press_sync(hass, entry)
    await tick(hass, freezer, 400)  # 800 s dalla prima pressione, 400 dalla seconda
    assert hass.states.get(entity_id(hass, entry, "binary_sensor", "waiting")).state == "on"
    ok = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert (await ok.json())["carremote"] == "ok"


async def test_ids_disappear_after_an_hour_and_the_history_is_purged(
    hass: HomeAssistant, hass_client_no_auth, freezer
) -> None:
    purge = async_mock_service(hass, "recorder", "purge_entities")
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    await hass.async_block_till_done()
    assert len(id_sensors(hass, entry)) == 2
    await tick(hass, freezer, CARREMOTE_KEEP_SECONDS - 10)
    assert len(id_sensors(hass, entry)) == 2
    await tick(hass, freezer, 20)
    assert id_sensors(hass, entry) == {}
    assert hass.states.get("sensor.carremote_cancello_casa") is None
    assert [c.data["entity_id"] for c in purge] == [
        ["sensor.carremote_cancello_casa", "sensor.carremote_luce_giardino"]
    ]
    assert purge[0].data["keep_days"] == 0
    # l'orario dell'ultima sincronizzazione resta
    last = hass.states.get(entity_id(hass, entry, "sensor", "last_sync"))
    assert last.state != "unknown" and last.attributes["buttons"] == 0


async def test_a_new_sync_replaces_the_old_sensors(hass: HomeAssistant, hass_client_no_auth) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    await hass.async_block_till_done()
    await press_sync(hass, entry)
    second = {"buttons": [{"name": "Cancello casa", "id": "id-NUOVO"}, {"name": "Portone", "id": "id-portone"}]}
    await client.post(f"/api/webhook/{SYNC_ID}", json=second)
    await hass.async_block_till_done()
    sensors = id_sensors(hass, entry)
    assert set(sensors) == {"CarRemote Cancello casa", "CarRemote Portone"}
    assert sensors["CarRemote Cancello casa"].state == "id-NUOVO"
    # l'entity ID e' lo stesso di prima, senza _2
    assert hass.states.get("sensor.carremote_cancello_casa").state == "id-NUOVO"
    assert hass.states.get("sensor.carremote_luce_giardino") is None
    assert hass.states.get("sensor.carremote_cancello_casa_2") is None


async def test_leftover_ids_are_removed_at_startup(hass: HomeAssistant) -> None:
    """Dopo un riavvio di HA i sensori degli ID rimasti nel registro vengono tolti, con la loro storia."""
    purge = async_mock_service(hass, "recorder", "purge_entities")
    entry = make_entry(hass)
    registry = er.async_get(hass)
    leftover = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_c1_btn_3_0",
        config_entry=entry,
        suggested_object_id="carremote_vecchio",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(leftover.entity_id) is None
    assert [c.data["entity_id"] for c in purge] == [[leftover.entity_id]]


async def test_unloading_closes_the_window_and_forgets_the_ids(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    await press_sync(hass, entry)
    await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    await hass.async_block_till_done()
    await press_sync(hass, entry)  # di nuovo in attesa
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert not [
        e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if (e.unique_id or "").startswith(f"{entry.entry_id}_c1_btn_")
    ]
    response = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert await response.text() == ""


# ----------------------------------------------------------------------
# Creazione e riconfigurazione
# ----------------------------------------------------------------------


async def test_wizard_shows_the_sync_id_and_creates_the_device(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "CarRemote", "recipe": "carremote"}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "carremote"
    sync_id = result["description_placeholders"]["sync_id"]
    assert len(sync_id) == 48 and all(c in "0123456789abcdef" for c in sync_id)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "CarRemote"
    (recipe,) = result["data"]["recipes"]
    assert recipe["type"] == "carremote" and recipe["params"] == {"sync_id": sync_id}
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(entity_id(hass, entry, "button", "sync")) is not None


async def test_reconfigure_shows_the_id_and_can_regenerate_it(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    entry = await setup(hass)
    client = await hass_client_no_auth()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "recipe_settings"}
    )
    assert result["step_id"] == "carremote_settings"
    assert result["description_placeholders"]["sync_id"] == SYNC_ID
    # senza spuntare "rigenera" non cambia nulla
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"regenerate": False})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "cancelled"
    assert entry.data["recipes"][0]["params"]["sync_id"] == SYNC_ID

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "recipe_settings"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"regenerate": True})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    new_id = entry.data["recipes"][0]["params"]["sync_id"]
    assert new_id != SYNC_ID and len(new_id) == 48
    # il vecchio ID non apre piu' nulla
    await press_sync(hass, entry)
    old = await client.post(f"/api/webhook/{SYNC_ID}", json=PAYLOAD)
    assert await old.text() == ""
    fresh = await client.post(f"/api/webhook/{new_id}", json=PAYLOAD)
    assert (await fresh.json())["carremote"] == "ok"


# ----- QR di sincronizzazione ---------------------------------------------
def test_qr_text_has_the_id_and_only_a_known_server() -> None:
    from custom_components.swapproof.carremote import qr_text

    assert qr_text("abc123", None) == "carremote://sync?id=abc123"
    assert qr_text("abc123", "") == "carremote://sync?id=abc123"
    assert (
        qr_text("abc123", "https://ha.example.org/")
        == "carremote://sync?id=abc123&server=https%3A%2F%2Fha.example.org"
    )
    assert qr_text("a b&c", None) == "carremote://sync?id=a%20b%26c"


def test_qr_png_is_a_real_png() -> None:
    from custom_components.swapproof.carremote import qr_text, render_qr_png

    png = render_qr_png(qr_text(SYNC_ID, "https://ha.example.org"))
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) > 200


async def _fetch_qr(hass: HomeAssistant, entry: MockConfigEntry, hass_client, monkeypatch) -> tuple[bytes, list[str]]:
    seen: list[str] = []
    real = __import__("custom_components.swapproof.image", fromlist=["render_qr_png"]).render_qr_png

    def spy(text: str) -> bytes:
        seen.append(text)
        return real(text)

    monkeypatch.setattr("custom_components.swapproof.image.render_qr_png", spy)
    state = hass.states.get(entity_id(hass, entry, "image", "qr"))
    assert state is not None
    client = await hass_client()
    response = await client.get(state.attributes["entity_picture"])
    assert response.status == 200
    assert response.content_type == "image/png"
    return await response.read(), seen


async def test_qr_image_carries_the_sync_id_and_the_external_server(
    hass: HomeAssistant, hass_client, monkeypatch
) -> None:
    await hass.config.async_update(external_url="https://ha.example.org")
    entry = await setup(hass)
    body, seen = await _fetch_qr(hass, entry, hass_client, monkeypatch)
    assert body.startswith(b"\x89PNG")
    assert seen == [f"carremote://sync?id={SYNC_ID}&server=https%3A%2F%2Fha.example.org"]


async def test_qr_image_without_an_external_address_has_only_the_id(
    hass: HomeAssistant, hass_client, monkeypatch
) -> None:
    entry = await setup(hass)
    _, seen = await _fetch_qr(hass, entry, hass_client, monkeypatch)
    assert seen == [f"carremote://sync?id={SYNC_ID}"]
