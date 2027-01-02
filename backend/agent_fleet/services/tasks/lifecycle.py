"""Task board CRUD, session linking, handoff dispatch, cancellation, and shutdown."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from agent_fleet.db import session_scope
from agent_fleet.models import Session, iso_utc, utcnow
from agent_fleet.services.tasks._hooks import resolve_facade_attr
from agent_fleet.services.tasks.dispatch import _execute
from agent_fleet.services.tasks.handoff import _target, preview_handoff
from agent_fleet.services.tasks.models import (
    TaskError,
    _dispatch_lock,
    _jobs,
    _stages,
    _task,
    resolve_stage_session,
    stage_dict,
)
from agent_fleet.services.tasks.recovery import _compute_task_recovery_info, _release_cancelled
from agent_fleet.task_models import FleetTask, TaskStage


def task_dict(db, task):
    stages = _stages(db, task.id)
    return {
        key: getattr(task, key) for key in ("id", "title", "goal", "status", "project_path", "delivery_evidence")
    } | {
        "created_at": iso_utc(task.created_at),
        "updated_at": iso_utc(task.updated_at),
        "stages": [stage_dict(stage) for stage in stages],
        "recovery_info": _compute_task_recovery_info(db, task.id, task=task, stages=stages),
    }


def list_tasks():
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        return {
            "tasks": [
                task_dict(db, item)
                for item in db.scalars(select(FleetTask).order_by(FleetTask.updated_at.desc()))
            ]
        }


def get_task(task_id):
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        return task_dict(db, _task(db, task_id))


def create_task(data):
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        task = FleetTask(**data)
        db.add(task)
        db.flush()
        return task_dict(db, task)


def update_task(task_id, data):
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        task = _task(db, task_id)
        if "status" in data and data["status"] != task.status and any(
            stage.active_task_id for stage in _stages(db, task_id)
        ):
            raise TaskError("Stop the active execution before changing task status", 409)
        for key, value in data.items():
            setattr(task, key, value)
        task.updated_at = utcnow()
        db.flush()
        return task_dict(db, task)


def link_session(task_id, session_id):
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        task = _task(db, task_id)
        source = db.get(Session, session_id)
        if not source:
            raise TaskError("Session not found", 404)
        if any(stage.active_task_id for stage in _stages(db, task_id)):
            raise TaskError("Wait for the active execution to finish before changing its context", 409)
        stage = TaskStage(
            task_id=task_id,
            runtime_id=source.runtime_id,
            session_id=source.id,
            host_name=source.runtime.host.name,
            agent_id=source.agent_id,
            native_session_id=source.session_key,
            project_path=source.project_path or "",
            kind="linked",
            status="unknown",
        )
        db.add(stage)
        if not task.project_path:
            task.project_path = source.project_path or ""
        task.updated_at = utcnow()
        db.flush()
        return task_dict(db, task)


async def start_handoff(task_id, data):
    preview_fn = resolve_facade_attr("preview_handoff", preview_handoff)
    preview = await preview_fn(task_id, data)
    if preview["preview_hash"] != data.get("preview_hash"):
        raise TaskError("Task context or target Git state changed. Preview the handoff again.", 409)
    dispatch_lock = resolve_facade_attr("_dispatch_lock", _dispatch_lock)
    scope = resolve_facade_attr("session_scope", session_scope)
    target_fn = resolve_facade_attr("_target", _target)
    execute_fn = resolve_facade_attr("_execute", _execute)
    jobs = resolve_facade_attr("_jobs", _jobs)
    async with dispatch_lock:
        with scope() as db:
            task = _task(db, task_id)
            stages = _stages(db, task_id)
            if any(stage.active_task_id for stage in stages):
                raise TaskError("This task already has an active execution", 409)
            ref, executable = target_fn(db, data)
            conflict = db.scalar(
                select(TaskStage).where(
                    TaskStage.runtime_id == ref.id,
                    TaskStage.project_path == data["project_path"],
                    TaskStage.active_task_id.is_not(None),
                    TaskStage.task_id != task_id,
                )
            )
            if conflict:
                raise TaskError(f"Workspace is already locked by active execution in task {conflict.task_id}", 409)
            stage = TaskStage(
                task_id=task_id,
                active_task_id=task_id,
                runtime_id=ref.id,
                source_session_id=preview["source_session_id"],
                host_name=ref.host_name,
                agent_id=data["agent_id"],
                project_path=data["project_path"],
                prompt=preview["prompt"],
                native_session_id=preview.get("resume_session_id"),
            )
            resolve_stage_session(db, stage)
            db.add(stage)
            task.updated_at = utcnow()
            try:
                db.flush()
            except IntegrityError:
                raise TaskError("This task already has an active execution", 409)
            stage_id = stage.id
        job = asyncio.create_task(
            execute_fn(
                stage_id,
                ref,
                executable,
                data["agent_id"],
                data["project_path"],
                preview["prompt"],
                preview["resume_session_id"],
            )
        )
        jobs[stage_id] = job
        job.add_done_callback(lambda _: jobs.pop(stage_id, None))
        # Return starting, not "started". A protocol acknowledgement updates it later.
        return get_task(task_id)


async def cancel_execution(task_id):
    scope = resolve_facade_attr("session_scope", session_scope)
    jobs = resolve_facade_attr("_jobs", _jobs)
    release_fn = resolve_facade_attr("_release_cancelled", _release_cancelled)
    with scope() as db:
        _task(db, task_id)
        active = db.scalar(select(TaskStage).where(TaskStage.active_task_id == task_id))
        stage_id = active.id if active else None
    job = jobs.get(stage_id)
    if not job:
        raise TaskError("No managed execution is active in this Fleet process", 409)
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)
    release_fn(stage_id)
    return get_task(task_id)


async def shutdown():
    jobs = resolve_facade_attr("_jobs", _jobs)
    release_fn = resolve_facade_attr("_release_cancelled", _release_cancelled)
    stages = list(jobs)
    active_jobs = list(jobs.values())
    for job in active_jobs:
        job.cancel()
    if active_jobs:
        await asyncio.gather(*active_jobs, return_exceptions=True)
    for stage_id in stages:
        release_fn(stage_id)
