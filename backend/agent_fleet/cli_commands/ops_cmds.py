"""Daemon observation, Magpie token usage, attention alerts, and version update CLI commands."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.adapters import sanitize
from agent_fleet.adapters.registry import agent_ids
from agent_fleet.cli_commands.common import (
    EXIT_USAGE,
    _emit_error,
    _print_json,
    _sanitize_cli_struct,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import _matches_host
from agent_fleet.db import session_scope
from agent_fleet.herdr_models import HerdrObservation
from agent_fleet.paseo_models import PaseoObservation
from agent_fleet.services import (
    attention_service,
    herdr_service,
    paseo_service,
    updates,
    usage_service,
)


async def _refresh_daemons(runtime_ids: list[str] | None, settings) -> None:
    herdr_mod = resolve_cli_attr("herdr_service", herdr_service)
    paseo_mod = resolve_cli_attr("paseo_service", paseo_service)
    await asyncio.gather(
        herdr_mod.refresh(runtime_ids, settings),
        paseo_mod.refresh(runtime_ids, settings),
    )


def cmd_daemons(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    matches_host_fn = resolve_cli_attr("_matches_host", _matches_host)

    refreshed = False
    if getattr(args, "refresh", False):
        with session_scope_fn() as s:
            q = select(models.Runtime).join(models.Host).order_by(models.Host.name, models.Runtime.key)
            if not args.include_disabled:
                q = q.where(models.Host.enabled.is_(True))
            matched = [r for r in s.execute(q).scalars().all() if matches_host_fn(r, args.host)]
            target_ids = [r.id for r in matched]
        if target_ids or not args.host:
            asyncio.run(_refresh_daemons(target_ids if args.host else None, settings))
            refreshed = True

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

    payload = {
        "filters": {"host": args.host},
        "refreshed": refreshed,
        "herdr": herdr_items,
        "paseo": paseo_items,
    }
    _print_json(payload)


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


def cmd_attention(_settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    attention_mod = resolve_cli_attr("attention_service", attention_service)

    limit = getattr(args, "limit", 50)
    if limit is not None and limit < 1:
        _emit_error(
            "--limit must be a positive integer",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="attention",
        )

    with session_scope_fn() as s:
        raw_summary = attention_mod.get_attention_summary(db=s, limit=limit)

    items = _sanitize_cli_struct(
        list(raw_summary.get("items") or []),
        drop_secret_keys=False,
        truncate=True,
    )
    counts = raw_summary.get("counts") or {
        "error": sum(1 for it in items if isinstance(it, dict) and it.get("severity") == "error"),
        "warning": sum(1 for it in items if isinstance(it, dict) and it.get("severity") == "warning"),
    }
    payload = {
        "total": int(raw_summary.get("total", len(items))),
        "counts": {
            "error": int(counts.get("error", 0)),
            "warning": int(counts.get("warning", 0)),
        },
        "items": items,
    }

    if args.json:
        _print_json(payload)
        return

    if payload["total"] == 0:
        print("No attention alerts.")
        return

    print(
        f"Attention Alerts: {payload['total']} "
        f"(error={payload['counts']['error']}, warning={payload['counts']['warning']})"
    )
    for it in items:
        sev = str(it.get("severity") or "info").upper()
        kind = it.get("type") or "alert"
        target = it.get("target_name") or it.get("target_id") or "-"
        msg = it.get("message") or ""
        print(f"  [{sev}] ({kind}) {target}: {msg}")


def _cached_update_info(updates_mod, target_id: str) -> tuple[dict, bool]:
    cache = getattr(updates_mod, "_cache", None)
    if isinstance(cache, dict) and target_id in cache:
        entry = cache[target_id]
        if isinstance(entry, tuple) and len(entry) >= 2 and isinstance(entry[1], dict):
            return dict(entry[1]), True
    npm_packages = getattr(updates_mod, "NPM_PACKAGES", {})
    github_repos = getattr(updates_mod, "GITHUB_REPOS", {})
    if target_id in npm_packages:
        return (
            {
                "source": "npm",
                "package": npm_packages[target_id],
                "latest_available": None,
                "prerelease": {},
                "release_url": f"https://www.npmjs.com/package/{npm_packages[target_id]}",
            },
            False,
        )
    if target_id in github_repos:
        return (
            {
                "source": "github",
                "package": github_repos[target_id],
                "latest_available": None,
                "prerelease": {},
                "release_url": f"https://github.com/{github_repos[target_id]}/releases",
            },
            False,
        )
    return (
        {
            "source": "unknown",
            "package": None,
            "latest_available": None,
            "prerelease": {},
            "release_url": None,
        },
        False,
    )


def cmd_updates(_settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    agent_ids_fn = resolve_cli_attr("agent_ids", agent_ids)
    updates_mod = resolve_cli_attr("updates", updates)

    refreshed = bool(getattr(args, "refresh", False))
    known_agents = list(agent_ids_fn())
    all_targets = [(aid, "agent") for aid in known_agents] + [
        ("herdr", "daemon"),
        ("paseo", "daemon"),
    ]

    if refreshed:
        updates_mod.invalidate()

    upstream_by_id: dict[str, tuple[dict, bool]] = {}
    for target_id, _kind in all_targets:
        if refreshed:
            upstream_by_id[target_id] = (dict(updates_mod.latest_available(target_id) or {}), True)
        else:
            upstream_by_id[target_id] = _cached_update_info(updates_mod, target_id)

    installed_map: dict[str, list[dict]] = {tid: [] for tid, _ in all_targets}
    with session_scope_fn() as s:
        runtimes = (
            s.execute(
                select(models.Runtime)
                .join(models.Host)
                .where(models.Host.enabled.is_(True), models.Runtime.enabled.is_(True))
                .order_by(models.Host.name, models.Runtime.key)
            )
            .scalars()
            .all()
        )
        by_rt = {rt.id: rt for rt in runtimes}
        if by_rt:
            insts = (
                s.execute(
                    select(models.AgentInstallation).where(
                        models.AgentInstallation.runtime_id.in_(list(by_rt)),
                        models.AgentInstallation.detected.is_(True),
                    )
                )
                .scalars()
                .all()
            )
            for inst in insts:
                rt = by_rt.get(inst.runtime_id)
                if rt is None or inst.agent_id not in installed_map:
                    continue
                cfg = getattr(inst, "config", None)
                cfg_settings = cfg.settings if cfg and isinstance(cfg.settings, dict) else {}
                channel = cfg_settings.get("channel") or cfg_settings.get("autoUpdatesChannel")
                installed_map[inst.agent_id].append(
                    {
                        "host": rt.host.name if rt.host else None,
                        "runtime_key": rt.key,
                        "runtime_id": rt.id,
                        "version": inst.version,
                        "status": inst.status,
                        "channel": channel if isinstance(channel, str) else None,
                    }
                )

            for rt in runtimes:
                h_row = s.get(HerdrObservation, rt.id)
                if h_row and isinstance(h_row.facts, dict) and h_row.facts.get("installed"):
                    h_ver = h_row.facts.get("server_version") or h_row.facts.get("version")
                    installed_map["herdr"].append(
                        {
                            "host": rt.host.name if rt.host else None,
                            "runtime_key": rt.key,
                            "runtime_id": rt.id,
                            "version": h_ver,
                            "status": h_row.status,
                            "channel": None,
                        }
                    )
                p_row = s.get(PaseoObservation, rt.id)
                if p_row and isinstance(p_row.facts, dict) and p_row.facts.get("installed"):
                    p_ver = p_row.facts.get("daemonVersion") or p_row.facts.get("version")
                    installed_map["paseo"].append(
                        {
                            "host": rt.host.name if rt.host else None,
                            "runtime_key": rt.key,
                            "runtime_id": rt.id,
                            "version": p_ver,
                            "status": p_row.status,
                            "channel": None,
                        }
                    )

    items = []
    outdated_total = 0
    up_to_date_total = 0
    unknown_total = 0

    for target_id, kind in all_targets:
        info, has_cached = upstream_by_id[target_id]
        entries = []
        outdated_count = 0
        up_to_date_count = 0
        for row in sorted(
            installed_map.get(target_id, []),
            key=lambda x: ((x["host"] or ""), x["runtime_key"] or ""),
        ):
            eff_latest = updates_mod.effective_latest(
                row["version"], info, channel=row.get("channel")
            )
            state = updates_mod.version_state(row["version"], eff_latest)
            if state == "behind":
                outdated_count += 1
                outdated_total += 1
            elif state in ("latest", "ahead"):
                up_to_date_count += 1
                up_to_date_total += 1
            else:
                unknown_total += 1
            entries.append(
                {
                    "host": row["host"],
                    "runtime_key": row["runtime_key"],
                    "runtime_id": row["runtime_id"],
                    "version": row["version"],
                    "latest_available": eff_latest,
                    "state": state,
                }
            )
        distinct_versions = sorted({e["version"] for e in entries if e["version"]})
        items.append(
            {
                "id": target_id,
                "kind": kind,
                "source": info.get("source"),
                "package": info.get("package"),
                "latest_available": info.get("latest_available"),
                "release_url": info.get("release_url"),
                "cached": has_cached,
                "error": sanitize.sanitize_text(info.get("error")) if info.get("error") else None,
                "installed_versions": distinct_versions,
                "installations": entries,
                "outdated_count": outdated_count,
                "up_to_date_count": up_to_date_count,
            }
        )

    payload = {
        "refreshed": refreshed,
        "summary": {
            "checked": len(items),
            "outdated_installations": outdated_total,
            "up_to_date_installations": up_to_date_total,
            "unknown_installations": unknown_total,
        },
        "updates": items,
    }

    if args.json:
        _print_json(payload)
        return

    mode_label = "refreshed" if refreshed else "cached/offline; pass --refresh to query upstream"
    print(f"Fleet Updates ({mode_label})")
    print(
        f"  Outdated: {outdated_total}  Up-to-date: {up_to_date_total}  Unknown: {unknown_total}"
    )
    for it in items:
        if not it["installations"] and not it["latest_available"] and not it["error"]:
            continue
        latest_str = it["latest_available"] or "unknown"
        vers_str = ", ".join(it["installed_versions"]) if it["installed_versions"] else "-"
        err_suffix = f"  error={it['error']}" if it["error"] else ""
        print(
            f"  {it['id']:<12}  latest={latest_str:<12}  "
            f"installed={vers_str:<18}  outdated={it['outdated_count']}{err_suffix}"
        )
