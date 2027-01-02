"""Fleet scan execution, status, history, and schedule routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from agent_fleet import models
from agent_fleet.api._shared import _iso, get_settings
from agent_fleet.db import session_scope
from agent_fleet.services import scan_service
from agent_fleet.services.scheduler import get_schedule

router = APIRouter()


class ScanRequest(BaseModel):
    runtime_ids: list[str] = []
    all: bool = False


@router.post("/scan")
async def start_scan(req: ScanRequest):
    settings = get_settings()
    with session_scope() as s:
        if req.all or not req.runtime_ids:
            rts = s.execute(
                select(models.Runtime)
                .join(models.Host)
                .where(models.Runtime.enabled.is_(True))
                .where(models.Host.enabled.is_(True))
            ).scalars().all()
            ids = [r.id for r in rts]
        else:
            wanted = set(req.runtime_ids)
            rts = s.execute(select(models.Runtime)).scalars().all()
            ids = [r.id for r in rts if r.id in wanted]
            missing = wanted - set(ids)
            for m in missing:
                raise HTTPException(404, f"runtime not found: {m}")
    if not ids:
        raise HTTPException(400, "no enabled runtimes to scan")
    run_id = await scan_service.start_scan(ids, "manual", settings)
    return {"run_id": run_id, "total": len(ids)}


@router.get("/scan/active")
def active_scans():
    return {"runs": scan_service.active_runs()}


@router.get("/schedule")
def get_schedule_state():
    return get_schedule().status()


@router.put("/schedule")
async def update_schedule(payload: dict):
    enabled = payload.get("enabled")
    interval = payload.get("interval_seconds")
    return get_schedule().update(enabled=enabled, interval_seconds=interval)


@router.get("/scan/{run_id}")
def get_scan(run_id: str):
    with session_scope() as s:
        run = s.get(models.ScanRun, run_id)
        if run is None:
            raise HTTPException(404, "scan run not found")
        tasks = s.execute(
            select(models.ScanTask).where(models.ScanTask.run_id == run_id)
        ).scalars().all()
        live = scan_service.run_status(run_id) or {}
        interrupted = sum(1 for t in tasks if t.status == "interrupted")
        skipped = sum(1 for t in tasks if t.status == "skipped")
        out = {
            "id": run.id,
            "status": run.status,
            "triggered_by": run.triggered_by,
            "started_at": _iso(run.started_at),
            "finished_at": _iso(run.finished_at),
            "total": run.total,
            "succeeded": run.succeeded,
            "failed": run.failed,
            "skipped": skipped,
            "interrupted": interrupted,
            "error": run.error,
            "concurrency": run.concurrency,
            "live": {
                "done": live.get("done", 0),
                "ok": live.get("ok", 0),
                "failed": live.get("failed", 0),
                "interrupted": live.get(
                    "interrupted",
                    interrupted if run.status == "interrupted" else 0,
                ),
                "status": live.get(
                    "status",
                    run.status
                    if run.status in ("interrupted", "failed", "completed", "partial")
                    else None,
                ),
            },
            "tasks": [
                {
                    "id": t.id,
                    "runtime_id": t.runtime_id,
                    "status": t.status,
                    "duration_ms": t.duration_ms,
                    "agents_found": t.agents_found,
                    "error": t.error,
                    "started_at": _iso(t.started_at),
                    "finished_at": _iso(t.finished_at),
                }
                for t in tasks
            ],
        }
        return out


@router.get("/scans")
def list_scans(limit: int = Query(20)):
    with session_scope() as s:
        runs = s.execute(
            select(models.ScanRun).order_by(models.ScanRun.started_at.desc()).limit(limit)
        ).scalars().all()
        run_ids = [r.id for r in runs]
        task_stats: dict[str, dict[str, int]] = {}
        if run_ids:
            tasks = s.execute(
                select(models.ScanTask.run_id, models.ScanTask.status).where(
                    models.ScanTask.run_id.in_(run_ids)
                )
            ).all()
            for r_id, st in tasks:
                stats = task_stats.setdefault(r_id, {"interrupted": 0, "skipped": 0})
                if st in stats:
                    stats[st] += 1
        return {
            "runs": [
                {
                    "id": r.id,
                    "status": r.status,
                    "started_at": _iso(r.started_at),
                    "finished_at": _iso(r.finished_at),
                    "total": r.total,
                    "succeeded": r.succeeded,
                    "failed": r.failed,
                    "skipped": task_stats.get(r.id, {}).get("skipped", 0),
                    "interrupted": task_stats.get(r.id, {}).get("interrupted", 0),
                    "error": r.error,
                }
                for r in runs
            ]
        }
