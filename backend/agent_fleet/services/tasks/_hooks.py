"""Shared logging and facade hook resolution helpers for the tasks package."""

from __future__ import annotations

import logging
import sys
from typing import Any

logger = logging.getLogger("agent_fleet.tasks")

_FACADE_MODULE_NAME = "agent_fleet.services.task_service"


def resolve_facade_attr(name: str, default: Any) -> Any:
    """Resolve an attribute via the task_service facade if loaded.

    Allows existing tests that monkeypatch ``task_service.<attr>`` (for example
    ``get_session_transcript``, ``build_runner``, or ``_jobs``) to keep working
    transparently after the package split without circular imports.
    """
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default
