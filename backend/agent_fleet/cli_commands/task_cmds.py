"""Task board listing, CRUD, handoff preview, cancellation, recovery, and delivery gate CLI commands."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.cli_commands.common import (
    EXIT_ERROR,
    EXIT_USAGE,
    _emit_error,
    _print_json,
    _sanitize_cli_struct,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import _resolve_runtime_target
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


def _emit_task_error(exc, *, json_mode: bool, command: str) -> None:
    status = getattr(exc, "status", 500)
    if status == 404:
        code = "not_found"
        exit_code = EXIT_USAGE
    elif status in (400, 422):
        code = "invalid_arguments"
        exit_code = EXIT_USAGE
    elif status == 409:
        code = "conflict"
        exit_code = EXIT_ERROR
    else:
        code = "task_error"
        exit_code = EXIT_ERROR
    _emit_error(
        str(exc),
        code=code,
        exit_code=exit_code,
        json_mode=json_mode,
        command=command,
    )


def _parse_goal_metadata(goal: str | None) -> tuple[str, dict[str, str]]:
    text = goal or ""
    meta: dict[str, str] = {}
    body_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("target_host:"):
            meta["target_host"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("agent:"):
            meta["agent"] = stripped.split(":", 1)[1].strip()
        else:
            body_lines.append(line)
    body = "\n".join(body_lines).strip()
    return body, meta


def _merge_task_goal(
    existing_goal: str | None,
    *,
    description: str | None,
    target_host: str | None,
    agent: str | None,
) -> str:
    body, meta = _parse_goal_metadata(existing_goal)
    if description is not None:
        body = description.strip()
    if target_host is not None:
        th = target_host.strip()
        if th:
            meta["target_host"] = th
        else:
            meta.pop("target_host", None)
    if agent is not None:
        ag = agent.strip()
        if ag:
            meta["agent"] = ag
        else:
            meta.pop("agent", None)

    parts = []
    if body:
        parts.append(body)
    meta_lines = []
    if meta.get("target_host"):
        meta_lines.append(f"target_host: {meta['target_host']}")
    if meta.get("agent"):
        meta_lines.append(f"agent: {meta['agent']}")
    if meta_lines:
        parts.append("\n".join(meta_lines))
    return "\n\n".join(parts)


def cmd_tasks_show(settings, args):
    task_service_mod = resolve_cli_attr("task_service", task_service)
    try:
        task = task_service_mod.get_task(args.task_id)
    except task_service_mod.TaskError as exc:
        _emit_task_error(exc, json_mode=args.json, command="tasks show")

    payload = _sanitize_cli_struct(task, drop_secret_keys=False, truncate=False)
    if args.json:
        _print_json(payload)
        return

    print(f"Task {payload['id']}")
    print(f"  Title:   {payload.get('title')}")
    print(f"  Status:  {payload.get('status')}")
    if payload.get("project_path"):
        print(f"  Path:    {payload['project_path']}")
    if payload.get("goal"):
        print(f"  Goal:    {payload['goal']}")
    stages = payload.get("stages") or []
    print(f"  Stages:  {len(stages)}")
    for st in stages:
        err_part = f" error={st['error']}" if st.get("error") else ""
        print(
            f"    - {st.get('id')}  {st.get('host_name') or '-'}/{st.get('agent_id') or '-'}  "
            f"status={st.get('status')}{err_part}"
        )


def cmd_tasks_update(settings, args):
    task_service_mod = resolve_cli_attr("task_service", task_service)
    has_any = any(
        val is not None
        for val in (
            args.title,
            args.description,
            args.status,
            args.target_host,
            args.agent,
            args.project_path,
        )
    )
    if not has_any:
        _emit_error(
            "at least one field (--title, --description, --status, --target-host, --agent, --project-path) is required",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="tasks update",
        )

    updates_data: dict[str, object] = {}
    if args.title is not None:
        title = args.title.strip()
        if not title:
            _emit_error(
                "--title must not be empty",
                code="invalid_arguments",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="tasks update",
            )
        updates_data["title"] = title
    if args.status is not None:
        updates_data["status"] = args.status
    if args.project_path is not None:
        updates_data["project_path"] = args.project_path.strip()

    if any(v is not None for v in (args.description, args.target_host, args.agent)):
        try:
            existing = task_service_mod.get_task(args.task_id)
        except task_service_mod.TaskError as exc:
            _emit_task_error(exc, json_mode=args.json, command="tasks update")
        updates_data["goal"] = _merge_task_goal(
            existing.get("goal"),
            description=args.description,
            target_host=args.target_host,
            agent=args.agent,
        )

    try:
        updated = task_service_mod.update_task(args.task_id, updates_data)
    except task_service_mod.TaskError as exc:
        _emit_task_error(exc, json_mode=args.json, command="tasks update")

    payload = _sanitize_cli_struct(updated, drop_secret_keys=False, truncate=False)
    if args.json:
        _print_json(payload)
        return

    print(f"Updated task {payload['id']}: {payload.get('title')} [status={payload.get('status')}]")


def cmd_tasks_handoff_preview(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    task_service_mod = resolve_cli_attr("task_service", task_service)
    resolve_target_fn = resolve_cli_attr("_resolve_runtime_target", _resolve_runtime_target)

    try:
        task = task_service_mod.get_task(args.task_id)
    except task_service_mod.TaskError as exc:
        _emit_task_error(exc, json_mode=args.json, command="tasks handoff-preview")

    rec = task.get("recovery_info") or {}
    stages = task.get("stages") or []
    latest_stage = stages[-1] if stages else {}
    _, goal_meta = _parse_goal_metadata(task.get("goal"))

    runtime_id = None
    runtime_selector = getattr(args, "runtime", None)
    if runtime_selector:
        with session_scope_fn() as s:
            rt = resolve_target_fn(s, runtime_selector)
            if rt is None:
                _emit_error(
                    f"runtime not found: {runtime_selector}",
                    code="not_found",
                    exit_code=EXIT_USAGE,
                    json_mode=args.json,
                    command="tasks handoff-preview",
                )
            runtime_id = rt.id
    else:
        runtime_id = rec.get("runtime_id") or latest_stage.get("runtime_id")
        if not runtime_id and goal_meta.get("target_host"):
            with session_scope_fn() as s:
                rt = resolve_target_fn(s, goal_meta["target_host"])
                if rt is not None:
                    runtime_id = rt.id

    agent_id = (
        getattr(args, "agent", None)
        or rec.get("agent_id")
        or latest_stage.get("agent_id")
        or goal_meta.get("agent")
    )
    project_path = (
        getattr(args, "project_path", None)
        or rec.get("project_path")
        or latest_stage.get("project_path")
        or task.get("project_path")
        or ""
    ).strip()

    missing = []
    if not runtime_id:
        missing.append("--runtime")
    if not agent_id:
        missing.append("--agent")
    if not project_path:
        missing.append("--project-path")
    if missing:
        _emit_error(
            f"cannot infer handoff target ({', '.join(missing)} required)",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="tasks handoff-preview",
            hint="Pass explicit --runtime, --agent, and --project-path flags or link a prior task stage.",
        )

    if agent_id not in ("claude", "codex"):
        _emit_error(
            f"unsupported handoff agent: {agent_id} (must be claude or codex)",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="tasks handoff-preview",
        )

    req_data = {
        "runtime_id": runtime_id,
        "agent_id": agent_id,
        "project_path": project_path,
        "source_session_id": getattr(args, "source_session", None),
        "notes": getattr(args, "notes", "") or "",
        "session_mode": getattr(args, "session_mode", "auto") or "auto",
    }

    try:
        preview = asyncio.run(task_service_mod.preview_handoff(args.task_id, req_data))
    except task_service_mod.TaskError as exc:
        _emit_task_error(exc, json_mode=args.json, command="tasks handoff-preview")
    except ValueError as exc:
        _emit_error(
            str(exc),
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="tasks handoff-preview",
        )

    payload = _sanitize_cli_struct(preview, drop_secret_keys=False, truncate=False)
    if args.json:
        _print_json(payload)
        return

    print(f"Handoff Preview for task {args.task_id}")
    print(f"  Preview Hash:  {payload.get('preview_hash')}")
    print(f"  Source Sess:   {payload.get('source_session_id') or '-'}")
    print(f"  Resume Sess:   {payload.get('resume_session_id') or '-'}")
    warnings = payload.get("warnings") or []
    if warnings:
        print("  Warnings:")
        for w in warnings:
            print(f"    - {w}")
    prompt = payload.get("prompt") or ""
    if prompt:
        print("\nPrompt:")
        print(prompt)


def cmd_tasks_cancel(settings, args):
    task_service_mod = resolve_cli_attr("task_service", task_service)
    try:
        result = asyncio.run(task_service_mod.cancel_execution(args.task_id))
    except task_service_mod.TaskError as exc:
        _emit_task_error(exc, json_mode=args.json, command="tasks cancel")

    payload = _sanitize_cli_struct(result, drop_secret_keys=False, truncate=False)
    if args.json:
        _print_json(payload)
        return

    print(
        f"Cancelled execution for task {payload['id']}: "
        f"{payload.get('title')} [status={payload.get('status')}]"
    )


def cmd_tasks_recover(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    task_service_mod = resolve_cli_attr("task_service", task_service)

    with session_scope_fn() as s:
        active_stages = s.scalars(
            select(TaskStage).where(TaskStage.active_task_id.is_not(None))
        ).all()
        recovered_stage_ids = [st.id for st in active_stages]
        recovered_task_ids = sorted({st.task_id for st in active_stages})

    task_service_mod.recover_interrupted()

    recovered_tasks = [
        _sanitize_cli_struct(
            task_service_mod.get_task_recovery_info(tid),
            drop_secret_keys=False,
            truncate=False,
        )
        for tid in recovered_task_ids
    ]
    payload = {
        "ok": True,
        "recovered_stage_count": len(recovered_stage_ids),
        "recovered_task_count": len(recovered_task_ids),
        "recovered_stage_ids": recovered_stage_ids,
        "recovered_task_ids": recovered_task_ids,
        "tasks": recovered_tasks,
    }

    if args.json:
        _print_json(payload)
        return

    if not recovered_stage_ids:
        print("No active interrupted task stages found.")
        return

    print(
        f"Recovered {len(recovered_stage_ids)} stage(s) across "
        f"{len(recovered_task_ids)} task(s): {', '.join(recovered_task_ids)}"
    )
