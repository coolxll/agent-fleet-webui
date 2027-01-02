"""Inventory YAML management and SQLite-backed host/runner CRUD routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent_fleet.api._shared import get_settings
from agent_fleet.inventory.loader import validate_inventory_yaml
from agent_fleet.services import sqlite_inventory, ssh_key_service
from agent_fleet.services.inventory_sync import add_local_runtime, sync_inventory
from agent_fleet.settings import ROOT

router = APIRouter()


class InventoryContentPayload(BaseModel):
    content: str


@router.post("/inventory/sync")
def inventory_sync():
    settings = get_settings()
    result = sync_inventory(settings)
    if settings.include_local_runtime:
        add_local_runtime(settings)
    return {"ok": True, **result}


@router.get("/inventory/raw")
def get_inventory_raw():
    settings = get_settings()
    path = settings.primary_inventory_path
    exists = path.is_file()
    content = path.read_text(encoding="utf-8", errors="replace") if exists else ""
    example_path = ROOT / "examples" / "inventory.yaml"
    example_content = (
        example_path.read_text(encoding="utf-8", errors="replace") if example_path.is_file() else ""
    )
    rel_path = str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)
    return {
        "ok": True,
        "exists": exists,
        "path": rel_path,
        "content": content,
        "example_content": example_content,
    }


@router.post("/inventory/validate")
def validate_inventory_route(payload: InventoryContentPayload):
    valid, error, summary = validate_inventory_yaml(payload.content)
    return {
        "ok": True,
        "valid": valid,
        "error": error,
        "summary": summary,
    }


@router.post("/inventory/raw")
def save_inventory_raw(payload: InventoryContentPayload):
    settings = get_settings()
    valid, error, summary = validate_inventory_yaml(payload.content)
    if not valid:
        raise HTTPException(status_code=400, detail=f"配置校验未通过: {error}")

    target_path = settings.primary_inventory_path
    # Security: check that target_path is either inside project ROOT or declared in settings.inventory_paths
    if target_path.suffix.lower() not in (".yaml", ".yml"):
        raise HTTPException(status_code=403, detail="仅允许写入 .yaml 或 .yml 配置文件")

    is_allowed = False
    try:
        resolved_target = target_path.resolve()
        resolved_root = ROOT.resolve()
        if resolved_target.is_relative_to(resolved_root):
            is_allowed = True
    except (ValueError, Exception):
        pass

    # Also allow if explicitly declared in settings.inventory_paths (e.g. testing or custom location)
    if not is_allowed:
        for p in settings.inventory_paths:
            try:
                if Path(p).resolve() == target_path.resolve():
                    is_allowed = True
                    break
            except Exception:
                pass

    if not is_allowed:
        raise HTTPException(
            status_code=403,
            detail="非法写入路径：目标文件必须位于项目目录内或显式配置于 inventory_paths",
        )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(payload.content, encoding="utf-8")
    sync_result = sync_inventory(settings)
    if settings.include_local_runtime:
        add_local_runtime(settings)

    rel_path = str(target_path.relative_to(ROOT) if target_path.is_relative_to(ROOT) else target_path)
    return {
        "ok": True,
        "path": rel_path,
        "summary": summary,
        "sync_result": sync_result,
    }


class HostCreatePayload(BaseModel):
    name: str
    hostname: str | None = None
    description: str | None = ""
    group: str | None = ""
    tags: dict | None = None
    ssh_host: str | None = None
    ssh_port: int | None = 22
    ssh_user: str | None = None
    proxy: str | None = ""
    runner_enabled: bool = False
    runner_max_concurrency: int = 2
    runner_labels: list[str] | None = None
    target_repos: list[str] | None = None
    enabled: bool = True


class HostUpdatePayload(BaseModel):
    hostname: str | None = None
    description: str | None = None
    group: str | None = None
    tags: dict | None = None
    ssh_host: str | None = None
    ssh_port: int | None = None
    ssh_user: str | None = None
    proxy: str | None = None
    runner_enabled: bool | None = None
    runner_max_concurrency: int | None = None
    runner_labels: list[str] | None = None
    target_repos: list[str] | None = None
    enabled: bool | None = None


@router.get("/inventory/hosts")
def list_inventory_hosts():
    # 保证数据已无损入库
    sqlite_inventory.seed_from_legacy_files_if_needed()
    hosts = sqlite_inventory.list_hosts()
    return {"ok": True, "hosts": hosts, "total": len(hosts)}


@router.get("/inventory/hosts/{id_or_name}")
def get_inventory_host(id_or_name: str):
    h = sqlite_inventory.get_host(id_or_name)
    if not h:
        raise HTTPException(404, f"Host not found: {id_or_name}")
    return {"ok": True, "host": h}


@router.post("/inventory/hosts")
def create_inventory_host(payload: HostCreatePayload):
    try:
        data = sqlite_inventory.create_host(payload.model_dump())
        return {"ok": True, "host": data}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.put("/inventory/hosts/{id_or_name}")
def update_inventory_host(id_or_name: str, payload: HostUpdatePayload):
    try:
        updated = sqlite_inventory.update_host(
            id_or_name, payload.model_dump(exclude_unset=True)
        )
        return {"ok": True, "host": updated}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.delete("/inventory/hosts/{id_or_name}")
def delete_inventory_host(id_or_name: str):
    success = sqlite_inventory.delete_host(id_or_name)
    if not success:
        raise HTTPException(404, f"Host not found: {id_or_name}")
    return {"ok": True, "deleted": True}


@router.get("/inventory/controller-ssh-key")
def get_controller_ssh_key():
    return ssh_key_service.get_controller_public_key()


@router.post("/inventory/hosts/{id_or_name}/test-ssh")
def test_host_ssh(id_or_name: str):
    from agent_fleet.services import operation_service

    op = operation_service.record_operation(
        operation_type="ssh_test",
        target_type="host",
        target_id=id_or_name,
        target_name=id_or_name,
        status="running",
    )
    res = sqlite_inventory.test_ssh_connectivity(id_or_name)
    if isinstance(res, dict) and not res.get("ok"):
        raw_error = res.get("error")
        diag = ssh_key_service.diagnose_ssh_failure(raw_error)
        res["suggestion"] = diag["suggestion"]
        if "category" in diag:
            res["failure_category"] = diag["category"]
        operation_service.update_operation_status(
            op["id"],
            status="failed",
            error=str(raw_error),
            details=res,
        )
    else:
        operation_service.update_operation_status(
            op["id"],
            status="succeeded",
            verification_evidence={"verified": True, "res": res if isinstance(res, dict) else {}},
            details=res if isinstance(res, dict) else {},
        )
    return res


@router.get("/inventory/export-yaml")
def export_inventory_yaml_route():
    yaml_text = sqlite_inventory.export_as_yaml()
    return {"ok": True, "content": yaml_text}


@router.post("/inventory/seed")
def seed_inventory_route():
    result = sqlite_inventory.seed_from_legacy_files_if_needed(force=True)
    return {"ok": True, "migration": result}
