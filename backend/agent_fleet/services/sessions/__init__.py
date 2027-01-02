"""Multi-host session discovery, indexing, sanitization, and transcript parsing."""

from __future__ import annotations

from agent_fleet.services.sessions._hooks import logger
from agent_fleet.services.sessions.collectors import (
    COLLECTOR_SCRIPT_PY,
    COLLECTOR_SCRIPT_WIN,
    REMOTE_READONLY_SQLITE_HELPER,
)
from agent_fleet.services.sessions.project_detect import (
    detect_codex_project_from_rollout,
    extract_git_repo_name,
    extract_project_from_slug,
    get_git_repo_name_from_dir,
    is_generic_name,
    is_generic_path,
)
from agent_fleet.services.sessions.sanitize import (
    SECRET_PATTERNS,
    clean_transcript_text,
    mask_sensitive_data,
    mask_sensitive_text,
    parse_timestamp,
    sanitize_tool_call,
    sanitize_turn,
)
from agent_fleet.services.sessions.store import (
    generate_resume_command,
    list_sessions,
    open_readonly_sqlite,
    scan_sessions_for_runtime,
    sync_all_sessions,
    toggle_pin_session,
)
from agent_fleet.services.sessions.transcript import (
    aggregate_opencode_parts,
    get_session_transcript,
    parse_raw_transcript_lines,
)

__all__ = [
    "COLLECTOR_SCRIPT_PY",
    "COLLECTOR_SCRIPT_WIN",
    "REMOTE_READONLY_SQLITE_HELPER",
    "SECRET_PATTERNS",
    "aggregate_opencode_parts",
    "clean_transcript_text",
    "detect_codex_project_from_rollout",
    "extract_git_repo_name",
    "extract_project_from_slug",
    "generate_resume_command",
    "get_git_repo_name_from_dir",
    "get_session_transcript",
    "is_generic_name",
    "is_generic_path",
    "list_sessions",
    "logger",
    "mask_sensitive_data",
    "mask_sensitive_text",
    "open_readonly_sqlite",
    "parse_raw_transcript_lines",
    "parse_timestamp",
    "sanitize_tool_call",
    "sanitize_turn",
    "scan_sessions_for_runtime",
    "sync_all_sessions",
    "toggle_pin_session",
]
