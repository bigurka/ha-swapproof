"""Avvio test: stub Windows + homeassistant importato PRIMA di pytest (alias httpx)."""
import sys
import types

# Moduli solo-Linux richiesti da homeassistant.runner
sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))
_res = types.ModuleType("resource")
_res.getrlimit = lambda *_: (0, 0)
_res.setrlimit = lambda *_: None
_res.RLIMIT_NOFILE = 0
sys.modules.setdefault("resource", _res)

import homeassistant  # noqa: E402,F401  (deve venire prima di qualsiasi import httpx)
import pytest_socket  # noqa: E402

pytest_socket.disable_socket = lambda *a, **k: None

import homeassistant.components.logger as _logger  # noqa: E402

if not hasattr(_logger, "_clear_logger_overwrites"):
    _logger._clear_logger_overwrites = lambda hass: None

import pytest  # noqa: E402

sys.exit(pytest.main(sys.argv[1:]))
