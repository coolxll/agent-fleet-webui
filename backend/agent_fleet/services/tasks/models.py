"""Task constants, runtime state, error types, and stage/session serialization."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from agent_fleet.models import Session, iso_utc, utcnow
from agent_fleet.task_models import FleetTask, TaskStage

STATUSES = ("todo", "in_progress", "waiting", "review", "done")
ACTIVE = ("starting", "running")
OUTPUT_LIMIT = 60000
CONTEXT_LIMIT = 64000
_jobs: dict[str, asyncio.Task] = {}
_dispatch_lock = asyncio.Lock()


class TaskError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _task(db, task_id):
    task = db.get(FleetTask, task_id)
    if not task:
        raise TaskError("Task not found", 404)
    return task


def resolve_stage_session(db, stage: TaskStage) -> bool:
    """Resolve and link stage.session_id from local Session table if available."""
    if stage.session_id:
        if db.get(Session, stage.session_id) is not None:
            return False
        stage.session_id = None
    if not stage.native_session_id or not stage.runtime_id or not stage.agent_id:
        return False
    matched = db.scalar(
        select(Session).where(
            Session.runtime_id == stage.runtime_id,
            Session.agent_id == stage.agent_id,
            Session.session_key == stage.native_session_id,
        )
    )
    if matched:
        stage.session_id = matched.id
        stage.updated_at = utcnow()
        return True
    return False


def backfill_stage_sessions(db, task_id: str | None = None) -> int:
    """Backfill missing session_id on TaskStages where local Session now exists."""
    stmt = select(TaskStage).where(
        TaskStage.session_id.is_(None),
        TaskStage.native_session_id.is_not(None),
    )
    if task_id:
        stmt = stmt.where(TaskStage.task_id == task_id)
    count = 0
    for stage in db.scalars(stmt):
        if resolve_stage_session(db, stage):
            count += 1
    if count:
        db.flush()
    return count


def _is_valid_source_stage(stage: TaskStage, db) -> bool:
    """Check if stage provides a valid, usable session for subsequent handoff."""
    if not stage.session_id:
        return False
    if stage.status in ("failed", "interrupted"):
        return False
    if stage.error:
        return False
    session = db.get(Session, stage.session_id)
    if not session:
        return False
    if session.transcript is not None and not session.transcript.turns and session.message_count == 0:
        return False
    return True


def _is_stage_resumable(stage: TaskStage, db) -> bool:
    """Check if stage native session can be safely resumed.

    Strictly rejects failed executions, missing transcripts, or invalid native handles.
    """
    native_id = (stage.native_session_id or "").strip()
    if not native_id or native_id.lower() in ("none", "null"):
        return False
    if stage.status in ("failed", "interrupted"):
        return False
    if stage.error:
        return False
    if stage.kind != "linked" and stage.status not in ("completed", "review", "running"):
        return False

    if stage.session_id:
        session = db.get(Session, stage.session_id)
        if not session:
            return False
        if session.transcript is not None:
            turns = session.transcript.turns or []
            if len(turns) == 0 and not (stage.output or "").strip():
                return False
        elif session.message_count == 0 and not (stage.output or "").strip():
            return False
    else:
        if not (stage.output or "").strip():
            return False

    return True


def _stages(db, task_id):
    stages = list(
        db.scalars(
            select(TaskStage)
            .where(TaskStage.task_id == task_id)
            .order_by(TaskStage.created_at, TaskStage.id)
        )
    )
    changed = False
    for stage in stages:
        if resolve_stage_session(db, stage):
            changed = True
    if changed:
        db.flush()
    return stages


def stage_dict(stage):
    return {
        key: getattr(stage, key)
        for key in (
            "id",
            "task_id",
            "active_task_id",
            "runtime_id",
            "session_id",
            "source_session_id",
            "host_name",
            "agent_id",
            "native_session_id",
            "project_path",
            "kind",
            "status",
            "output",
            "error",
        )
    } | {"created_at": iso_utc(stage.created_at), "updated_at": iso_utc(stage.updated_at)}
