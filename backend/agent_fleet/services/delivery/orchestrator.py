"""Task locking, evidence persistence, repo path resolution, and delivery entrypoint."""

from __future__ import annotations

import json
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from agent_fleet.db import session_scope
from agent_fleet.models import iso_utc, utcnow
from agent_fleet.task_models import FleetTask, TaskStage

from . import git_ops, local_ff, pr_flow
from .models import DeliveryError, DeliveryRequest, _sanitize_error_message

_DELIVERY_LOCK = threading.Lock()
_ORIGINAL_DELIVER_LOCAL_FF = local_ff._deliver_local_ff
_ORIGINAL_DELIVER_PR = pr_flow._deliver_pr


def _resolve_effective_repo_path(req: DeliveryRequest, task_project_path: str | None) -> str | None:
    """Resolve local repo path without forcing local filesystem lookup for remote PR tasks."""
    if req.repo_path:
        return req.repo_path
    if req.mode == "local_ff":
        return task_project_path
    # In pr_* mode, only fall back to task.project_path when github_repo was not explicitly provided.
    if not req.github_repo:
        return task_project_path
    return None


def _load_task_context(task_id: str) -> dict[str, Any]:
    with session_scope() as db:
        task = db.get(FleetTask, task_id)
        if task is None:
            raise DeliveryError("Task not found", code="not_found", status=404, details={"task_id": task_id})
        active_stage = db.scalar(
            select(TaskStage).where(TaskStage.task_id == task_id, TaskStage.active_task_id.is_not(None))
        )
        if active_stage is not None:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "active_stage_id": active_stage.id},
            )
        return {
            "id": task.id,
            "project_path": (task.project_path or "").strip() or None,
            "status": task.status,
        }


def _acquire_task_delivery_stage(
    task_id: str,
    *,
    req: DeliveryRequest,
    started_at,
) -> tuple[str | None, str]:
    """Atomically claim TaskStage.active_task_id (SQLite UNIQUE) before non-dry-run delivery."""
    with session_scope() as db:
        task = db.get(FleetTask, task_id)
        if task is None:
            raise DeliveryError("Task not found", code="not_found", status=404, details={"task_id": task_id})
        task_project_path = (task.project_path or "").strip() or None
        resolved_repo_path = _resolve_effective_repo_path(req, task_project_path)
        if req.mode == "local_ff" and not resolved_repo_path:
            raise DeliveryError(
                "repo_path is required for local_ff delivery (or link a task with project_path)",
                code="invalid_arguments",
                status=400,
            )
        existing_active = db.scalar(
            select(TaskStage).where(TaskStage.task_id == task_id, TaskStage.active_task_id.is_not(None))
        )
        if existing_active is not None:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "active_stage_id": existing_active.id},
            )
        stage = TaskStage(
            task_id=task.id,
            active_task_id=task.id,
            host_name=req.remote_host or "local",
            agent_id="delivery",
            project_path=resolved_repo_path or task.project_path or "",
            kind="delivery",
            status="running",
            started_at=started_at,
            prompt=f"deliver:{req.mode}:{req.expected_sha[:12]}",
            output="",
            error=None,
            created_at=started_at,
            updated_at=started_at,
        )
        db.add(stage)
        try:
            db.flush()
        except IntegrityError as exc:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id},
            ) from exc
        return resolved_repo_path, stage.id


def _finalize_task_delivery(
    task_id: str,
    stage_id: str,
    *,
    req: DeliveryRequest,
    resolved_repo_path: str | None,
    result: dict[str, Any] | None = None,
    error: DeliveryError | None = None,
) -> dict[str, Any] | None:
    now = utcnow()
    if error is None and result is not None:
        evidence = {
            "mode": result["mode"],
            "status": "delivered",
            "expected_sha": result["expected_sha"],
            "merged_sha": result.get("merged_sha"),
            "pr_number": result.get("pr_number"),
            "github_repo": result.get("github_repo"),
            "branch": result.get("branch"),
            "target_branch": result.get("target_branch"),
            "remote_host": result.get("remote_host"),
            "failure_kind": None,
            "error": None,
            "branch_deleted": bool(result.get("branch_deleted", False)),
            "already_merged": bool(result.get("already_merged", False)),
            "delivered_at": result.get("delivered_at"),
            "recorded_at": iso_utc(now),
        }
        stage_status = "completed"
        stage_error = None
        mark_done = True
    else:
        assert error is not None
        details = error.details
        evidence = {
            "mode": req.mode,
            "status": "merged_cleanup_pending" if details.get("merged") else "failed",
            "expected_sha": req.expected_sha,
            "merged_sha": details.get("merged_sha"),
            "pr_number": details.get("pr_number", req.pr_number),
            "github_repo": details.get("github_repo", req.github_repo),
            "branch": details.get("branch", req.branch),
            "target_branch": details.get("target_branch", req.target_branch),
            "remote_host": req.remote_host,
            "failure_kind": error.failure_kind,
            "error": error.message,
            "branch_deleted": bool(details.get("branch_deleted", False)),
            "already_merged": bool(details.get("already_merged", False)),
            "delivered_at": details.get("delivered_at"),
            "recorded_at": iso_utc(now),
        }
        stage_status = "failed"
        stage_error = error.message
        mark_done = False

    with session_scope() as db:
        stage = db.get(TaskStage, stage_id)
        task = db.get(FleetTask, task_id)
        if stage is None or task is None:
            return None
        held_lock = stage.active_task_id == task_id
        stage.active_task_id = None
        stage.status = stage_status
        stage.project_path = resolved_repo_path or task.project_path or ""
        stage.output = json.dumps(evidence, ensure_ascii=False)
        stage.error = stage_error
        stage.updated_at = now
        if mark_done and not held_lock:
            raise DeliveryError(
                "Delivery stage lost active task ownership before finalizing",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "stage_id": stage_id},
            )
        task.delivery_evidence = evidence
        task.updated_at = now
        if mark_done:
            task.status = "done"
        db.flush()
        return {
            "task_id": task.id,
            "task_status": task.status,
            "stage_id": stage.id,
            "evidence": evidence,
        }


