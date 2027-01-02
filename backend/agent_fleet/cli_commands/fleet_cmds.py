"""Fleet matrix, config compare, quota summary, and export CLI commands."""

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
    _redact_cli_text,
    _sanitize_cli_struct,
    resolve_cli_attr,
)
from agent_fleet.db import session_scope
from agent_fleet.services import diff, export, magpie_quota, quota_store


def _matches_host(rt, host_filter: str | None) -> bool:
    if not host_filter:
        return True
    host_name = rt.host.name if rt.host else None
    if rt.id == host_filter:
        return True
    if host_name == host_filter:
        return True
    if host_name and f"{host_name}/{rt.key}" == host_filter:
        return True
    return False


def _resolve_runtime_target(session, target: str):
    rows = session.execute(select(models.Runtime)).scalars().all()
    for r in rows:
        if r.id == target:
            return r
    if "/" in target:
        host_name, key = target.split("/", 1)
        for r in rows:
            if r.host and r.host.name == host_name and r.key == key:
                return r
    host_matches = [r for r in rows if r.host and r.host.name == target]
    if not host_matches:
        return None
    for r in host_matches:
        if r.key == "native":
            return r
    host_matches.sort(key=lambda r: r.key or "")
    return host_matches[0]


def _is_stale(last_success_at, ttl_seconds: int) -> bool | None:
    if not last_success_at:
        return None
    age = (models.utcnow() - last_success_at).total_seconds()
    return age > (ttl_seconds + 60)


def _matrix_cell_compact(inst, rt) -> dict:
    if rt.last_scan_at is None:
        return {
            "status": "not_scanned",
            "installed": False,
            "version": None,
            "config_status": "not_scanned",
            "provider": None,
            "model": None,
            "base_url": None,
            "base_url_masked": False,
            "warnings": [],
        }
    if rt.reachable is False and rt.last_error:
        return {
            "status": "scan_failed",
            "installed": bool(inst and inst.detected),
            "version": inst.version if inst and inst.detected else None,
            "config_status": inst.config_status if inst else "not_scanned",
            "provider": None,
            "model": None,
            "base_url": None,
            "base_url_masked": False,
            "warnings": [],
            "error": sanitize.sanitize_text(rt.last_error),
        }
    if inst is None:
        return {
            "status": "unknown",
            "installed": False,
            "version": None,
            "config_status": "not_scanned",
            "provider": None,
            "model": None,
            "base_url": None,
            "base_url_masked": False,
            "warnings": [],
        }
    cfg = getattr(inst, "config", None)
    masked_url, url_changed = (
        sanitize.mask_url(cfg.base_url) if cfg and cfg.base_url else (None, False)
    )
    base_url_masked = bool((cfg.base_url_masked if cfg else False) or url_changed)
    warnings = sanitize.sanitize_object(cfg.warnings or []) if cfg else []
    cell = {
        "status": inst.status,
        "installed": bool(inst.detected and inst.status == "installed"),
        "version": inst.version,
        "config_status": inst.config_status,
        "provider": sanitize.redact_value(cfg.model_provider) if cfg else None,
        "model": sanitize.redact_value(cfg.model) if cfg else None,
        "base_url": masked_url,
        "base_url_masked": base_url_masked,
        "warnings": warnings if isinstance(warnings, list) else [],
    }
    if inst.error:
        cell["error"] = sanitize.sanitize_text(inst.error)
    return cell


