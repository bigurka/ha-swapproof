"""Costruzione e modifica dei ruoli di un dispositivo astratto."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import (
    MIRROR_DOMAINS,
    ROLE_ADOPT_PENDING,
    ROLE_ADOPTED,
    ROLE_AS,
    ROLE_DOMAIN,
    ROLE_MAIN,
    ROLE_FP,
    ROLE_KEY,
    ROLE_NAME,
    ROLE_SOURCE,
)
from .const import logical_domain
from .source import fingerprint, source_for


_EVENT_NAMES = {"button": "Pulsante", "doorbell": "Campanello", "motion": "Movimento"}


def default_role_name(hass: HomeAssistant, entity_id: str) -> str:
    """Nome proposto per il ruolo: quello dell'entita' fisica."""
    entry = er.async_get(hass).async_get(entity_id)
    if entity_id.startswith("event."):
        # Un evento si chiama dal tipo: "Pulsante" dice piu' dell'"Inserisci" di uno Shelly.
        state = hass.states.get(entity_id)
        device_class = state.attributes.get("device_class") if state is not None else None
        device_class = device_class or (
            (entry.device_class or entry.original_device_class) if entry else None
        )
        if device_class in _EVENT_NAMES:
            return _EVENT_NAMES[device_class]
    if entry is not None:
        if entry.name or entry.original_name:
            return (entry.name or entry.original_name).strip()  # type: ignore[union-attr]
        # Entita' senza nome proprio (e' la principale del suo dispositivo): il
        # nome mostrato sarebbe quello del dispositivo fisico, che non vogliamo.
        return entry.domain.replace("_", " ").title()
    state = hass.states.get(entity_id)
    if state is not None and state.attributes.get("friendly_name"):
        return str(state.attributes["friendly_name"])
    return entity_id.split(".", 1)[1].replace("_", " ").title()


def _unique_name(name: str, taken: set[str]) -> str:
    candidate = name
    n = 2
    while candidate.casefold() in taken:
        candidate = f"{name} {n}"
        n += 1
    return candidate


def next_key(existing: list[dict[str, Any]]) -> str:
    used = {r[ROLE_KEY] for r in existing}
    n = 1
    while f"r{n}" in used:
        n += 1
    return f"r{n}"


def build_roles(
    hass: HomeAssistant,
    entity_ids: list[str],
    *,
    adopt: bool,
    existing: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Crea i ruoli (specchi) per le entita' fisiche scelte.

    Salta i duplicati, i domini non supportati e gli entity_id gia' presenti
    in `existing`. Ritorna solo i ruoli nuovi.
    """
    existing = existing or []
    taken = {r[ROLE_NAME].casefold() for r in existing}
    present_sources = {r[ROLE_SOURCE] for r in existing}
    new_roles: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entity_id in entity_ids:
        domain = entity_id.split(".", 1)[0]
        if domain not in MIRROR_DOMAINS or entity_id in seen:
            continue
        seen.add(entity_id)
        source = source_for(hass, entity_id)
        if source in present_sources:
            continue
        name = _unique_name(default_role_name(hass, entity_id), taken)
        taken.add(name.casefold())
        registered = er.async_get(hass).async_get(entity_id) is not None
        new_roles.append(
            {
                ROLE_KEY: next_key(existing + new_roles),
                ROLE_DOMAIN: domain,
                ROLE_AS: domain,
                ROLE_MAIN: False,
                ROLE_SOURCE: source,
                ROLE_NAME: name,
                ROLE_FP: fingerprint(hass, entity_id),
                ROLE_ADOPTED: None,
                # Si puo' adottare solo se l'entita' fisica ha una voce nel registro.
                ROLE_ADOPT_PENDING: bool(adopt and registered),
            }
        )
    return ensure_main(existing + new_roles) and new_roles


_MAIN_PRIORITY = ("light", "cover", "valve", "fan", "lock", "siren", "switch")


def ensure_main(roles: list[dict[str, Any]], *, force: bool = False) -> bool:
    """Garantisce una sola entita' principale: se manca, sceglie la luce, poi lo switch.

    Modifica i ruoli sul posto. Ritorna sempre True (comodo per il chaining).
    """
    marked = [r for r in roles if r.get(ROLE_MAIN)]
    if (len(marked) == 1 and not force) or not roles:
        return True
    for role in roles:
        role[ROLE_MAIN] = False
    for domain in _MAIN_PRIORITY:
        for role in roles:
            if logical_domain(role) == domain:
                role[ROLE_MAIN] = True
                return True
    # Gli eventi non sono mai l'entita' principale: tolgono il nome a una luce o a una cover.
    others = [r for r in roles if r[ROLE_DOMAIN] != "event"]
    if others:
        others[0][ROLE_MAIN] = True
    return True


def set_main(roles: list[dict[str, Any]], key: str) -> None:
    """Fa diventare principale il ruolo `key` (se esiste)."""
    if not any(r[ROLE_KEY] == key for r in roles):
        return
    for role in roles:
        role[ROLE_MAIN] = role[ROLE_KEY] == key


def set_exposure(role: dict[str, Any], exposed_as: str) -> None:
    """Cambia il tipo di entita' mostrata (switch -> light). L'adozione non vale piu'."""
    role[ROLE_AS] = exposed_as
    if exposed_as != role[ROLE_DOMAIN]:
        role[ROLE_ADOPT_PENDING] = False


def role_slug(role: dict[str, Any]) -> str:
    return slugify(role[ROLE_NAME])
