"""Shared logging and facade hook resolution helpers for the actions package."""

from __future__ import annotations

import logging
import sys
from typing import Any

logger = logging.getLogger("agent_fleet.actions")

_FACADE_MODULE_NAME = "agent_fleet.services.action_service"


def resolve_facade_attr(name: str, default: Any) -> Any:
    """Resolve an attribute via the action_service facade if loaded.

    Allows existing tests that monkeypatch ``action_service.<attr>`` (for example
    ``build_runner``, ``scan_runtime``, ``persist_result``, or ``_tasks``) to
    keep working transparently after the package split without circular imports.
    """
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default
