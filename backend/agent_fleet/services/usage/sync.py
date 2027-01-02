"""Runtime usage collection, persistence, and fleet sync orchestration."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sqlite3
import subprocess
import sys
import weakref
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from agent_fleet import models, usage_models
from agent_fleet.adapters.sanitize import sanitize_text
from agent_fleet.db import session_scope
from agent_fleet.remotes.executor import RemoteError
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.usage.aggregate import (
    DEFAULT_SYNC_DAYS,
    MAX_SYNC_DAYS,
    SYNC_CONCURRENCY,
    SYNC_TIMEOUT_SECONDS,
    _clean_dim,
    _nonneg_int,
    local_tz_offset_minutes,
)
from agent_fleet.services.usage.local_collector import _collect_local_sync
from agent_fleet.services.usage.remote_scripts import (
    _build_posix_collector_script,
    _build_windows_collector_script,
)
from agent_fleet.settings import get_settings

logger = logging.getLogger("agent_fleet.usage")

_DEFAULT_BUILD_RUNNER = build_runner
_DEFAULT_TO_REF = to_ref
_DEFAULT_GET_SETTINGS = get_settings
_DEFAULT_COLLECT_LOCAL = _collect_local_sync

_sync_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _resolve_facade_hook(name: str, local_val: Any, default_val: Any) -> Any:
    """Resolve hook supporting monkeypatching on either this module or ``usage_service``."""
    if local_val is not default_val:
        return local_val
    facade = sys.modules.get("agent_fleet.services.usage_service")
    if facade is not None:
        facade_val = getattr(facade, name, default_val)
        if facade_val is not default_val:
            return facade_val
    return local_val


def _get_sync_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _sync_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _sync_locks[loop] = lock
    return lock


async def _collect_runtime_usage(
    rt: models.Runtime, days: int, tz_offset_minutes: int
) -> dict[str, Any]:
    """Collect pre-aggregated usage from a single runtime."""
    if rt.transport == "local":
        collect_local = _resolve_facade_hook(
            "_collect_local_sync", _collect_local_sync, _DEFAULT_COLLECT_LOCAL
        )
        try:
            return await asyncio.to_thread(collect_local, days, tz_offset_minutes)
        except (OSError, sqlite3.Error, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
            logger.debug("Local usage collection failed for runtime %s: %s", rt.id, exc)
            return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    runner_factory = _resolve_facade_hook("build_runner", build_runner, _DEFAULT_BUILD_RUNNER)
    ref_factory = _resolve_facade_hook("to_ref", to_ref, _DEFAULT_TO_REF)
    settings_factory = _resolve_facade_hook("get_settings", get_settings, _DEFAULT_GET_SETTINGS)

    try:
        runner = runner_factory(ref_factory(rt), settings_factory())
    except (ValueError, TypeError, OSError, RemoteError, RuntimeError) as exc:
        logger.debug("Failed to construct runner for runtime %s: %s", rt.id, exc)
        return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    try:
        if rt.transport == "windows":
            script = _build_windows_collector_script(days, tz_offset_minutes)
            bootstrap = base64.b64encode(
                "$code = [Console]::In.ReadToEnd(); Invoke-Expression $code".encode("utf-16-le")
            ).decode("ascii")
            res = await runner.run_stdin(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-EncodedCommand",
                    bootstrap,
                ],
                script,
                timeout=SYNC_TIMEOUT_SECONDS,
            )
        else:
            script = _build_posix_collector_script(days, tz_offset_minutes)
            res = await runner.run_stdin(["python3", "-"], script, timeout=SYNC_TIMEOUT_SECONDS)
    except (
        OSError,
        ValueError,
        RemoteError,
        asyncio.TimeoutError,
        subprocess.SubprocessError,
        RuntimeError,
    ) as exc:
        logger.debug("Remote usage collector failed for runtime %s: %s", rt.id, exc)
        return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    if not res.ok:
        reason = res.failure_reason() or "remote execution failed"
        return {"status": "error", "error": sanitize_text(reason)[:300]}

    raw_out = (res.stdout or "").strip()
    if not raw_out:
        return {"status": "error", "error": "empty output from usage collector"}

    # Parse last non-empty JSON line in case login shell printed a banner.
    payload = None
    for candidate in reversed(raw_out.splitlines()):
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict) and "status" in parsed:
                payload = parsed
                break
        except json.JSONDecodeError:
            continue

    if payload is None:
        return {"status": "error", "error": "invalid JSON output from usage collector"}
    return payload


def _persist_runtime_usage(
    runtime_id: str, result: dict[str, Any], days: int
) -> dict[str, Any]:
    now = models.utcnow()
    status = str(result.get("status") or "error")
    error_msg = result.get("error")
    if isinstance(error_msg, str):
        error_msg = sanitize_text(error_msg)[:500]
    else:
        error_msg = None

    with session_scope() as session:
        state = session.get(usage_models.UsageSyncState, runtime_id)
        if state is None:
            state = usage_models.UsageSyncState(runtime_id=runtime_id)
            session.add(state)

        state.status = status
        state.days_window = days
        state.last_sync_at = now
        state.last_error = error_msg

        if status == "ok":
            state.computer_id = result.get("computer_id")
            state.source_path = result.get("source_path")
            state.records_scanned = _nonneg_int(result.get("records_scanned"))
            state.last_record_at = result.get("last_record_at")
            state.last_error = None

            cutoff_day = result.get("cutoff_day")
            if isinstance(cutoff_day, str) and len(cutoff_day) == 10:
                session.execute(
                    delete(usage_models.UsageDaily).where(
                        usage_models.UsageDaily.runtime_id == runtime_id,
                        usage_models.UsageDaily.day >= cutoff_day,
                    )
                )
            else:
                session.execute(
                    delete(usage_models.UsageDaily).where(
                        usage_models.UsageDaily.runtime_id == runtime_id
                    )
                )

            buckets = result.get("buckets") or []
            if isinstance(buckets, dict):
                buckets = [buckets]
            merged: dict[tuple[str, str, str, str], dict[str, int]] = {}
            for b in buckets:
                if not isinstance(b, dict):
                    continue
                day = str(b.get("day") or "")[:10]
                if len(day) != 10:
                    continue
                key = (
                    day,
                    _clean_dim(b.get("provider"), "unknown", 120),
                    _clean_dim(b.get("model"), "unknown", 160),
                    _clean_dim(b.get("agent"), "unknown", 120),
                )
                acc = merged.get(key)
                if acc is None:
                    acc = {
                        "requests": 0,
                        "ok_requests": 0,
                        "error_requests": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cache_read_tokens": 0,
                        "cache_write_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_ms": 0,
                        "latency_count": 0,
                        "total_ttft_ms": 0,
                        "ttft_count": 0,
                    }
                    merged[key] = acc
                for field in acc:
                    acc[field] += _nonneg_int(b.get(field))

            for (day, provider, model, agent), acc in merged.items():
                session.add(
                    usage_models.UsageDaily(
                        runtime_id=runtime_id,
                        day=day,
                        provider=provider,
                        model=model,
                        agent=agent,
                        requests=acc["requests"],
                        ok_requests=acc["ok_requests"],
                        error_requests=acc["error_requests"],
                        input_tokens=acc["input_tokens"],
                        output_tokens=acc["output_tokens"],
                        cache_read_tokens=acc["cache_read_tokens"],
                        cache_write_tokens=acc["cache_write_tokens"],
                        reasoning_tokens=acc["reasoning_tokens"],
                        total_ms=acc["total_ms"],
                        latency_count=acc["latency_count"],
                        total_ttft_ms=acc["total_ttft_ms"],
                        ttft_count=acc["ttft_count"],
                        updated_at=now,
                    )
                )
        elif status == "missing":
            state.source_path = None
            state.records_scanned = 0
            state.last_error = None

        return {
            "runtime_id": runtime_id,
            "status": status,
            "records_scanned": state.records_scanned,
            "buckets": len(result.get("buckets") or []) if isinstance(result.get("buckets"), list) else 0,
            "computer_id": state.computer_id,
            "last_record_at": state.last_record_at,
            "error": error_msg,
        }


_DEFAULT_COLLECT_RUNTIME = _collect_runtime_usage
_DEFAULT_PERSIST_RUNTIME = _persist_runtime_usage


async def sync_usage(
    *,
    runtime_ids: list[str] | None = None,
    days: int = DEFAULT_SYNC_DAYS,
    include_disabled: bool = False,
) -> dict[str, Any]:
    """Collect Magpie + native agent usage from all enabled (or selected) runtimes."""
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    tz_min = local_tz_offset_minutes()
    collect_runtime = _resolve_facade_hook(
        "_collect_runtime_usage", _collect_runtime_usage, _DEFAULT_COLLECT_RUNTIME
    )
    persist_runtime = _resolve_facade_hook(
        "_persist_runtime_usage", _persist_runtime_usage, _DEFAULT_PERSIST_RUNTIME
    )

    async with _get_sync_lock():
        with session_scope() as session:
            q = select(models.Runtime).options(joinedload(models.Runtime.host))
            if runtime_ids:
                q = q.where(models.Runtime.id.in_(runtime_ids))
            elif not include_disabled:
                q = q.join(models.Host).where(
                    models.Runtime.enabled.is_(True),
                    models.Host.enabled.is_(True),
                )
            runtimes = list(session.scalars(q).unique().all())
            for rt in runtimes:
                session.expunge(rt)

        semaphore = asyncio.Semaphore(SYNC_CONCURRENCY)

        async def _sync_one(rt: models.Runtime) -> dict[str, Any]:
            async with semaphore:
                try:
                    res = await collect_runtime(rt, days_clamped, tz_min)
                    persisted = await asyncio.to_thread(
                        persist_runtime, rt.id, res, days_clamped
                    )
                except Exception as exc:  # Per-runtime isolation boundary for fleet gather
                    logger.debug("Usage sync failed for runtime %s: %s", rt.id, exc)
                    err = sanitize_text(str(exc))[:300]
                    persisted = await asyncio.to_thread(
                        persist_runtime,
                        rt.id,
                        {"status": "error", "error": err},
                        days_clamped,
                    )
                persisted["host"] = rt.host.name if rt.host else rt.id
                persisted["runtime_key"] = rt.key
                return persisted

        results = list(await asyncio.gather(*(_sync_one(rt) for rt in runtimes)))
        results.sort(key=lambda item: (item["host"], item["runtime_key"]))

        ok_count = sum(1 for r in results if r["status"] == "ok")
        missing_count = sum(1 for r in results if r["status"] == "missing")
        error_count = sum(1 for r in results if r["status"] == "error")

        return {
            "ok": True,
            "days": days_clamped,
            "tz_offset_minutes": tz_min,
            "total_runtimes": len(results),
            "synced": ok_count,
            "missing": missing_count,
            "errors": error_count,
            "results": results,
            "synced_at": models.iso_utc(models.utcnow()),
        }
