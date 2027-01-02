"""Shared logging and facade resolution helpers for the sessions package."""

from __future__ import annotations

import logging
import sys
from typing import Any

logger = logging.getLogger("agent_fleet.sessions")

_FACADE_MODULE_NAME = "agent_fleet.services.session_service"


def resolve_facade_attr(name: str, default: Any) -> Any:
    """Resolve an attribute via the session_service facade if loaded.

    Allows existing tests that monkeypatch ``session_service.<attr>`` (for example
    ``build_runner`` or ``get_settings``) to keep working transparently after the
    package split without introducing circular imports.
    """
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default
