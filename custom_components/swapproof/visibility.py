"""Nasconde le entita' dell'hardware (Visibile = off) e le ripristina quando serve.

Le entita' nascoste continuano a funzionare in automazioni e script: spariscono solo
dalle dashboard generate in automatico. SwapProof ricorda quelle che ha nascosto lui,
per ripristinare solo quelle.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, ROLE_SOURCE


def device_entity_ids(hass: HomeAssistant, device_id: str | None) -> list[str]:
    """ID di registro di tutte le entita' di un dispositivo fisico (non SwapProof)."""
    if not device_id:
        return []
    registry = er.async_get(hass)
    return [
        e.id
        for e in er.async_entries_for_device(registry, device_id, include_disabled_entities=True)
        if e.platform != DOMAIN
    ]


def source_registry_ids(hass: HomeAssistant, roles: Iterable[dict[str, Any]]) -> list[str]:
    """ID di registro delle sorgenti dei ruoli (quelle senza voce di registro sono saltate)."""
    registry = er.async_get(hass)
    ids: list[str] = []
    for role in roles:
        entry = registry.async_get(role[ROLE_SOURCE])
        if entry is not None and entry.platform != DOMAIN:
            ids.append(entry.id)
    return ids


def hide_entities(hass: HomeAssistant, registry_ids: Iterable[str]) -> list[str]:
    """Nasconde le entita' ancora visibili. Ritorna gli ID che ha nascosto davvero."""
    registry = er.async_get(hass)
    done: list[str] = []
    for rid in dict.fromkeys(registry_ids):
        entry = registry.async_get(rid)
        if entry is None or entry.hidden_by is not None or entry.platform == DOMAIN:
            continue
        registry.async_update_entity(entry.entity_id, hidden_by=er.RegistryEntryHider.USER)
        done.append(entry.id)
    return done


def restore_entities(hass: HomeAssistant, registry_ids: Iterable[str]) -> None:
    """Rende di nuovo visibili le entita' nascoste da noi (se esistono ancora)."""
    registry = er.async_get(hass)
    for rid in registry_ids:
        entry = registry.async_get(rid)
        if entry is not None and entry.hidden_by is er.RegistryEntryHider.USER:
            registry.async_update_entity(entry.entity_id, hidden_by=None)
