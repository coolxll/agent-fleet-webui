"""Task board, managed Agent handoffs, dispatch, and recovery package."""

from __future__ import annotations

from agent_fleet.services.tasks._hooks import logger
from agent_fleet.services.tasks.dispatch import (
    _command,
    _execute,
    _terminate,
    _update_stage,
)
from agent_fleet.services.tasks.handoff import (
    _target,
    preview_handoff,
)
from agent_fleet.services.tasks.lifecycle import (
    cancel_execution,
    create_task,
    get_task,
    link_session,
    list_tasks,
    shutdown,
    start_handoff,
    task_dict,
    update_task,
)
from agent_fleet.services.tasks.models import (
    ACTIVE,
    CONTEXT_LIMIT,
    OUTPUT_LIMIT,
    STATUSES,
    TaskError,
    _dispatch_lock,
    _is_stage_resumable,
    _is_valid_source_stage,
    _jobs,
    _stages,
    _task,
    backfill_stage_sessions,
    resolve_stage_session,
    stage_dict,
)
from agent_fleet.services.tasks.recovery import (
    _categorize_failure,
    _check_workspace_safety,
    _compute_task_recovery_info,
    _determine_execution_phase,
    _find_session_locators,
    _release_cancelled,
    get_task_recovery_info,
    recover_interrupted,
)

__all__ = [
    "ACTIVE",
    "CONTEXT_LIMIT",
    "OUTPUT_LIMIT",
    "STATUSES",
    "TaskError",
    "_categorize_failure",
    "_check_workspace_safety",
    "_command",
    "_compute_task_recovery_info",
    "_determine_execution_phase",
    "_dispatch_lock",
    "_execute",
    "_find_session_locators",
    "_is_stage_resumable",
    "_is_valid_source_stage",
    "_jobs",
    "_release_cancelled",
    "_stages",
    "_target",
    "_task",
    "_terminate",
    "_update_stage",
    "backfill_stage_sessions",
    "cancel_execution",
    "create_task",
    "get_task",
    "get_task_recovery_info",
    "link_session",
    "list_tasks",
    "logger",
    "preview_handoff",
    "recover_interrupted",
    "resolve_stage_session",
    "shutdown",
    "stage_dict",
    "start_handoff",
    "task_dict",
    "update_task",
]