def _release_delivery_stage_on_unexpected_error(task_id: str, stage_id: str, exc: BaseException) -> None:
    """Guarantee active_task_id is never leaked if an unexpected exception interrupts delivery."""
    now = utcnow()
    safe_err = _sanitize_error_message(str(exc) or exc.__class__.__name__)
    with session_scope() as db:
        stage = db.get(TaskStage, stage_id)
        if stage is None:
            return
        if stage.active_task_id == task_id:
            stage.active_task_id = None
        stage.status = "failed"
        stage.error = safe_err
        stage.updated_at = now
        db.flush()


def deliver(payload: DeliveryRequest | dict[str, Any]) -> dict[str, Any]:
    """Execute a SHA-locked delivery or read-only dry-run preflight."""
    if isinstance(payload, DeliveryRequest):
        req = payload
    else:
        try:
            req = DeliveryRequest.model_validate(payload)
        except Exception as exc:
            raise DeliveryError(str(exc), code="invalid_arguments", status=400) from exc

    started_at = utcnow()
    resolved_repo_path = req.repo_path
    stage_id: str | None = None

    if req.task_id:
        if req.dry_run:
            task_ctx = _load_task_context(req.task_id)
            resolved_repo_path = _resolve_effective_repo_path(req, task_ctx["project_path"])
        else:
            resolved_repo_path, stage_id = _acquire_task_delivery_stage(
                req.task_id, req=req, started_at=started_at
            )

    if req.mode == "local_ff" and not resolved_repo_path:
        raise DeliveryError(
            "repo_path is required for local_ff delivery (or link a task with project_path)",
            code="invalid_arguments",
            status=400,
        )

    finalized = False
    unexpected_exc: BaseException | None = None
    try:
        with _DELIVERY_LOCK:
            if req.mode == "local_ff":
                assert resolved_repo_path is not None
                deliver_local = git_ops._resolve_hook(
                    "_deliver_local_ff",
                    local_ff._deliver_local_ff,
                    _ORIGINAL_DELIVER_LOCAL_FF,
                )
                result = deliver_local(req, resolved_repo_path)
            else:
                deliver_pr = git_ops._resolve_hook(
                    "_deliver_pr",
                    pr_flow._deliver_pr,
                    _ORIGINAL_DELIVER_PR,
                )
                result = deliver_pr(req, resolved_repo_path)

        if req.task_id:
            result["task_id"] = req.task_id
            if req.dry_run:
                result["persisted"] = False
            else:
                assert stage_id is not None
                recorded = _finalize_task_delivery(
                    req.task_id,
                    stage_id,
                    req=req,
                    resolved_repo_path=result.get("repo_path") or resolved_repo_path,
                    result=result,
                )
                finalized = True
                result["persisted"] = bool(recorded)
                if recorded:
                    result["task_status"] = recorded["task_status"]
                    result["stage_id"] = recorded["stage_id"]
        else:
            result["persisted"] = False
        return result
    except DeliveryError as exc:
        if req.task_id and stage_id is not None and not finalized:
            recorded = _finalize_task_delivery(
                req.task_id,
                stage_id,
                req=req,
                resolved_repo_path=resolved_repo_path,
                error=exc,
            )
            finalized = True
            if recorded:
                exc.details["task_id"] = recorded["task_id"]
                exc.details["task_status"] = recorded["task_status"]
                exc.details["stage_id"] = recorded["stage_id"]
        raise
    except BaseException as exc:
        unexpected_exc = exc
        raise
    finally:
        if req.task_id and stage_id is not None and not finalized:
            _release_delivery_stage_on_unexpected_error(
                req.task_id,
                stage_id,
                unexpected_exc or RuntimeError("Delivery terminated unexpectedly"),
            )
