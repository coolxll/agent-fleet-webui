"""Single and batch agent upgrade execution and outdated installation discovery."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from agent_fleet import models
from agent_fleet.adapters.sanitize import sanitize_text
from agent_fleet.db import session_scope
from agent_fleet.services.actions._hooks import logger, resolve_facade_attr
from agent_fleet.services.actions.commands import UPGRADE_RULES, build_upgrade_script
from agent_fleet.services.actions.executor import (
    _background_tasks,
    _get_lock,
    _load_installation_target,
    _refresh_after_upgrade,
    _tasks,
    _writeback_operation_status,
    get_active_task_for_installation,
)
from agent_fleet.services.scanner import build_runner
from agent_fleet.settings import get_settings


async def upgrade_agent_installation(inst_id: str) -> dict[str, Any]:
    """Synchronous execution of upgrade (waits until completion)."""
    settings_fn = resolve_facade_attr("get_settings", get_settings)
    runner_fn = resolve_facade_attr("build_runner", build_runner)
    script_fn = resolve_facade_attr("build_upgrade_script", build_upgrade_script)
    settings = settings_fn()

    target = _load_installation_target(inst_id)
    runtime_id = target["runtime_id"]
    agent_id = target["agent_id"]
    old_version = target["old_version"]
    rt_ref = target["rt_ref"]
    platform = target["platform"]
    host_name = target["host_name"]
    channel = target["channel"]

    script = script_fn(agent_id, platform, channel=channel)

    lock = _get_lock(runtime_id)
    async with lock:
        runner = runner_fn(rt_ref, settings)
        start_t = time.monotonic()

        # Hard timeout for upgrade: 180 seconds
        timeout = max(180, settings.command_timeout * 3)
        res = await runner.run_script(script, timeout=timeout)
        duration_ms = int((time.monotonic() - start_t) * 1000)

        new_version, scan_ok = await _refresh_after_upgrade(
            rt_ref, runtime_id, inst_id, old_version, res, settings
        )

        return {
            "ok": res.ok,
            "exit_code": res.exit_code,
            "stdout": res.stdout,
            "stderr": res.stderr,
            "error": res.failure_reason(),
            "duration_ms": duration_ms,
            "agent": agent_id,
            "runtime_id": runtime_id,
            "installation_id": inst_id,
            "host": host_name,
            "old_version": old_version,
            "new_version": new_version,
            "scan_refreshed": scan_ok,
        }


def start_upgrade_task(inst_id: str, operation_id: str | None = None) -> dict[str, Any]:
    """Enqueue upgrade as an asynchronous background task. Returns immediately."""
    active_fn = resolve_facade_attr("get_active_task_for_installation", get_active_task_for_installation)
    active = active_fn(inst_id)
    if active and active.get("status") == "running":
        if operation_id and not active.get("operation_id"):
            active["operation_id"] = operation_id
        return active

    settings_fn = resolve_facade_attr("get_settings", get_settings)
    tasks = resolve_facade_attr("_tasks", _tasks)
    bg_tasks = resolve_facade_attr("_background_tasks", _background_tasks)
    bg_runner = resolve_facade_attr("_run_background_upgrade", _run_background_upgrade)
    writeback_fn = resolve_facade_attr("_writeback_operation_status", _writeback_operation_status)
    settings = settings_fn()

    target = _load_installation_target(inst_id)
    runtime_id = target["runtime_id"]
    agent_id = target["agent_id"]
    old_version = target["old_version"]
    rt_ref = target["rt_ref"]
    platform = target["platform"]
    host_name = target["host_name"]
    channel = target["channel"]

    task_id = models.new_id()
    task_entry: dict[str, Any] = {
        "task_id": task_id,
        "installation_id": inst_id,
        "runtime_id": runtime_id,
        "operation_id": operation_id,
        "agent": agent_id,
        "channel": channel,
        "host": host_name,
        "status": "running",
        "started_at": time.time(),
        "finished_at": None,
        "duration_ms": 0,
        "ok": None,
        "exit_code": None,
        "stdout": "",
        "stderr": "",
        "error": None,
        "old_version": old_version,
        "new_version": None,
        "scan_refreshed": False,
    }
    tasks[task_id] = task_entry

    try:
        loop = asyncio.get_running_loop()
        bg_task = loop.create_task(
            bg_runner(
                task_id,
                inst_id,
                rt_ref,
                agent_id,
                platform,
                runtime_id,
                old_version,
                settings,
                channel=channel,
            )
        )
        bg_tasks.add(bg_task)
        bg_task.add_done_callback(bg_tasks.discard)
    except RuntimeError as exc:
        err_msg = f"No active running event loop to schedule background upgrade: {exc}"
        logger.error(
            "Failed to schedule background upgrade for task %s: %s",
            task_id,
            sanitize_text(err_msg),
        )
        task_entry.update(
            {
                "status": "failed",
                "ok": False,
                "error": err_msg,
                "finished_at": time.time(),
            }
        )
        writeback_fn(
            entry=task_entry,
            status="failed",
            error=err_msg,
            details={
                "task_id": task_id,
                "installation_id": inst_id,
                "runtime_id": runtime_id,
                "agent": agent_id,
                "old_version": old_version,
            },
        )

    return task_entry


async def _run_background_upgrade(
    task_id: str,
    inst_id: str,
    rt_ref: Any,
    agent_id: str,
    platform: str,
    runtime_id: str,
    old_version: str | None,
    settings: Any,
    channel: str | None = None,
) -> None:
    tasks = resolve_facade_attr("_tasks", _tasks)
    entry = tasks.get(task_id)
    if not entry:
        return

    script_fn = resolve_facade_attr("build_upgrade_script", build_upgrade_script)
    runner_fn = resolve_facade_attr("build_runner", build_runner)
    writeback_fn = resolve_facade_attr("_writeback_operation_status", _writeback_operation_status)

    script = script_fn(agent_id, platform, channel=channel)
    lock = _get_lock(runtime_id)

    async with lock:
        runner = runner_fn(rt_ref, settings)
        start_t = time.monotonic()
        timeout = max(180, settings.command_timeout * 3)

        try:
            res = await runner.run_script(script, timeout=timeout)
        except Exception as exc:
            # Intentional FSM isolation boundary: any runner failure must
            # transition both task entry and OperationLog to terminal 'failed'.
            duration_ms = int((time.monotonic() - start_t) * 1000)
            err_msg = f"Execution error: {sanitize_text(str(exc))}"
            logger.warning("Background upgrade task %s failed: %s", task_id, err_msg)
            entry.update(
                {
                    "status": "failed",
                    "ok": False,
                    "exit_code": -1,
                    "error": err_msg,
                    "duration_ms": duration_ms,
                    "finished_at": time.time(),
                }
            )
            writeback_fn(
                entry=entry,
                status="failed",
                error=err_msg,
                details={
                    "task_id": task_id,
                    "installation_id": inst_id,
                    "runtime_id": runtime_id,
                    "agent": agent_id,
                    "old_version": old_version,
                    "duration_ms": duration_ms,
                    "exit_code": -1,
                },
            )
            return

        duration_ms = int((time.monotonic() - start_t) * 1000)
        new_version, scan_ok = await _refresh_after_upgrade(
            rt_ref, runtime_id, inst_id, old_version, res, settings
        )

        entry.update(
            {
                "status": "completed" if res.ok else "failed",
                "ok": res.ok,
                "exit_code": res.exit_code,
                "stdout": res.stdout,
                "stderr": res.stderr,
                "error": res.failure_reason(),
                "duration_ms": duration_ms,
                "new_version": new_version,
                "scan_refreshed": scan_ok,
                "finished_at": time.time(),
            }
        )

        if res.ok:
            writeback_fn(
                entry=entry,
                status="succeeded",
                verification_evidence={
                    "scan_refreshed": scan_ok,
                    "new_version": new_version,
                    "exit_code": res.exit_code,
                },
                details={
                    "task_id": task_id,
                    "installation_id": inst_id,
                    "runtime_id": runtime_id,
                    "agent": agent_id,
                    "old_version": old_version,
                    "new_version": new_version,
                    "scan_refreshed": scan_ok,
                    "duration_ms": duration_ms,
                    "exit_code": res.exit_code,
                    "stdout": res.stdout,
                    "stderr": res.stderr,
                },
            )
        else:
            writeback_fn(
                entry=entry,
                status="failed",
                error=res.failure_reason() or res.stderr or "Upgrade failed",
                details={
                    "task_id": task_id,
                    "installation_id": inst_id,
                    "runtime_id": runtime_id,
                    "agent": agent_id,
                    "old_version": old_version,
                    "duration_ms": duration_ms,
                    "exit_code": res.exit_code,
                    "stdout": res.stdout,
                    "stderr": res.stderr,
                },
            )


def find_outdated_installations(
    *,
    host_id: str | None = None,
    agent_id: str | None = None,
) -> list[str]:
    """Find installation IDs that are currently detected and behind the latest available version."""
    from agent_fleet.services.updates import effective_latest, latest_available, version_state

    scope = resolve_facade_attr("session_scope", session_scope)
    rules = resolve_facade_attr("UPGRADE_RULES", UPGRADE_RULES)

    with scope() as s:
        stmt = (
            select(models.AgentInstallation)
            .join(models.Runtime)
            .where(
                models.AgentInstallation.detected.is_(True),
                models.Runtime.enabled.is_(True),
            )
        )
        if host_id:
            stmt = stmt.where(models.Runtime.host_id == host_id)
        if agent_id:
            stmt = stmt.where(models.AgentInstallation.agent_id == agent_id)

        insts = list(s.scalars(stmt).all())

        outdated_ids: list[str] = []
        for inst in insts:
            if inst.agent_id not in rules:
                continue
            cfg = getattr(inst, "config", None)
            channel = None
            if cfg and isinstance(cfg.settings, dict):
                channel = cfg.settings.get("channel") or cfg.settings.get("autoUpdatesChannel")
            update_info = latest_available(inst.agent_id)
            effective = effective_latest(inst.version, update_info, channel=channel)
            if effective and version_state(inst.version, effective) == "behind":
                outdated_ids.append(inst.id)

        return outdated_ids


def start_batch_upgrade(
    inst_ids: list[str],
    operation_ids: dict[str, str] | list[str] | None = None,
) -> list[dict[str, Any]]:
    """Enqueue a batch of installations for background upgrade."""
    start_fn = resolve_facade_attr("start_upgrade_task", start_upgrade_task)
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, inst_id in enumerate(inst_ids):
        if not inst_id or inst_id in seen:
            continue
        seen.add(inst_id)
        op_id = None
        if isinstance(operation_ids, dict):
            op_id = operation_ids.get(inst_id)
        elif isinstance(operation_ids, (list, tuple)) and idx < len(operation_ids):
            op_id = operation_ids[idx]
        try:
            task = start_fn(inst_id, operation_id=op_id)
            tasks.append(task)
        except (ValueError, KeyError, LookupError, RuntimeError, SQLAlchemyError) as exc:
            # Skip invalid or unsupported entries without halting batch
            logger.debug(
                "Skipping invalid batch upgrade entry %s: %s",
                inst_id,
                sanitize_text(str(exc)),
            )
    return tasks