def cmd_matrix(settings, args):
    agent_ids_fn = resolve_cli_attr("agent_ids", agent_ids)
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    matches_host_fn = resolve_cli_attr("_matches_host", _matches_host)
    matrix_cell_fn = resolve_cli_attr("_matrix_cell_compact", _matrix_cell_compact)
    is_stale_fn = resolve_cli_attr("_is_stale", _is_stale)

    known_agents = agent_ids_fn()
    if args.agent and args.agent not in known_agents:
        _emit_error(
            f"unknown agent: {args.agent}",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="matrix",
            hint=f"Known agents: {', '.join(known_agents)}",
        )
    selected_agents = [args.agent] if args.agent else known_agents

    with session_scope_fn() as s:
        q = select(models.Runtime).join(models.Host)
        if not args.include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        rts = s.execute(q).scalars().all()
        rts = [r for r in rts if matches_host_fn(r, args.host)]
        rts.sort(key=lambda r: ((r.host.name if r.host else ""), r.key or ""))

        ids = [r.id for r in rts]
        rows = (
            s.execute(
                select(models.AgentInstallation).where(
                    models.AgentInstallation.runtime_id.in_(ids)
                )
            )
            .scalars()
            .all()
            if ids
            else []
        )
        by_rt: dict[str, dict[str, models.AgentInstallation]] = {}
        for inst in rows:
            by_rt.setdefault(inst.runtime_id, {})[inst.agent_id] = inst

        installed_count = 0
        absent_count = 0
        error_count = 0
        runtime_items = []
        for rt in rts:
            cells = {}
            for aid in selected_agents:
                cell = matrix_cell_fn(by_rt.get(rt.id, {}).get(aid), rt)
                cells[aid] = cell
                if cell["installed"]:
                    installed_count += 1
                elif cell["status"] in ("error", "scan_failed"):
                    error_count += 1
                else:
                    absent_count += 1
            runtime_items.append(
                {
                    "runtime_id": rt.id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_key": rt.key,
                    "kind": rt.kind,
                    "reachable": rt.reachable,
                    "last_success_at": models.iso_utc(rt.last_success_at),
                    "stale": is_stale_fn(rt.last_success_at, settings.scan_ttl_seconds),
                    "agents": cells,
                }
            )

    _print_json(
        {
            "filters": {"agent": args.agent, "host": args.host},
            "runtimes": runtime_items,
            "summary": {
                "runtimes": len(runtime_items),
                "installed": installed_count,
                "absent": absent_count,
                "errors": error_count,
            },
        }
    )


def _sanitize_change_value(path: str, value):
    if value is None:
        return None
    if path == "base_url" or path.endswith(".base_url"):
        masked, _ = sanitize.mask_url(value)
        return masked
    return sanitize.sanitize_object(value)


