"""Session listing, transcript inspection, resume command, and pinning CLI commands."""

from __future__ import annotations

import asyncio

from agent_fleet import models
from agent_fleet.adapters import sanitize
from agent_fleet.cli_commands.common import (
    EXIT_USAGE,
    _emit_error,
    _print_json,
    _redact_cli_text,
    _sanitize_cli_struct,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import _resolve_runtime_target
from agent_fleet.db import session_scope
from agent_fleet.services import session_service


def _sanitize_session_item(item: dict) -> dict:
    sanitized = dict(item)
    for key in ("title", "summary", "resume_command"):
        if isinstance(sanitized.get(key), str):
            sanitized[key] = sanitize.sanitize_text(sanitized[key])
    return sanitized


def cmd_sessions_list(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    session_service_mod = resolve_cli_attr("session_service", session_service)
    resolve_target_fn = resolve_cli_attr("_resolve_runtime_target", _resolve_runtime_target)

    if args.limit is not None and args.limit < 1:
        _emit_error(
            "--limit must be a positive integer",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="sessions list",
        )

    sync_result = None
    if args.sync:
        sync_result = asyncio.run(session_service_mod.sync_all_sessions(settings=settings))
        sync_result = _sanitize_cli_struct(sync_result, drop_secret_keys=False, truncate=True)

    with session_scope_fn() as s:
        runtime_id = None
        host_name = args.host
        if args.host:
            rt = resolve_target_fn(s, args.host)
            if rt is not None and (rt.id == args.host or "/" in args.host):
                runtime_id = rt.id
                host_name = None
        res = session_service_mod.list_sessions(
            s,
            runtime_id=runtime_id,
            host_name=host_name,
            agent_id=args.agent,
            pinned_only=bool(args.pinned),
            limit=args.limit,
        )

    items = [_sanitize_session_item(it) for it in (res.get("items") or [])]
    payload: dict[str, object] = {
        "filters": {
            "host": args.host,
            "agent": args.agent,
            "pinned": bool(args.pinned),
            "limit": args.limit,
        },
        "total": int(res.get("total") or 0),
        "count": len(items),
        "sessions": items,
        "facets": _sanitize_cli_struct(res.get("facets") or {}, drop_secret_keys=False, truncate=True),
    }
    if sync_result is not None:
        payload["sync"] = sync_result

    if args.json:
        _print_json(payload)
        return

    if sync_result is not None:
        print(
            f"Synced sessions: total={sync_result.get('total_sessions', 0)} "
            f"runtimes={sync_result.get('runtimes_scanned', 0)}"
        )
    if not items:
        print("No sessions found.")
        return

    print(f"Sessions ({len(items)}/{payload['total']}):")
    for it in items:
        pin_mark = "*" if it.get("is_pinned") else " "
        title = (it.get("title") or "Untitled Session").replace("\n", " ")[:60]
        updated = it.get("updated_at") or "-"
        print(
            f" {pin_mark} {it['id']}  {it.get('host_name', '?'):<14}  "
            f"{it.get('agent_id', '?'):<10}  {updated:<20}  {title}"
        )


def cmd_sessions_transcript(settings, args):
    session_service_mod = resolve_cli_attr("session_service", session_service)

    if args.limit is not None and args.limit < 1:
        _emit_error(
            "--limit must be a positive integer",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="sessions transcript",
        )

    try:
        result = asyncio.run(
            session_service_mod.get_session_transcript(None, args.session_id, settings=settings)
        )
    except ValueError as exc:
        _emit_error(
            str(exc),
            code="not_found",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="sessions transcript",
        )

    all_turns = result.get("turns") or []
    total_turns = len(all_turns)
    selected_turns = all_turns[-args.limit :] if args.limit is not None else all_turns
    sanitized_turns = []
    for turn in selected_turns:
        if not isinstance(turn, dict):
            continue
        t_copy = dict(turn)
        for text_key in ("content", "thinking"):
            if isinstance(t_copy.get(text_key), str):
                t_copy[text_key] = _redact_cli_text(t_copy[text_key], truncate=False)
        if isinstance(t_copy.get("tool_calls"), list):
            t_copy["tool_calls"] = _sanitize_cli_struct(
                t_copy["tool_calls"], drop_secret_keys=True, truncate=False
            )
        sanitized_turns.append(t_copy)

    payload = {
        "session_id": result.get("session_id") or args.session_id,
        "total_turns": total_turns,
        "returned_turns": len(sanitized_turns),
        "truncated": len(sanitized_turns) < total_turns,
        "has_secrets_masked": bool(result.get("has_secrets_masked")),
        "masked_count": int(result.get("masked_count") or 0),
        "cached": bool(result.get("cached")),
        "cached_at": result.get("cached_at"),
        "turns": sanitized_turns,
    }

    if args.json:
        _print_json(payload)
        return

    print(
        f"Session {payload['session_id']} "
        f"({payload['returned_turns']}/{payload['total_turns']} turns, "
        f"cached={'yes' if payload['cached'] else 'no'})"
    )
    if not sanitized_turns:
        print("(no turns)")
        return
    for turn in sanitized_turns:
        role = turn.get("role") or "message"
        ts = f" ({turn['timestamp']})" if turn.get("timestamp") else ""
        print(f"\n[{role}]{ts}")
        content = (turn.get("content") or "").strip()
        if content:
            print(content)
        tool_calls = turn.get("tool_calls") or []
        if tool_calls:
            names = [
                str(tc.get("name") or "tool")
                for tc in tool_calls
                if isinstance(tc, dict)
            ]
            if names:
                print(f"  [tools: {', '.join(names)}]")


def cmd_sessions_resume(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    session_service_mod = resolve_cli_attr("session_service", session_service)

    with session_scope_fn() as s:
        sess = s.get(models.Session, args.session_id)
        if sess is None:
            _emit_error(
                f"session not found: {args.session_id}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="sessions resume",
            )
        host_name = sess.runtime.host.name if sess.runtime and sess.runtime.host else "unknown"
        transport = sess.runtime.transport if sess.runtime else "ssh"
        raw_cmd = session_service_mod.generate_resume_command(sess, host_name, transport)
        safe_cmd = sanitize.sanitize_text(raw_cmd) or raw_cmd
        payload = {
            "session_id": sess.id,
            "host_name": host_name,
            "runtime_id": sess.runtime_id,
            "agent_id": sess.agent_id,
            "project_path": sess.project_path,
            "resume_command": safe_cmd,
        }

    if args.json:
        _print_json(payload)
        return

    print(payload["resume_command"])


def cmd_sessions_pin(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    session_service_mod = resolve_cli_attr("session_service", session_service)

    desired = not bool(args.unpin)
    with session_scope_fn() as s:
        sess = s.get(models.Session, args.session_id)
        if sess is None:
            _emit_error(
                f"session not found: {args.session_id}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="sessions pin",
            )
        current = bool(sess.is_pinned)
        changed = current != desired
        if changed:
            final_pinned = bool(session_service_mod.toggle_pin_session(s, args.session_id))
        else:
            final_pinned = current

    payload = {
        "ok": True,
        "session_id": args.session_id,
        "is_pinned": final_pinned,
        "changed": changed,
    }

    if args.json:
        _print_json(payload)
        return

    if final_pinned:
        print(f"Pinned session {args.session_id}" if changed else f"Session {args.session_id} is already pinned")
    else:
        print(f"Unpinned session {args.session_id}" if changed else f"Session {args.session_id} is already unpinned")
