"""Remote operational actions (upgrade, daemon recycling, batch queues) package."""

from __future__ import annotations

from agent_fleet.services.actions._hooks import logger
from agent_fleet.services.actions.commands import (
    HERMES_INSTALL_URL,
    OFFICIAL_UPDATERS,
    UPGRADE_RULES,
    WIN_PATH_BOOTSTRAP,
    _post_upgrade_cleanup,
    build_upgrade_script,
)
from agent_fleet.services.actions.executor import (
    _background_tasks,
    _get_lock,
    _host_locks,
    _tasks,
    _writeback_operation_status,
    get_active_task_for_installation,
    get_upgrade_task,
    list_upgrade_tasks,
)
from agent_fleet.services.actions.upgrade import (
    _run_background_upgrade,
    find_outdated_installations,
    start_batch_upgrade,
    start_upgrade_task,
    upgrade_agent_installation,
)

__all__ = [
    "HERMES_INSTALL_URL",
    "OFFICIAL_UPDATERS",
    "UPGRADE_RULES",
    "WIN_PATH_BOOTSTRAP",
    "_background_tasks",
    "_get_lock",
    "_host_locks",
    "_post_upgrade_cleanup",
    "_run_background_upgrade",
    "_tasks",
    "_writeback_operation_status",
    "build_upgrade_script",
    "find_outdated_installations",
    "get_active_task_for_installation",
    "get_upgrade_task",
    "list_upgrade_tasks",
    "logger",
    "start_batch_upgrade",
    "start_upgrade_task",
    "upgrade_agent_installation",
]