def cmd_compare(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    resolve_target_fn = resolve_cli_attr("_resolve_runtime_target", _resolve_runtime_target)
    diff_mod = resolve_cli_attr("diff", diff)
    sanitize_change_fn = resolve_cli_attr("_sanitize_change_value", _sanitize_change_value)

    with session_scope_fn() as s:
        rt_a = resolve_target_fn(s, args.host_a)
        if rt_a is None:
            _emit_error(
                f"runtime not found: {args.host_a}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="compare",
            )
        rt_b = resolve_target_fn(s, args.host_b)
        if rt_b is None:
            _emit_error(
                f"runtime not found: {args.host_b}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="compare",
            )

        ia = s.execute(
            select(models.AgentInstallation).where(
                models.AgentInstallation.runtime_id == rt_a.id,
                models.AgentInstallation.agent_id == args.agent,
            )
        ).scalar_one_or_none()
        if ia is None:
            _emit_error(
                f"agent '{args.agent}' not found on {rt_a.runtime_identity}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="compare",
            )

        ib = s.execute(
            select(models.AgentInstallation).where(
                models.AgentInstallation.runtime_id == rt_b.id,
                models.AgentInstallation.agent_id == args.agent,
            )
        ).scalar_one_or_none()
        if ib is None:
            _emit_error(
                f"agent '{args.agent}' not found on {rt_b.runtime_identity}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="compare",
            )

        result = diff_mod.compare_installations(ia, ib)
        for side, rt in (("a", rt_a), ("b", rt_b)):
            result[side]["runtime"] = {
                "host": rt.host.name if rt.host else None,
                "key": rt.key,
                "kind": rt.kind,
                "collect_user": rt.collect_user,
            }
        sanitized_changes = []
        for ch in result.get("changes") or []:
            path = ch.get("path", "")
            if sanitize.is_secret_key(path.split(".")[-1]):
                continue
            sanitized_changes.append(
                {
                    "path": path,
                    "kind": ch.get("kind"),
                    "a": sanitize_change_fn(path, ch.get("a")),
                    "b": sanitize_change_fn(path, ch.get("b")),
                }
            )
        result["changes"] = sanitized_changes
        result["identical"] = not sanitized_changes

    _print_json(result)


def _compact_quota_accounts(quota: dict | None) -> list[dict]:
    if not isinstance(quota, dict):
        return []
    raw_accounts = quota.get("accounts")
    if not isinstance(raw_accounts, list):
        return []
    out = []
    for acc in raw_accounts:
        if not isinstance(acc, dict):
            continue
        out.append(
            {
                "label": sanitize.redact_value(acc.get("label") or acc.get("name")),
                "email": sanitize.redact_value(acc.get("email")),
                "plan": sanitize.redact_value(acc.get("plan")),
                "min_remaining_fraction": acc.get("min_remaining_fraction"),
            }
        )
    return out


async def _refresh_imported_quota_accounts(quota_store_mod, accounts: list[dict]) -> dict:
    refreshed: list[str] = []
    failed: list[dict[str, str | None]] = []
    for acc in accounts:
        acc_id = acc.get("id")
        if not acc_id:
            continue
        try:
            await quota_store_mod.refresh_account(acc_id)
            refreshed.append(acc_id)
        except Exception as exc:
            failed.append(
                {
                    "id": acc_id,
                    "provider": acc.get("provider"),
                    "error": sanitize.sanitize_text(str(exc)) or type(exc).__name__,
                }
            )
    return {
        "attempted": len(refreshed) + len(failed),
        "refreshed": refreshed,
        "failed": failed,
    }


def cmd_quotas(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    quota_store_mod = resolve_cli_attr("quota_store", quota_store)
    magpie_quota_mod = resolve_cli_attr("magpie_quota", magpie_quota)
    compact_accounts_fn = resolve_cli_attr("_compact_quota_accounts", _compact_quota_accounts)

    runtime_quotas = []
    with session_scope_fn() as s:
        q = select(models.Runtime).join(models.Host)
        if not args.include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        runtimes = s.execute(q).scalars().all()
        by_id = {r.id: r for r in runtimes}
        rows = (
            s.execute(
                select(models.AgentInstallation).where(
                    models.AgentInstallation.runtime_id.in_(list(by_id))
                )
            )
            .scalars()
            .all()
            if by_id
            else []
        )
        for inst in rows:
            if args.agent and inst.agent_id != args.agent:
                continue
            cfg = getattr(inst, "config", None)
            quota = getattr(cfg, "quota", None) if cfg is not None else None
            if not isinstance(quota, dict):
                continue
            accounts = quota.get("accounts") if isinstance(quota.get("accounts"), list) else []
            if not accounts:
                continue
            rt = by_id.get(inst.runtime_id)
            if rt is None:
                continue
            fractions = [
                a.get("min_remaining_fraction")
                for a in accounts
                if isinstance(a, dict)
                and isinstance(a.get("min_remaining_fraction"), (int, float))
            ]
            runtime_quotas.append(
                {
                    "agent": inst.agent_id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_id": rt.id,
                    "runtime_key": rt.key,
                    "source": sanitize.redact_value(quota.get("source")),
                    "observed_at": quota.get("observed_at"),
                    "collected_at": models.iso_utc(cfg.collected_at) if cfg else None,
                    "account_count": len(accounts),
                    "min_remaining_fraction": min(fractions) if fractions else None,
                    "accounts": compact_accounts_fn(quota),
                }
            )
    runtime_quotas.sort(key=lambda x: ((x["host"] or ""), x["runtime_key"] or "", x["agent"]))

    imported_error = None
    refresh_summary = None
    try:
        raw_imported = quota_store_mod.list_accounts()
    except ValueError as exc:
        raw_imported = []
        imported_error = sanitize.sanitize_text(str(exc))

    if getattr(args, "refresh", False) and imported_error is None:
        targets = [
            acc
            for acc in raw_imported
            if not args.agent or acc.get("agent") == args.agent or acc.get("provider") == args.agent
        ]
        refresh_summary = asyncio.run(_refresh_imported_quota_accounts(quota_store_mod, targets))
        try:
            raw_imported = quota_store_mod.list_accounts()
        except ValueError as exc:
            raw_imported = []
            imported_error = sanitize.sanitize_text(str(exc))

    imported_accounts = []
    for acc in raw_imported:
        if args.agent and acc.get("agent") != args.agent and acc.get("provider") != args.agent:
            continue
        imported_accounts.append(
            {
                "id": acc.get("id"),
                "provider": acc.get("provider"),
                "agent": acc.get("agent"),
                "label": sanitize.redact_value(acc.get("label")),
                "email": sanitize.redact_value(acc.get("email")),
                "plan": sanitize.redact_value(acc.get("plan")),
                "status": acc.get("status"),
                "credential_source": acc.get("credential_source"),
                "last_refreshed_at": acc.get("last_refreshed_at"),
                "last_checked_at": acc.get("last_checked_at"),
                "error_code": acc.get("error_code"),
                "last_error": sanitize.sanitize_text(acc.get("last_error")),
                "quota_summary": sanitize.sanitize_object(acc.get("quota_summary")),
            }
        )

    magpie_info = magpie_quota_mod.source_accounts()
    sources = {
        "magpie": {
            "available": bool(magpie_info.get("available")),
            "error": sanitize.sanitize_text(magpie_info.get("error")),
            "account_count": len(magpie_info.get("accounts") or []),
            "accounts": [
                {
                    "id": a.get("id"),
                    "label": sanitize.redact_value(a.get("label")),
                    "email": sanitize.redact_value(a.get("email")),
                    "plan": sanitize.redact_value(a.get("plan")),
                    "linked_account_id": a.get("linked_account_id"),
                }
                for a in (magpie_info.get("accounts") or [])
            ],
        }
    }

    payload = {
        "filters": {"agent": args.agent},
        "runtime_quotas": runtime_quotas,
        "imported_accounts": imported_accounts,
        "sources": sources,
    }
    if refresh_summary is not None:
        payload["refresh"] = refresh_summary
    if imported_error:
        payload["imported_accounts_error"] = imported_error
    _print_json(payload)


def _sanitize_export_payload(data: dict) -> dict:
    clean = dict(data)
    hosts_out = []
    for host_entry in data.get("hosts") or []:
        h_copy = dict(host_entry)
        rt = dict(h_copy.get("runtime") or {})
        if rt.get("last_error"):
            rt["last_error"] = sanitize.sanitize_text(rt["last_error"])
        h_copy["runtime"] = rt

        agents_out = []
        for ag in h_copy.get("agents") or []:
            ag_copy = dict(ag)
            if ag_copy.get("error"):
                ag_copy["error"] = sanitize.sanitize_text(ag_copy["error"])
            cfg = ag_copy.get("config")
            if isinstance(cfg, dict):
                cfg_copy = dict(cfg)
                raw_url = cfg_copy.get("base_url")
                if raw_url:
                    masked_url, changed = sanitize.mask_url(raw_url)
                    cfg_copy["base_url"] = masked_url
                    cfg_copy["base_url_masked"] = bool(cfg_copy.get("base_url_masked") or changed)
                for key in ("model", "provider"):
                    if cfg_copy.get(key) is not None:
                        cfg_copy[key] = sanitize.redact_value(cfg_copy[key])
                for key in ("mcp_servers", "skills", "settings", "quota", "unsupported_fields"):
                    if cfg_copy.get(key) is not None:
                        cfg_copy[key] = _sanitize_cli_struct(
                            cfg_copy[key], drop_secret_keys=True, truncate=True
                        )
                if cfg_copy.get("warnings") is not None:
                    cfg_copy["warnings"] = [
                        _redact_cli_text(w, truncate=True) if isinstance(w, str) else w
                        for w in (cfg_copy["warnings"] or [])
                    ]
                ag_copy["config"] = cfg_copy
            agents_out.append(ag_copy)
        h_copy["agents"] = agents_out
        hosts_out.append(h_copy)
    clean["hosts"] = hosts_out
    return clean


def cmd_export(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    resolve_target_fn = resolve_cli_attr("_resolve_runtime_target", _resolve_runtime_target)
    agent_ids_fn = resolve_cli_attr("agent_ids", agent_ids)
    export_mod = resolve_cli_attr("export", export)

    known_agents = agent_ids_fn()
    if args.agent and args.agent not in known_agents:
        _emit_error(
            f"unknown agent: {args.agent}",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="export",
            hint=f"Known agents: {', '.join(known_agents)}",
        )

    runtime_id = None
    if args.runtime:
        with session_scope_fn() as s:
            rt = resolve_target_fn(s, args.runtime)
            if rt is None:
                _emit_error(
                    f"runtime not found: {args.runtime}",
                    code="not_found",
                    exit_code=EXIT_USAGE,
                    json_mode=args.json,
                    command="export",
                )
            runtime_id = rt.id

    hidden = None
    if runtime_id is None:
        with session_scope_fn() as s:
            hidden = [
                r.id
                for r in s.execute(select(models.Runtime)).scalars()
                if r.host is None or not r.host.enabled
            ]

    raw = export_mod.build_export(
        runtime_id=runtime_id,
        agent_id=args.agent,
        detected_only=bool(args.detected_only),
        exclude_runtime_ids=hidden,
    )
    payload = _sanitize_export_payload(raw)

    if args.json:
        _print_json(payload)
        return

    counts = payload.get("counts") or {}
    print(
        f"Agent Fleet Export ({payload.get('schema', 'export')}, "
        f"runtimes={counts.get('runtimes', 0)}, "
        f"installations={counts.get('installations', 0)})"
    )
    for host_entry in payload.get("hosts") or []:
        rt = host_entry.get("runtime") or {}
        print(
            f"  {host_entry.get('host')}/{rt.get('key')} "
            f"({rt.get('kind')}, reachable={rt.get('reachable')})"
        )
        for ag in host_entry.get("agents") or []:
            cfg = ag.get("config") or {}
            model = cfg.get("model") or "-"
            ver = ag.get("version") or "-"
            print(f"    - {ag.get('agent')}: {ag.get('status')} version={ver} model={model}")
