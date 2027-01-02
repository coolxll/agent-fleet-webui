"""Multi-host AI coding usage collection and read-only aggregation package."""

from __future__ import annotations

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

__all__ = [
    "DEFAULT_SYNC_DAYS",
    "MAX_SYNC_DAYS",
    "SYNC_CONCURRENCY",
    "SYNC_TIMEOUT_SECONDS",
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
