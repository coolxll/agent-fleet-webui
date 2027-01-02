"""Installation inspection, upgrade execution, and operation audit log routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from agent_fleet import models
from agent_fleet.api._shared import _inst_detail, _iso, _visible
from agent_fleet.db import session_scope

router = APIRouter()


@router.get("/installations")
def list_installations(
    runtime_id: str = Query(None),
    agent_id: str = Query(None),
    detected_only: bool = Query(False),
    include_disabled_hosts: bool = Query(False),
):
    with session_scope() as s:
        if not include_disabled_hosts and not runtime_id:
            visible = [r.id for r in _visible(s, include_disabled=False)]
            q = select(models.AgentInstallation).where(
                models.AgentInstallation.runtime_id.in_(visible)
            )
        else:
            q = select(models.AgentInstallation)
        if runtime_id:
            q = q.where(models.AgentInstallation.runtime_id == runtime_id)
        if agent_id:
            q = q.where(models.AgentInstallation.agent_id == agent_id)
        if detected_only:
            q = q.where(models.AgentInstallation.detected.is_(True))
        rows = s.execute(q).scalars().all()
        out = []
        for i in rows:
            item = _inst_detail(i, include_config=False)
            rt = s.get(models.Runtime, i.runtime_id)
            item["runtime"] = {
                "id": i.runtime_id,
                "key": rt.key if rt else None,
                "kind": rt.kind if rt else None,
                "host": rt.host.name if rt and rt.host else None,
                "collect_user": rt.collect_user if rt else None,
            }
            out.append(item)
        return {"installations": out}


@router.get("/installations/{inst_id}")
def get_installation(inst_id: str):
    with session_scope() as s:
        inst = s.get(models.AgentInstallation, inst_id)
        if inst is None:
            raise HTTPException(404, "installation not found")
        item = _inst_detail(inst)
        rt = s.get(models.Runtime, inst.runtime_id)
        item["runtime"] = {
            "id": inst.runtime_id,
            "key": rt.key if rt else None,
            "kind": rt.kind if rt else None,
            "label": rt.label if rt else None,
            "host": rt.host.name if rt and rt.host else None,
            "collect_user": rt.collect_user if rt else None,
            "os_name": rt.os_name if rt else None,
            "last_success_at": _iso(rt.last_success_at) if rt else None,
            "reachable": rt.reachable if rt else None,
        }
        return item


@router.post("/installations/{inst_id}/upgrade")
async def upgrade_installation_route(inst_id: str, wait: bool = Query(False)):
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import (
        start_upgrade_task,
        upgrade_agent_installation,
    )

    target_id = inst_id
    target_name = None
    agent_id = "unknown"
    with session_scope() as s:
        inst = s.get(models.AgentInstallation, inst_id)
        if inst:
            agent_id = inst.agent_id
            host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
            target_name = f"{host_label}:{agent_id}"
            target_id = inst.runtime_id or inst_id

    op = operation_service.record_operation(
        operation_type="agent_upgrade",
        target_type="runtime",
        target_id=target_id,
        target_name=target_name,
        status="running" if not wait else "accepted",
        details={"installation_id": inst_id, "agent": agent_id, "wait": wait},
    )

    try:
        if wait:
            res = await upgrade_agent_installation(inst_id)
            if res.get("ok"):
                operation_service.update_operation_status(
                    op["id"],
                    status="succeeded",
                    verification_evidence={
                        "scan_refreshed": res.get("scan_refreshed"),
                        "new_version": res.get("new_version"),
                        "exit_code": res.get("exit_code"),
                    },
                    details=res,
                )
            else:
                operation_service.update_operation_status(
                    op["id"],
                    status="failed",
                    error=res.get("error") or res.get("stderr") or "Upgrade failed",
                    details=res,
                )
            return res

        task = start_upgrade_task(inst_id, operation_id=op["id"])
        operation_service.update_operation_status(
            op["id"],
            status="running",
            details={"task_id": task.get("task_id"), "installation_id": inst_id},
        )
        return task
    except ValueError as exc:
        operation_service.update_operation_status(op["id"], status="failed", error=str(exc))
        raise HTTPException(400, str(exc))
    except Exception as exc:
        operation_service.update_operation_status(op["id"], status="failed", error=str(exc))
        raise HTTPException(500, f"Upgrade execution error: {exc}")


@router.post("/runtimes/{runtime_id}/agents/{agent_id}/upgrade")
async def upgrade_runtime_agent_route(
    runtime_id: str, agent_id: str, wait: bool = Query(False)
):
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import (
        start_upgrade_task,
        upgrade_agent_installation,
    )

    with session_scope() as s:
        inst = s.execute(
            select(models.AgentInstallation).where(
                models.AgentInstallation.runtime_id == runtime_id,
                models.AgentInstallation.agent_id == agent_id,
            )
        ).scalar_one_or_none()
        if not inst:
            raise HTTPException(
                404, f"No installation of {agent_id} found on runtime {runtime_id}"
            )
        inst_id = inst.id
        host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
        target_name = f"{host_label}:{agent_id}"

    op = operation_service.record_operation(
        operation_type="agent_upgrade",
        target_type="runtime",
        target_id=runtime_id,
        target_name=target_name,
        status="running" if not wait else "accepted",
        details={"installation_id": inst_id, "agent": agent_id, "wait": wait},
    )

    try:
        if wait:
            res = await upgrade_agent_installation(inst_id)
            if res.get("ok"):
                operation_service.update_operation_status(
                    op["id"],
                    status="succeeded",
                    verification_evidence={
                        "scan_refreshed": res.get("scan_refreshed"),
                        "new_version": res.get("new_version"),
                        "exit_code": res.get("exit_code"),
                    },
                    details=res,
                )
            else:
                operation_service.update_operation_status(
                    op["id"],
                    status="failed",
                    error=res.get("error") or res.get("stderr") or "Upgrade failed",
                    details=res,
                )
            return res

        task = start_upgrade_task(inst_id, operation_id=op["id"])
        operation_service.update_operation_status(
            op["id"],
            status="running",
            details={"task_id": task.get("task_id"), "installation_id": inst_id},
        )
        return task
    except ValueError as exc:
        operation_service.update_operation_status(op["id"], status="failed", error=str(exc))
        raise HTTPException(400, str(exc))
    except Exception as exc:
        operation_service.update_operation_status(op["id"], status="failed", error=str(exc))
        raise HTTPException(500, f"Upgrade execution error: {exc}")


@router.get("/upgrades/{task_id}")
def get_upgrade_task_route(task_id: str):
    from agent_fleet.services.action_service import get_upgrade_task

    task = get_upgrade_task(task_id)
    if not task:
        raise HTTPException(404, "Upgrade task not found")
    return task


@router.get("/installations/{inst_id}/upgrade/active")
def get_active_upgrade_route(inst_id: str):
    from agent_fleet.services.action_service import get_active_task_for_installation

    return {"active_task": get_active_task_for_installation(inst_id)}


@router.get("/upgrades")
def list_upgrades_route(limit: int = Query(30)):
    from agent_fleet.services.action_service import list_upgrade_tasks

    return {"tasks": list_upgrade_tasks(limit)}


class BatchUpgradeRequest(BaseModel):
    installation_ids: list[str]


@router.post("/upgrades/batch")
async def batch_upgrade_route(payload: BatchUpgradeRequest):
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import start_batch_upgrade

    op_map: dict[str, str] = {}
    with session_scope() as s:
        for inst_id in payload.installation_ids:
            inst = s.get(models.AgentInstallation, inst_id)
            if inst:
                agent_id = inst.agent_id
                host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
                op = operation_service.record_operation(
                    operation_type="agent_upgrade",
                    target_type="runtime",
                    target_id=inst.runtime_id or inst_id,
                    target_name=f"{host_label}:{agent_id}",
                    status="running",
                    details={"installation_id": inst_id, "agent": agent_id, "batch": True},
                )
                op_map[inst_id] = op["id"]

    tasks = start_batch_upgrade(payload.installation_ids, operation_ids=op_map)
    for t in tasks:
        inst_id = t.get("installation_id")
        op_id = op_map.get(inst_id)
        if op_id and t.get("status") == "running":
            operation_service.update_operation_status(
                op_id,
                status="running",
                details={"task_id": t.get("task_id"), "installation_id": inst_id, "batch": True},
            )
    return {"tasks": tasks, "queued": len(tasks)}


@router.post("/machines/{host_id}/upgrade-all")
async def upgrade_machine_all_route(host_id: str):
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import find_outdated_installations, start_batch_upgrade

    outdated_ids = find_outdated_installations(host_id=host_id)
    op_map: dict[str, str] = {}
    with session_scope() as s:
        for inst_id in outdated_ids:
            inst = s.get(models.AgentInstallation, inst_id)
            if inst:
                agent_id = inst.agent_id
                host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
                op = operation_service.record_operation(
                    operation_type="agent_upgrade",
                    target_type="runtime",
                    target_id=inst.runtime_id or inst_id,
                    target_name=f"{host_label}:{agent_id}",
                    status="running",
                    details={"installation_id": inst_id, "host_id": host_id},
                )
                op_map[inst_id] = op["id"]

    tasks = start_batch_upgrade(outdated_ids, operation_ids=op_map)
    for t in tasks:
        inst_id = t.get("installation_id")
        op_id = op_map.get(inst_id)
        if op_id and t.get("status") == "running":
            operation_service.update_operation_status(
                op_id,
                status="running",
                details={"task_id": t.get("task_id"), "installation_id": inst_id, "host_id": host_id},
            )
    return {"tasks": tasks, "queued": len(tasks), "host_id": host_id}


@router.post("/agents/{agent_id}/upgrade-all")
async def upgrade_agent_all_route(agent_id: str):
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import find_outdated_installations, start_batch_upgrade

    outdated_ids = find_outdated_installations(agent_id=agent_id)
    op_map: dict[str, str] = {}
    with session_scope() as s:
        for inst_id in outdated_ids:
            inst = s.get(models.AgentInstallation, inst_id)
            if inst:
                agent_id_val = inst.agent_id
                host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
                op = operation_service.record_operation(
                    operation_type="agent_upgrade",
                    target_type="runtime",
                    target_id=inst.runtime_id or inst_id,
                    target_name=f"{host_label}:{agent_id_val}",
                    status="running",
                    details={"installation_id": inst_id, "agent_id": agent_id},
                )
                op_map[inst_id] = op["id"]

    tasks = start_batch_upgrade(outdated_ids, operation_ids=op_map)
    for t in tasks:
        inst_id = t.get("installation_id")
        op_id = op_map.get(inst_id)
        if op_id and t.get("status") == "running":
            operation_service.update_operation_status(
                op_id,
                status="running",
                details={"task_id": t.get("task_id"), "installation_id": inst_id, "agent_id": agent_id},
            )
    return {"tasks": tasks, "queued": len(tasks), "agent_id": agent_id}


@router.post("/fleet/upgrade-all")
async def upgrade_fleet_all_route():
    from agent_fleet.services import operation_service
    from agent_fleet.services.action_service import find_outdated_installations, start_batch_upgrade

    outdated_ids = find_outdated_installations()
    op_map: dict[str, str] = {}
    with session_scope() as s:
        for inst_id in outdated_ids:
            inst = s.get(models.AgentInstallation, inst_id)
            if inst:
                agent_id = inst.agent_id
                host_label = inst.runtime.host.name if inst.runtime and inst.runtime.host else "local"
                op = operation_service.record_operation(
                    operation_type="agent_upgrade",
                    target_type="runtime",
                    target_id=inst.runtime_id or inst_id,
                    target_name=f"{host_label}:{agent_id}",
                    status="running",
                    details={"installation_id": inst_id, "fleet_wide": True},
                )
                op_map[inst_id] = op["id"]

    tasks = start_batch_upgrade(outdated_ids, operation_ids=op_map)
    for t in tasks:
        inst_id = t.get("installation_id")
        op_id = op_map.get(inst_id)
        if op_id and t.get("status") == "running":
            operation_service.update_operation_status(
                op_id,
                status="running",
                details={"task_id": t.get("task_id"), "installation_id": inst_id, "fleet_wide": True},
            )
    return {"tasks": tasks, "queued": len(tasks)}


@router.get("/operations")
def list_operations_route(
    limit: int = Query(50, ge=1, le=500),
    target_type: str | None = Query(None),
    target_id: str | None = Query(None),
    status: str | None = Query(None),
    operation_type: str | None = Query(None),
):
    from agent_fleet.services import operation_service

    ops = operation_service.list_operations(
        limit=limit,
        target_type=target_type,
        target_id=target_id,
        status=status,
        operation_type=operation_type,
    )
    return {"operations": ops, "total": len(ops)}


@router.get("/operations/{op_id}")
def get_operation_route(op_id: str):
    from agent_fleet.services import operation_service

    op = operation_service.get_operation(op_id)
    if not op:
        raise HTTPException(404, f"Operation '{op_id}' not found")
    return {"operation": op}
