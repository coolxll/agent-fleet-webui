"""Task board listing, creation, and delivery gate CLI commands."""

from __future__ import annotations

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.cli_commands.common import (
    EXIT_ERROR,
    EXIT_USAGE,
    _emit_error,
    _print_json,
    resolve_cli_attr,
)
from agent_fleet.db import session_scope
from agent_fleet.services import delivery_service, task_service
from agent_fleet.task_models import FleetTask, TaskStage


def cmd_tasks_list(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    with session_scope_fn() as s:
        q = select(FleetTask).order_by(FleetTask.updated_at.desc())
        if args.status:
            q = q.where(FleetTask.status == args.status)
        tasks = s.execute(q).scalars().all()
        task_ids = [t.id for t in tasks]
        stages_by_task: dict[str, list[TaskStage]] = {}
        if task_ids:
            stages = s.execute(
                select(TaskStage)
                .where(TaskStage.task_id.in_(task_ids))
                .order_by(TaskStage.created_at, TaskStage.id)
            ).scalars().all()
            for st in stages:
                stages_by_task.setdefault(st.task_id, []).append(st)

        items = []
        for t in tasks:
            t_stages = stages_by_task.get(t.id, [])
            latest = t_stages[-1] if t_stages else None
            items.append(
                {
                    "id": t.id,
                    "title": t.title,
                    "goal": t.goal,
                    "status": t.status,
                    "project_path": t.project_path,
                    "target_host": latest.host_name if latest and latest.host_name else None,
                    "agent_id": latest.agent_id if latest else None,
                    "stage_count": len(t_stages),
                    "latest_stage_status": latest.status if latest else None,
                    "delivery_evidence": t.delivery_evidence,
                    "created_at": models.iso_utc(t.created_at),
                    "updated_at": models.iso_utc(t.updated_at),
                }
            )

    _print_json(
        {
            "status_filter": args.status,
            "count": len(items),
            "tasks": items,
        }
    )


def cmd_tasks_create(settings, args):
    task_service_mod = resolve_cli_attr("task_service", task_service)
    title = (args.title or "").strip()
    if not title:
        _emit_error(
            "--title must not be empty",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="tasks create",
        )

    goal_parts = []
    if args.description and args.description.strip():
        goal_parts.append(args.description.strip())
    meta_lines = []
    if args.target_host and args.target_host.strip():
        meta_lines.append(f"target_host: {args.target_host.strip()}")
    if args.agent and args.agent.strip():
        meta_lines.append(f"agent: {args.agent.strip()}")
    if meta_lines:
        goal_parts.append("\n".join(meta_lines))
    goal = "\n\n".join(goal_parts)

    created = task_service_mod.create_task(
        {
            "title": title,
            "goal": goal,
            "status": args.status,
            "project_path": (args.project_path or "").strip(),
        }
    )
    _print_json(
        {
            "id": created["id"],
            "title": created["title"],
            "goal": created["goal"],
            "status": created["status"],
            "project_path": created["project_path"],
            "target_host": (args.target_host or "").strip() or None,
            "agent": (args.agent or "").strip() or None,
            "created_at": created["created_at"],
            "updated_at": created["updated_at"],
        }
    )


def cmd_tasks_deliver(settings, args):
    delivery_service_mod = resolve_cli_attr("delivery_service", delivery_service)
    payload = {
        "mode": args.mode,
        "expected_sha": args.expected_sha,
        "expected_base_sha": args.expected_base_sha,
        "repo_path": args.repo,
        "branch": args.branch,
        "target_branch": args.target_branch,
        "remote_host": args.remote_host,
        "remote_repo": args.remote_repo,
        "pr_number": args.pr,
        "github_repo": args.github_repo,
        "delete_branch": bool(args.delete_branch),
        "dry_run": bool(args.dry_run),
        "task_id": args.task_id,
        "timeout_seconds": args.timeout,
    }
    try:
        result = delivery_service_mod.deliver(payload)
    except delivery_service_mod.DeliveryError as exc:
        exit_code = EXIT_USAGE if exc.code in ("invalid_arguments", "not_found") else EXIT_ERROR
        hint = None
        if exc.failure_kind == "merge_protection":
            hint = "Required checks or branch protection blocked the merge; retry once checks/approvals pass."
        elif exc.failure_kind == "branch_delete_failed":
            hint = "PR is already merged; re-run with the same arguments to retry remote branch cleanup."
        details = dict(exc.details)
        details.setdefault("failure_kind", exc.failure_kind)
        _emit_error(
            exc.message,
            code=exc.code,
            exit_code=exit_code,
            json_mode=args.json,
            command="tasks deliver",
            hint=hint,
            details=details,
        )
    _print_json(result)
