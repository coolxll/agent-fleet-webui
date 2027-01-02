"""Multi-host AI coding usage collection and read-only aggregation service.

Backwards-compatible facade over ``agent_fleet.services.usage``.

Matches Magpie's full usage model by collecting pre-aggregated daily token and
request metrics from BOTH:
  1. Magpie gateway logs (``~/.config/magpie/usage.jsonl``)
  2. Native coding-agent session logs on each machine:
     - Antigravity / AGY (``~/.gemini/antigravity{-cli,}/brain/*/transcript*.jsonl``)
     - Codex (``~/.codex/sessions/*/*/*/rollout-*.jsonl[.zst]``)
     - Claude Code (``~/.claude/projects/**/*.jsonl``)
     - Pi (``~/.pi/agent/sessions/**/*.jsonl``)
     - OpenCode (``~/.local/share/opencode/opencode.db``)

Requests that traversed the Magpie gateway and also appear in native session
logs are deduplicated by ``(day, input, output, cache_read)`` multiset so they
are never double-counted.

Read queries (``get_usage_summary``) operate strictly against SQLite with
zero external network calls and zero silent DB writes.
"""

from __future__ import annotations

import logging

from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.usage.aggregate import (
    DEFAULT_SYNC_DAYS,
    MAX_SYNC_DAYS,
    SYNC_CONCURRENCY,
    SYNC_TIMEOUT_SECONDS,
    _bucket_add,
    _clean_dim,
    _nonneg_int,
    _parse_iso_utc,
    aggregate_usage_jsonl_lines,
    local_tz_offset_minutes,
)
from agent_fleet.services.usage.local_collector import _collect_local_sync, _query_sqlite_readonly
from agent_fleet.services.usage.remote_scripts import (
    _build_posix_collector_script,
    _build_windows_collector_script,
)
from agent_fleet.services.usage.summary import (
    _add_row,
    _empty_counter,
    _finalize_metrics,
    get_usage_summary,
)
from agent_fleet.services.usage.sync import (
    _collect_runtime_usage,
    _get_sync_lock,
    _persist_runtime_usage,
    _sync_locks,
    sync_usage,
)
from agent_fleet.settings import get_settings

logger = logging.getLogger("agent_fleet.usage")

__all__ = [
    "logger",
    "DEFAULT_SYNC_DAYS",
    "MAX_SYNC_DAYS",
    "SYNC_CONCURRENCY",
    "SYNC_TIMEOUT_SECONDS",
    "build_runner",
    "to_ref",
    "get_settings",
    "local_tz_offset_minutes",
    "aggregate_usage_jsonl_lines",
    "sync_usage",
    "get_usage_summary",
    "_sync_locks",
    "_get_sync_lock",
    "_nonneg_int",
    "_parse_iso_utc",
    "_clean_dim",
    "_bucket_add",
    "_query_sqlite_readonly",
    "_collect_local_sync",
    "_build_posix_collector_script",
    "_build_windows_collector_script",
    "_collect_runtime_usage",
    "_persist_runtime_usage",
    "_finalize_metrics",
    "_empty_counter",
    "_add_row",
]
