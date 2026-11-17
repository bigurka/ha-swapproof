"""Collegamento alle entita' fisiche: risoluzione, impronta, abbinamento."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.helpers import entity_registry as er

from .const import ROLE_FP


def resolve_source(hass: HomeAssistant, source: str | None) -> str | None:
    """Ritorna l'entity_id attuale della sorgente, o None se non esiste piu'.

    `source` e' normalmente l'ID interno del registro entita' (sopravvive ai
    rinomini); se l'entita' fisica non ha voce nel registro e' un entity_id.
    """
    if not source:
        return None
    entry = er.async_get(hass).async_get(source)
    if entry is not None:
        return entry.entity_id
    if valid_entity_id(source):
        return source
    return None


def source_for(hass: HomeAssistant, entity_id: str) -> str:
    """Valore da salvare come sorgente per un entity_id (ID interno se c'e')."""
    entry = er.async_get(hass).async_get(entity_id)
    return entry.id if entry is not None else entity_id


def _norm(text: str | None) -> str:
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def fingerprint(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """Caratteristiche di un'entita' fisica, per riabbinarla a un nuovo hardware."""
    entry = er.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    attrs = state.attributes if state is not None else {}
    device_class = attrs.get("device_class")
    unit = attrs.get("unit_of_measurement")
    translation_key = None
    original_name = None
    if entry is not None:
        device_class = device_class or entry.device_class or entry.original_device_class
        unit = unit or entry.unit_of_measurement
        translation_key = entry.translation_key
        original_name = entry.name or entry.original_name
    if original_name is None and state is not None:
        original_name = attrs.get("friendly_name")
    return {
        "device_class": device_class,
        "unit": unit,
        "translation_key": translation_key,
        "name": original_name,
    }


@dataclass(frozen=True)
class Candidate:
    """Entita' fisica candidata a diventare la nuova sorgente."""

    entity_id: str
    domain: str
    fp: dict[str, Any]


def _score(role_fp: dict[str, Any], cand_fp: dict[str, Any]) -> int:
    score = 0
    if role_fp.get("translation_key") and role_fp["translation_key"] == cand_fp.get(
        "translation_key"
    ):
        score += 4
    if role_fp.get("device_class") and role_fp["device_class"] == cand_fp.get(
        "device_class"
    ):
        score += 3
    if role_fp.get("unit") and role_fp["unit"] == cand_fp.get("unit"):
        score += 1
    if _norm(role_fp.get("name")) and _norm(role_fp.get("name")) == _norm(
        cand_fp.get("name")
    ):
        score += 2
    return score


def propose_matches(
    roles: list[dict[str, Any]], candidates: list[Candidate]
) -> dict[str, str]:
    """Abbina ogni ruolo a una candidata dello stesso dominio (1 a 1).

    Ritorna {chiave ruolo: entity_id}. I ruoli senza abbinamento affidabile
    restano fuori: l'utente li sceglie a mano nel modulo.
    """
    pairs: list[tuple[int, int, int]] = []
    for ri, role in enumerate(roles):
        for ci, cand in enumerate(candidates):
            if cand.domain != role["domain"]:
                continue
            score = _score(role.get(ROLE_FP) or {}, cand.fp)
            if score > 0:
                pairs.append((score, ri, ci))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))

    used_roles: set[int] = set()
    used_cands: set[int] = set()
    result: dict[str, str] = {}
    for _score_value, ri, ci in pairs:
        if ri in used_roles or ci in used_cands:
            continue
        used_roles.add(ri)
        used_cands.add(ci)
        result[roles[ri]["key"]] = candidates[ci].entity_id

    # Se in un dominio resta esattamente 1 ruolo e 1 candidata, sono per forza una coppia.
    for domain in {r["domain"] for r in roles}:
        free_roles = [
            i
            for i, r in enumerate(roles)
            if r["domain"] == domain and i not in used_roles
        ]
        free_cands = [
            i
            for i, c in enumerate(candidates)
            if c.domain == domain and i not in used_cands
        ]
        if len(free_roles) == 1 and len(free_cands) == 1:
            result[roles[free_roles[0]]["key"]] = candidates[free_cands[0]].entity_id
    return result


def describe_differences(
    role_fp: dict[str, Any], new_fp: dict[str, Any]
) -> list[str]:
    """Differenze rilevanti tra la vecchia e la nuova sorgente (testo breve)."""
    notes: list[str] = []
    if (role_fp.get("device_class") or None) != (new_fp.get("device_class") or None):
        notes.append(
            f"device_class {role_fp.get('device_class')} -> {new_fp.get('device_class')}"
        )
    if (role_fp.get("unit") or None) != (new_fp.get("unit") or None):
        notes.append(f"unit {role_fp.get('unit')} -> {new_fp.get('unit')}")
    return notes
