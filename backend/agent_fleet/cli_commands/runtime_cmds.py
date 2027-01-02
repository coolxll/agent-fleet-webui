"""Inventory sync, runtime listing, live probing, and fleet scan CLI commands."""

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
from agent_fleet.db import session_scope
from agent_fleet.services import persist
from agent_fleet.services.inventory_sync import add_local_runtime, sync_inventory
from agent_fleet.services.scanner import scan_runtime, to_ref


def cmd_sync(settings, args):
    sync_inventory_fn = resolve_cli_attr("sync_inventory", sync_inventory)
    add_local_runtime_fn = resolve_cli_attr("add_local_runtime", add_local_runtime)
    out = sync_inventory_fn(settings)
    if settings.include_local_runtime:
        add_local_runtime_fn(settings)
    _print_json(out)


def cmd_runtimes(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    with session_scope_fn() as s:
        rows = s.execute(select(models.Runtime)).scalars().all()
        rows.sort(key=lambda r: ((r.host.name if r.host else ""), r.key or ""))
        if args.json:
            items = [
                {
                    "id": r.id,
                    "host": r.host.name if r.host else None,
                    "key": r.key,
                    "kind": r.kind,
                    "transport": r.transport,
                    "target": r.ssh_alias or r.ssh_host or None,
                    "ssh_alias": r.ssh_alias,
                    "ssh_host": r.ssh_host,
                    "enabled": bool(r.enabled),
                    "host_enabled": bool(r.host.enabled) if r.host else None,
                    "reachable": r.reachable,
                    "last_scan_at": models.iso_utc(r.last_scan_at),
                    "last_success_at": models.iso_utc(r.last_success_at),
                }
                for r in rows
            ]
            _print_json({"count": len(items), "runtimes": items})
            return

        for r in rows:
            host_name = r.host.name if r.host else "?"
            print(
                f"{r.id}  {host_name}/{r.key:<16} kind={r.kind:<8} "
                f"transport={r.transport:<6} target={r.ssh_alias or r.ssh_host or '-'}"
                f" enabled={r.enabled}"
            )


def _resolve_runtime(args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    to_ref_fn = resolve_cli_attr("to_ref", to_ref)
    with session_scope_fn() as s:
        rows = s.execute(select(models.Runtime)).scalars().all()
        for r in rows:
            if r.id == args.target:
                return to_ref_fn(r)
        for r in rows:
            if r.host and r.host.name == args.target and r.key == (args.key or "native"):
                return to_ref_fn(r)
    return None


async def _probe(ref, settings):
    scan_runtime_fn = resolve_cli_attr("scan_runtime", scan_runtime)
    return await scan_runtime_fn(ref, settings)


def cmd_probe(settings, args):
    resolve_runtime_fn = resolve_cli_attr("_resolve_runtime", _resolve_runtime)
    probe_fn = resolve_cli_attr("_probe", _probe)
    result_json_fn = resolve_cli_attr("_result_json", _result_json)
    ref = resolve_runtime_fn(args)
    if ref is None:
        _emit_error(
            f"runtime not found: {args.target}",
            code="not_found",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="probe",
        )
    result = asyncio.run(probe_fn(ref, settings))
    _print_json(result_json_fn(result))


def _result_json(result):
    agents_out = []
    for a in result.agents:
        masked_url, _ = (
            sanitize.mask_url(a.config.base_url) if a.config.base_url else (None, False)
        )
        agents_out.append(
            {
                "agent": a.agent_id,
                "status": a.detection.status,
                "detected": a.detection.detected,
                "version": a.detection.version,
                "exec_path": a.detection.exec_path,
                "install_method": a.detection.install_method,
                "config_status": a.config.parse_status,
                "model": sanitize.redact_value(a.config.model),
                "provider": sanitize.redact_value(a.config.model_provider),
                "base_url": masked_url,
                "mcp": sanitize.sanitize_object(a.config.mcp_servers),
                "skills": sanitize.sanitize_object(a.config.skills),
                "warnings": sanitize.sanitize_object(a.config.warnings or []),
                "sources": [
                    {"path": s.path, "status": s.status, "size": s.size} for s in a.sources
                ],
            }
        )
    return {
        "runtime_id": result.runtime_id,
        "ok": result.ok,
        "error": sanitize.sanitize_text(result.error) if result.error else None,
        "kind": result.kind,
        "os": result.os_name,
        "arch": result.arch,
        "user": result.user,
        "duration_ms": result.duration_ms,
        "wsl_distros": result.wsl_distros,
        "agents": agents_out,
    }


async def _scan_all(settings, refs):
    scan_runtime_fn = resolve_cli_attr("scan_runtime", scan_runtime)
    persist_mod = resolve_cli_attr("persist", persist)
    sem = asyncio.Semaphore(settings.scan_concurrency)

    async def one(ref):
        async with sem:
            res = await scan_runtime_fn(ref, settings)
            persist_mod.persist_result(ref.id, res, None, settings)
            return ref, res

    return await asyncio.gather(*[one(r) for r in refs])


def cmd_scan(settings, args):
    session_scope_fn = resolve_cli_attr("session_scope", session_scope)
    to_ref_fn = resolve_cli_attr("to_ref", to_ref)
    scan_all_fn = resolve_cli_attr("_scan_all", _scan_all)
    result_json_fn = resolve_cli_attr("_result_json", _result_json)
    with session_scope_fn() as s:
        rows = s.execute(select(models.Runtime)).scalars().all()
        refs = [to_ref_fn(r) for r in rows if r.enabled]
        if args.runtime:
            refs = [r for r in refs if r.id == args.runtime]
        if args.host:
            refs = [r for r in refs if r.host_name == args.host]
    if not refs:
        _emit_error(
            "no matching runtimes",
            code="not_found",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="scan",
        )
    results = asyncio.run(scan_all_fn(settings, refs))
    if args.json:
        items = [
            {
                "host": ref.host_name,
                "runtime_key": ref.key,
                **result_json_fn(res),
            }
            for ref, res in results
        ]
        _print_json(
            {
                "filters": {"runtime": args.runtime, "host": args.host},
                "count": len(items),
                "ok": all(item["ok"] for item in items),
                "results": items,
            }
        )
        return

    for ref, res in results:
        safe_err = sanitize.sanitize_text(res.error) if res.error else ""
        print(f"--- {ref.host_name}/{ref.key} ok={res.ok} {res.duration_ms}ms {safe_err}")
        _print_json(result_json_fn(res))
