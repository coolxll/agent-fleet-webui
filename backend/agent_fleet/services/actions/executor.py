"""Upgrade concurrency locks, in-memory task queue, post-scan refresh, and audit writeback."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from agent_fleet import models
from agent_fleet.adapters.sanitize import sanitize_text
from agent_fleet.db import session_scope
from agent_fleet.services.actions._hooks import logger, resolve_facade_attr
from agent_fleet.services.actions.commands import UPGRADE_RULES
from agent_fleet.services.persist import persist_result
from agent_fleet.services.scanner import scan_runtime, to_ref

_host_locks: dict[str, asyncio.Lock] = {}
_tasks: dict[str, dict[str, Any]] = {}
_background_tasks: set[asyncio.Task] = set()


def _get_lock(runtime_id: str) -> asyncio.Lock:
    locks = resolve_facade_attr("_host_locks", _host_locks)
    if runtime_id not in locks:
        locks[runtime_id] = asyncio.Lock()
    return locks[runtime_id]


def get_upgrade_task(task_id: str) -> dict[str, Any] | None:
    tasks = resolve_facade_attr("_tasks", _tasks)
    return tasks.get(task_id)


def get_active_task_for_installation(inst_id: str) -> dict[str, Any] | None:
    tasks = resolve_facade_attr("_tasks", _tasks)
    # First check running tasks
    for t in tasks.values():
        if t.get("installation_id") == inst_id and t.get("status") == "running":
            return t
    # Fallback: check tasks finished in the last 60 seconds
    now = time.time()
    for t in sorted(tasks.values(), key=lambda x: x.get("started_at", 0), reverse=True):
        if t.get("installation_id") == inst_id and (now - t.get("finished_at", 0) < 60):
            return t
    return None


def list_upgrade_tasks(limit: int = 30) -> list[dict[str, Any]]:
    tasks = resolve_facade_attr("_tasks", _tasks)
    return sorted(tasks.values(), key=lambda x: x.get("started_at", 0), reverse=True)[:limit]


def _load_installation_target(inst_id: str) -> dict[str, Any]:
    """Load installation metadata from DB and verify whitelist eligibility."""
    scope = resolve_facade_attr("session_scope", session_scope)
    ref_fn = resolve_facade_attr("to_ref", to_ref)
    rules = resolve_facade_attr("UPGRADE_RULES", UPGRADE_RULES)

    with scope() as s:
        inst = s.get(models.AgentInstallation, inst_id)
        if not inst:
            raise ValueError(f"Installation '{inst_id}' not found")
        rt = inst.runtime
        if not rt:
            raise ValueError(f"Runtime for installation '{inst_id}' not found")

        cfg = getattr(inst, "config", None)
        channel = (
            cfg.settings.get("channel") or cfg.settings.get("autoUpdatesChannel")
            if cfg and isinstance(cfg.settings, dict)
            else None
        )
        runtime_id = rt.id
        agent_id = inst.agent_id
        old_version = inst.version
        rt_ref = ref_fn(rt)
        platform = "windows" if rt.transport == "windows" else "posix"
        host_name = rt.host.name if rt.host else rt.ssh_alias or "local"

    if agent_id not in rules:
        raise ValueError(f"Agent '{agent_id}' is not in the allowed upgrade whitelist")

    return {
        "channel": channel,
        "runtime_id": runtime_id,
        "agent_id": agent_id,
        "old_version": old_version,
        "rt_ref": rt_ref,
        "platform": platform,
        "host_name": host_name,
    }


async def _refresh_after_upgrade(
    rt_ref: Any,
    runtime_id: str,
    inst_id: str,
    old_version: str | None,
    res: Any,
    settings: Any,
) -> tuple[str | None, bool]:
    """Re-scan runtime and persist updated version after a successful upgrade."""
    new_version = old_version
    scan_ok = False
    if not res.ok:
        return new_version, scan_ok

    scan_fn = resolve_facade_attr("scan_runtime", scan_runtime)
    persist_fn = resolve_facade_attr("persist_result", persist_result)
    scope = resolve_facade_attr("session_scope", session_scope)

    try:
        scan_res = await scan_fn(rt_ref, settings)
        persist_fn(runtime_id, scan_res, None, settings)
        scan_ok = scan_res.ok

        with scope() as s:
            updated_inst = s.get(models.AgentInstallation, inst_id)
            if updated_inst:
                new_version = updated_inst.version
    except Exception as scan_err:
        # Intentional isolation boundary: post-upgrade scan failure must not
        # overturn an already-succeeded remote upgrade.
        safe_err = sanitize_text(str(scan_err))
        logger.warning("Post-upgrade scan failed for runtime %s: %s", runtime_id, safe_err)
        res.stderr = (res.stderr or "") + f"\n[Post-upgrade scan warning: {safe_err}]"

    return new_version, scan_ok


def _writeback_operation_status(
    entry: dict[str, Any],
    status: str,
    error: str | None = None,
    details: dict[str, Any] | None = None,
    verification_evidence: Any = None,
) -> None:
    """Write back final outcome to OperationLog if tracked by an operation ID."""
    op_id = entry.get("operation_id")
    if not op_id:
        # Fallback: look for an active agent_upgrade operation for this installation or task
        try:
            from agent_fleet.services import operation_service

            runtime_id = entry.get("runtime_id")
            inst_id = entry.get("installation_id")
            task_id = entry.get("task_id")
            ops = operation_service.list_operations(
                operation_type="agent_upgrade",
                target_id=runtime_id,
                limit=10,
            )
            for o in ops:
                if o.get("status") in ("accepted", "running"):
                    o_details = o.get("details") or {}
                    if (
                        o_details.get("installation_id") == inst_id
                        or o_details.get("task_id") == task_id
                    ):
                        op_id = o.get("id")
                        entry["operation_id"] = op_id
                        break
        except (SQLAlchemyError, RuntimeError, ValueError, KeyError, TypeError) as lookup_err:
            logger.debug(
                "Failed looking up operation for task %s: %s",
                entry.get("task_id"),
                sanitize_text(str(lookup_err)),
            )

    if not op_id:
        return

    try:
        from agent_fleet.services import operation_service

        operation_service.update_operation_status(
            op_id=op_id,
            status=status,
            error=error,
            details=details,
            verification_evidence=verification_evidence,
        )
    except (SQLAlchemyError, RuntimeError, ValueError, KeyError, TypeError) as err:
        logger.warning(
            "Failed to write back operation %s terminal status: %s",
            op_id,
            sanitize_text(str(err)),
        )
