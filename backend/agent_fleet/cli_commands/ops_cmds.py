"""Daemon observation and Magpie token usage CLI commands."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.adapters import sanitize
from agent_fleet.cli_commands.common import (
    EXIT_USAGE,
    _emit_error,
    _print_json,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import _matches_host
from agent_fleet.db import session_scope
from agent_fleet.herdr_models import HerdrObservation
from agent_fleet.paseo_models import PaseoObservation
from agent_fleet.services import usage_service


def cmd_daemons(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    matches_host_fn = resolve_cli_attr("_matches_host", _matches_host)
    now = models.utcnow()
    with session_scope_fn() as s:
        q = select(models.Runtime).join(models.Host).order_by(models.Host.name, models.Runtime.key)
        if not args.include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        runtimes = [r for r in s.execute(q).scalars().all() if matches_host_fn(r, args.host)]

        herdr_items = []
        paseo_items = []
        for rt in runtimes:
            h_row = s.get(HerdrObservation, rt.id)
            h_facts = h_row.facts if h_row and isinstance(h_row.facts, dict) else {}
            h_age = (
                (now - h_row.last_success_at).total_seconds()
                if h_row and h_row.last_success_at
                else None
            )
            h_stale = (
                not h_row
                or h_row.checked_at != h_row.last_success_at
                or h_age is None
                or h_age > 300
            )
            herdr_items.append(
                {
                    "runtime_id": rt.id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_key": rt.key,
                    "enabled": bool(rt.enabled and rt.host and rt.host.enabled),
                    "status": h_row.status if h_row else "unknown",
                    "installed": h_facts.get("installed"),
                    "version": h_facts.get("server_version") or h_facts.get("version"),
                    "stale": h_stale,
                    "checked_at": models.iso_utc(h_row.checked_at) if h_row else None,
                    "last_success_at": models.iso_utc(h_row.last_success_at) if h_row else None,
                    "error_code": h_row.error_code if h_row else None,
                    "error": sanitize.sanitize_text(h_row.error) if h_row else None,
                    "workspace_count": (
                        len(h_row.workspaces) if h_row and isinstance(h_row.workspaces, list) else 0
                    ),
                    "session_count": (
                        len(h_row.sessions) if h_row and isinstance(h_row.sessions, list) else 0
                    ),
                    "sessions_status": h_row.sessions_status if h_row else "unknown",
                }
            )

            p_row = s.get(PaseoObservation, rt.id)
            p_facts = p_row.facts if p_row and isinstance(p_row.facts, dict) else {}
            p_age = (
                (now - p_row.last_success_at).total_seconds()
                if p_row and p_row.last_success_at
                else None
            )
            p_stale = (
                not p_row
                or p_row.checked_at != p_row.last_success_at
                or p_age is None
                or p_age > 300
            )
            paseo_items.append(
                {
                    "runtime_id": rt.id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_key": rt.key,
                    "enabled": bool(rt.enabled and rt.host and rt.host.enabled),
                    "status": p_row.status if p_row else "unknown",
                    "installed": p_facts.get("installed"),
                    "version": p_facts.get("daemonVersion") or p_facts.get("version"),
                    "stale": p_stale,
                    "checked_at": models.iso_utc(p_row.checked_at) if p_row else None,
                    "last_success_at": models.iso_utc(p_row.last_success_at) if p_row else None,
                    "error_code": p_row.error_code if p_row else None,
                    "error": sanitize.sanitize_text(p_row.error) if p_row else None,
                    "session_count": (
                        len(p_row.sessions) if p_row and isinstance(p_row.sessions, list) else 0
                    ),
                    "sessions_status": p_row.sessions_status if p_row else "unknown",
                }
            )

    _print_json(
        {
            "filters": {"host": args.host},
            "herdr": herdr_items,
            "paseo": paseo_items,
        }
    )


def _fmt_tokens(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def cmd_usage(_settings, args):
    usage_service_mod = resolve_cli_attr("usage_service", usage_service)
    if args.days is not None and (args.days < 0 or args.days > 365):
        _emit_error(
            "--days must be between 0 (all-time) and 365",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="usage",
        )
    if args.sync_days < 1 or args.sync_days > usage_service_mod.MAX_SYNC_DAYS:
        _emit_error(
            f"--sync-days must be between 1 and {usage_service_mod.MAX_SYNC_DAYS}",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="usage",
        )

    sync_result = None
    if args.sync:
        sync_result = asyncio.run(
            usage_service_mod.sync_usage(
                days=args.sync_days,
                include_disabled=args.include_disabled,
            )
        )

    summary = usage_service_mod.get_usage_summary(
        days=args.days if args.days and args.days > 0 else None,
        host=args.host,
        provider=args.provider,
        model=args.model,
        agent=args.agent,
        include_disabled=args.include_disabled,
    )
    if sync_result is not None:
        summary["sync"] = sync_result

    if args.json:
        _print_json(summary)
        return

    w = summary["window"]
    t = summary["totals"]
    label = f"last {w['days']}d ({w['start_day']}..{w['end_day']})" if w["days"] else "all-time"
    print(f"Fleet Magpie Usage — {label}")
    print(
        f"  Total tokens: {_fmt_tokens(t['total_tokens'])} "
        f"(in={_fmt_tokens(t['input_tokens'])}, out={_fmt_tokens(t['output_tokens'])}, "
        f"cache_read={_fmt_tokens(t['cache_read_tokens'])}, reasoning={_fmt_tokens(t['reasoning_tokens'])})"
    )
    print(
        f"  Requests: {t['requests']:,} (ok={t['ok_requests']:,}, err={t['error_requests']:,}, "
        f"cache_hit={t['cache_hit_rate'] * 100:.1f}%, "
        f"machines={t['active_machines']}/{t['total_machines']})"
    )
    if summary["by_machine"]:
        print("\nBy Machine:")
        for m in summary["by_machine"]:
            print(
                f"  {m['host']:16s}  sync={m['sync_status']:7s}  "
                f"req={m['requests']:6d}  total={_fmt_tokens(m['total_tokens']):>8s}  "
                f"in={_fmt_tokens(m['input_tokens']):>7s}  out={_fmt_tokens(m['output_tokens']):>7s}"
            )
