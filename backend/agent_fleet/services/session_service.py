"""Backwards-compatible facade for multi-host session discovery and transcript parsing.

Implementation lives under ``agent_fleet.services.sessions``. All public and test-used
symbols (including monkeypatch targets such as ``build_runner``, ``to_ref``,
``get_settings``, and ``session_scope``) are re-exported here.
"""

from __future__ import annotations

from agent_fleet import models
from agent_fleet.db import session_scope
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.sessions import (
    COLLECTOR_SCRIPT_PY,
    COLLECTOR_SCRIPT_WIN,
    REMOTE_READONLY_SQLITE_HELPER,
    SECRET_PATTERNS,
    aggregate_opencode_parts,
    clean_transcript_text,
    detect_codex_project_from_rollout,
    extract_git_repo_name,
    extract_project_from_slug,
    generate_resume_command,
    get_git_repo_name_from_dir,
    get_session_transcript,
    is_generic_name,
    is_generic_path,
    list_sessions,
    logger,
    mask_sensitive_data,
    mask_sensitive_text,
    open_readonly_sqlite,
    parse_raw_transcript_lines,
    parse_timestamp,
    sanitize_tool_call,
    sanitize_turn,
    scan_sessions_for_runtime,
    sync_all_sessions,
    toggle_pin_session,
)
from agent_fleet.settings import get_settings

__all__ = [
    "COLLECTOR_SCRIPT_PY",
    "COLLECTOR_SCRIPT_WIN",
    "REMOTE_READONLY_SQLITE_HELPER",
    "SECRET_PATTERNS",
    "aggregate_opencode_parts",
    "build_runner",
    "clean_transcript_text",
    "detect_codex_project_from_rollout",
    "extract_git_repo_name",
    "extract_project_from_slug",
    "generate_resume_command",
    "get_git_repo_name_from_dir",
    "get_session_transcript",
    "get_settings",
    "is_generic_name",
    "is_generic_path",
    "list_sessions",
    "logger",
    "mask_sensitive_data",
    "mask_sensitive_text",
    "models",
    "open_readonly_sqlite",
    "parse_raw_transcript_lines",
    "parse_timestamp",
    "sanitize_tool_call",
    "sanitize_turn",
    "scan_sessions_for_runtime",
    "session_scope",
    "sync_all_sessions",
    "to_ref",
    "toggle_pin_session",
]
