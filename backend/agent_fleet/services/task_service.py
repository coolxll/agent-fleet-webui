"""Backwards-compatible facade for task board and managed Agent handoffs.

Implementation lives under ``agent_fleet.services.tasks``. All public and
test-used symbols (including monkeypatch targets such as
``get_session_transcript``, ``build_runner``, ``to_ref``, ``get_settings``,
``session_scope``, ``BRIDGE``, and ``_jobs``) are re-exported here.
"""

from __future__ import annotations

from agent_fleet.db import session_scope
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.session_service import get_session_transcript, mask_sensitive_text
from agent_fleet.services.task_agent_bridge import BRIDGE
from agent_fleet.services.tasks import (
    ACTIVE,
    CONTEXT_LIMIT,
    OUTPUT_LIMIT,
    STATUSES,
    TaskError,
    _categorize_failure,
    _check_workspace_safety,
    _command,
    _compute_task_recovery_info,
    _determine_execution_phase,
    _dispatch_lock,
    _execute,
    _find_session_locators,
    _is_stage_resumable,
    _is_valid_source_stage,
    _jobs,
    _release_cancelled,
    _stages,
    _target,
    _task,
    _terminate,
    _update_stage,
    backfill_stage_sessions,
    cancel_execution,
    create_task,
    get_task,
    get_task_recovery_info,
    link_session,
    list_tasks,
    logger,
    preview_handoff,
    recover_interrupted,
    resolve_stage_session,
    shutdown,
    stage_dict,
    start_handoff,
    task_dict,
    update_task,
)
from agent_fleet.settings import get_settings

__all__ = [
    "ACTIVE", "BRIDGE", "CONTEXT_LIMIT", "OUTPUT_LIMIT", "STATUSES", "TaskError",
    "_categorize_failure", "_check_workspace_safety", "_command",
    "_compute_task_recovery_info", "_determine_execution_phase", "_dispatch_lock",
    "_execute", "_find_session_locators", "_is_stage_resumable",
    "_is_valid_source_stage", "_jobs", "_release_cancelled", "_stages",
    "_target", "_task", "_terminate", "_update_stage",
    "backfill_stage_sessions", "build_runner", "cancel_execution", "create_task",
    "get_session_transcript", "get_settings", "get_task", "get_task_recovery_info",
    "link_session", "list_tasks", "logger", "mask_sensitive_text",
    "preview_handoff", "recover_interrupted", "resolve_stage_session",
    "session_scope", "shutdown", "stage_dict", "start_handoff", "task_dict",
    "to_ref", "update_task",
]
