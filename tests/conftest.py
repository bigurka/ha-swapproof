"""Fixture comuni. Ambiente Windows: stub per i moduli solo-Linux usati da HA."""

from __future__ import annotations

import sys
import types

# Su Windows mancano `fcntl` e `resource`, importati da parti di HA.
if "fcntl" not in sys.modules:
    sys.modules["fcntl"] = types.ModuleType("fcntl")
if "resource" not in sys.modules:
    _res = types.ModuleType("resource")
    _res.getrlimit = lambda *_: (0, 0)  # type: ignore[attr-defined]
    _res.setrlimit = lambda *_: None  # type: ignore[attr-defined]
    _res.RLIMIT_NOFILE = 0  # type: ignore[attr-defined]
    sys.modules["resource"] = _res

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Abilita il caricamento di custom_components/ nei test."""
    yield
