"""Backwards-compatible facade for remote operational actions (upgrade, repair).

Implementation lives under ``agent_fleet.services.actions``. All public and
test-used symbols (including monkeypatch targets such as ``build_runner``,
``scan_runtime``, ``persist_result``, ``find_outdated_installations``,
``to_ref``, ``get_settings``, ``session_scope``, and ``_tasks``) are
re-exported here.
"""

from __future__ import annotations

from agent_fleet import models
from agent_fleet.db import session_scope
from agent_fleet.remotes.probe import PATH_BOOTSTRAP
from agent_fleet.services.actions import (
    HERMES_INSTALL_URL,
    OFFICIAL_UPDATERS,
    UPGRADE_RULES,
    WIN_PATH_BOOTSTRAP,
    _background_tasks,
    _get_lock,
    _host_locks,
    _post_upgrade_cleanup,
    _run_background_upgrade,
    _tasks,
    _writeback_operation_status,
    build_upgrade_script,
    find_outdated_installations,
    get_active_task_for_installation,
    get_upgrade_task,
    list_upgrade_tasks,
    logger,
    start_batch_upgrade,
    start_upgrade_task,
    upgrade_agent_installation,
)
from agent_fleet.services.persist import persist_result
from agent_fleet.services.scanner import build_runner, scan_runtime, to_ref
from agent_fleet.settings import get_settings

__all__ = [
    "HERMES_INSTALL_URL",
    "OFFICIAL_UPDATERS",
    "PATH_BOOTSTRAP",
    "UPGRADE_RULES",
    "WIN_PATH_BOOTSTRAP",
    "_background_tasks",
    "_get_lock",
    "_host_locks",
    "_post_upgrade_cleanup",
    "_run_background_upgrade",
    "_tasks",
    "_writeback_operation_status",
    "build_runner",
    "build_upgrade_script",
    "find_outdated_installations",
    "get_active_task_for_installation",
    "get_settings",
    "get_upgrade_task",
    "list_upgrade_tasks",
    "logger",
    "models",
    "persist_result",
    "scan_runtime",
    "session_scope",
    "start_batch_upgrade",
    "start_upgrade_task",
    "to_ref",
    "upgrade_agent_installation",
]
