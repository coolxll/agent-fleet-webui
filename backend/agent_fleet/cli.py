"""Command line entry point.

  agent-fleet [--json] sync
  agent-fleet [--json] runtimes
  agent-fleet [--json] probe <runtime-id-or-host> [--key KEY]
  agent-fleet [--json] scan [--runtime ID] [--host NAME]
  agent-fleet [--json] matrix [--agent NAME] [--host NAME] [--include-disabled]
  agent-fleet [--json] compare <host_a> <host_b> --agent NAME
  agent-fleet [--json] quotas [--agent NAME] [--include-disabled]
  agent-fleet [--json] usage [--days N] [--host NAME] [--provider NAME] [--model NAME] [--agent NAME] [--sync] [--sync-days N] [--include-disabled]
  agent-fleet [--json] tasks list [--status STATUS]
  agent-fleet [--json] tasks create --title TITLE [--description TEXT] [--target-host HOST] [--agent NAME] [--project-path PATH] [--status STATUS]
  agent-fleet [--json] tasks deliver --expected-sha SHA [--mode local-ff|pr-squash|pr-merge|pr-rebase] [--task-id ID] [--repo PATH] [--branch BRANCH] [--target-branch BRANCH] [--expected-base-sha SHA] [--remote-host HOST] [--remote-repo PATH] [--pr NUM] [--github-repo OWNER/REPO] [--delete-branch] [--dry-run]
  agent-fleet [--json] daemons [--host NAME] [--include-disabled]
  agent-fleet [--json] backup [--output-dir DIR] [--filename NAME] [--overwrite]
  agent-fleet [--json] restore <backup-path> [--target-db PATH] [--force]
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from functools import partial
import json
import logging
from pathlib import Path
import sys
from typing import NoReturn

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.adapters import sanitize
from agent_fleet.adapters.registry import agent_ids
from agent_fleet.db import create_all, init_engine, session_scope
from agent_fleet.herdr_models import HerdrObservation
from agent_fleet.paseo_models import PaseoObservation
from agent_fleet.services import delivery_service, diff, magpie_quota, persist, quota_store, task_service, usage_service
from agent_fleet.services.backup_service import create_backup
from agent_fleet.services.inventory_sync import add_local_runtime, sync_inventory
from agent_fleet.services.restore_service import (
    BackupValidationError,
    DatabaseActiveError,
    RestoreError,
    SchemaIncompatibleError,
    check_target_offline,
    restore_database,
)
from agent_fleet.services.scanner import scan_runtime, to_ref
from agent_fleet.settings import get_settings
from agent_fleet.task_models import FleetTask, TaskStage

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


def _argv_requests_json(argv: list[str] | None) -> bool:
    tokens = list(sys.argv[1:] if argv is None else argv)
    for tok in tokens:
        if tok == "--":
            break
        if tok == "--json":
            return True
    return False


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


@contextmanager
def _suppress_stderr_logging(enabled: bool):
    """Prevent module loggers / logging.lastResort from polluting stderr under --json."""
    if not enabled:
        yield
        return
    prev_disable = logging.root.manager.disable
    logging.disable(logging.CRITICAL + 100)
    try:
        yield
    finally:
        logging.disable(prev_disable)


def _format_command_name(args) -> str:
    if args.cmd == "tasks" and getattr(args, "tasks_cmd", None):
        return f"tasks {args.tasks_cmd}"
    return args.cmd


def _emit_error(
    message: str,
    *,
    code: str,
    exit_code: int,
    json_mode: bool,
    command: str | None = None,
    hint: str | None = None,
    usage: str | None = None,
    details: dict[str, object] | None = None,
) -> NoReturn:
    safe_message = sanitize.sanitize_text(message) or "command failed"
    if json_mode:
        err: dict[str, object] = {
            "code": code,
            "message": safe_message,
            "exit_code": exit_code,
        }
        if command:
            err["command"] = command
        if hint:
            err["hint"] = hint
        if usage:
            err["usage"] = usage.strip()
        if details:
            err["details"] = details
        print(
            json.dumps({"ok": False, "error": err}, indent=2, ensure_ascii=False),
            file=sys.stderr,
        )
    else:
        print(f"Error: {safe_message}", file=sys.stderr)
        if hint:
            print(f"Hint: {hint}", file=sys.stderr)
    raise SystemExit(exit_code)


class AgentFleetArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that emits structured JSON errors to stderr under --json."""

    def __init__(self, *args, json_mode: bool = False, **kwargs):
        self._json_mode = json_mode
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        if self._json_mode:
            _emit_error(
                message,
                code="invalid_arguments",
                exit_code=EXIT_USAGE,
                json_mode=True,
                command=self.prog,
                usage=self.format_usage(),
            )
        super().error(message)


def _add_json_flag(parser: argparse.ArgumentParser, *, is_root: bool = False) -> None:
    kwargs: dict[str, object] = {
        "action": "store_true",
        "dest": "json",
        "help": "Emit pure JSON to stdout and structured JSON errors to stderr",
    }
    if is_root:
        kwargs["default"] = False
    else:
        kwargs["default"] = argparse.SUPPRESS
    parser.add_argument("--json", **kwargs)


def _setup():
    settings = get_settings()
    init_engine(settings.db_path)
    create_all()
    return settings


def cmd_sync(settings, args):
    out = sync_inventory(settings)
    if settings.include_local_runtime:
        add_local_runtime(settings)
    _print_json(out)


def cmd_runtimes(settings, args):
    with session_scope() as s:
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
    with session_scope() as s:
        rows = s.execute(select(models.Runtime)).scalars().all()
        for r in rows:
            if r.id == args.target:
                return to_ref(r)
        for r in rows:
            if r.host and r.host.name == args.target and r.key == (args.key or "native"):
                return to_ref(r)
    return None


async def _probe(ref, settings):
    return await scan_runtime(ref, settings)


def cmd_probe(settings, args):
    ref = _resolve_runtime(args)
    if ref is None:
        _emit_error(
            f"runtime not found: {args.target}",
            code="not_found",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="probe",
        )
    result = asyncio.run(_probe(ref, settings))
    _print_json(_result_json(result))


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
    sem = asyncio.Semaphore(settings.scan_concurrency)

    async def one(ref):
        async with sem:
            res = await scan_runtime(ref, settings)
            persist.persist_result(ref.id, res, None, settings)
            return ref, res

    return await asyncio.gather(*[one(r) for r in refs])


def cmd_scan(settings, args):
    with session_scope() as s:
        rows = s.execute(select(models.Runtime)).scalars().all()
        refs = [to_ref(r) for r in rows if r.enabled]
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
    results = asyncio.run(_scan_all(settings, refs))
    if args.json:
        items = [
            {
                "host": ref.host_name,
                "runtime_key": ref.key,
                **_result_json(res),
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
        _print_json(_result_json(res))


def cmd_backup(settings, args):
    try:
        meta = create_backup(
            src_path=settings.db_path,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            filename=args.filename,
            overwrite=args.overwrite,
            settings=settings,
        )
        _print_json(meta)
    except FileExistsError as e:
        _emit_error(
            str(e),
            code="already_exists",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
            hint="Pass --overwrite to replace the existing backup file.",
        )
    except FileNotFoundError as e:
        _emit_error(
            str(e),
            code="not_found",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )
    except PermissionError as e:
        _emit_error(
            str(e),
            code="permission_denied",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )
    except RuntimeError as e:
        _emit_error(
            str(e),
            code="backup_failed",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )


def cmd_restore(settings, args):
    steps: list[str] = []

    def _progress(msg: str):
        if args.json:
            steps.append(msg)
        else:
            print(f"[*] {msg}", file=sys.stderr)

    target_path = Path(args.target_db).resolve() if args.target_db else settings.db_path.resolve()
    force = args.force

    if target_path.exists():
        is_offline, reason = check_target_offline(target_path, settings=settings)
        if not is_offline and not force:
            if args.json:
                _emit_error(
                    f"Target database appears to be active: {reason}",
                    code="database_active",
                    exit_code=EXIT_ERROR,
                    json_mode=True,
                    command="restore",
                    hint="Stop the server or pass --force to override active database checks.",
                )
            print(f"Warning: Target database appears to be active: {reason}", file=sys.stderr)
            if sys.stdin.isatty():
                try:
                    ans = (
                        input(
                            "Target database may be active. Force restore and replace anyway? [y/N]: "
                        )
                        .strip()
                        .lower()
                    )
                    if ans in ("y", "yes"):
                        force = True
                    else:
                        print("Restore aborted by user.", file=sys.stderr)
                        raise SystemExit(EXIT_ERROR)
                except (EOFError, KeyboardInterrupt):
                    print("\nRestore aborted.", file=sys.stderr)
                    raise SystemExit(EXIT_ERROR)
            else:
                print(
                    "Error: Target database is active. Pass --force to override in non-interactive mode.",
                    file=sys.stderr,
                )
                raise SystemExit(EXIT_ERROR)

    try:
        result = restore_database(
            backup_path=args.backup_path,
            target_path=target_path,
            force=force,
            settings=settings,
            progress_callback=_progress,
        )
        if args.json:
            _print_json({**result, "steps": steps})
        else:
            _print_json(result)
    except DatabaseActiveError as e:
        _emit_error(
            str(e),
            code="database_active",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
            hint="Stop the server or pass --force to override active database checks.",
        )
    except BackupValidationError as e:
        _emit_error(
            str(e),
            code="backup_invalid",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except SchemaIncompatibleError as e:
        _emit_error(
            str(e),
            code="schema_incompatible",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except FileNotFoundError as e:
        _emit_error(
            str(e),
            code="not_found",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except (RestoreError, ValueError, RuntimeError) as e:
        _emit_error(
            str(e),
            code="restore_failed",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )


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
    known_agents = agent_ids()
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

    with session_scope() as s:
        q = select(models.Runtime).join(models.Host)
        if not args.include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        rts = s.execute(q).scalars().all()
        rts = [r for r in rts if _matches_host(r, args.host)]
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
                cell = _matrix_cell_compact(by_rt.get(rt.id, {}).get(aid), rt)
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
                    "stale": _is_stale(rt.last_success_at, settings.scan_ttl_seconds),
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
    with session_scope() as s:
        rt_a = _resolve_runtime_target(s, args.host_a)
        if rt_a is None:
            _emit_error(
                f"runtime not found: {args.host_a}",
                code="not_found",
                exit_code=EXIT_USAGE,
                json_mode=args.json,
                command="compare",
            )
        rt_b = _resolve_runtime_target(s, args.host_b)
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

        result = diff.compare_installations(ia, ib)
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
                    "a": _sanitize_change_value(path, ch.get("a")),
                    "b": _sanitize_change_value(path, ch.get("b")),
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


def cmd_quotas(settings, args):
    runtime_quotas = []
    with session_scope() as s:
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
                    "accounts": _compact_quota_accounts(quota),
                }
            )
    runtime_quotas.sort(key=lambda x: ((x["host"] or ""), x["runtime_key"] or "", x["agent"]))

    imported_error = None
    imported_accounts = []
    try:
        raw_imported = quota_store.list_accounts()
    except ValueError as exc:
        raw_imported = []
        imported_error = sanitize.sanitize_text(str(exc))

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

    magpie_info = magpie_quota.source_accounts()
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
    if imported_error:
        payload["imported_accounts_error"] = imported_error
    _print_json(payload)


def cmd_tasks_list(settings, args):
    with session_scope() as s:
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

    created = task_service.create_task(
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
        result = delivery_service.deliver(payload)
    except delivery_service.DeliveryError as exc:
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


def cmd_daemons(settings, args):
    now = models.utcnow()
    with session_scope() as s:
        q = select(models.Runtime).join(models.Host).order_by(models.Host.name, models.Runtime.key)
        if not args.include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        runtimes = [r for r in s.execute(q).scalars().all() if _matches_host(r, args.host)]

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
    if args.days is not None and (args.days < 0 or args.days > 365):
        _emit_error(
            "--days must be between 0 (all-time) and 365",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="usage",
        )
    if args.sync_days < 1 or args.sync_days > usage_service.MAX_SYNC_DAYS:
        _emit_error(
            f"--sync-days must be between 1 and {usage_service.MAX_SYNC_DAYS}",
            code="invalid_arguments",
            exit_code=EXIT_USAGE,
            json_mode=args.json,
            command="usage",
        )

    sync_result = None
    if args.sync:
        sync_result = asyncio.run(
            usage_service.sync_usage(
                days=args.sync_days,
                include_disabled=args.include_disabled,
            )
        )

    summary = usage_service.get_usage_summary(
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


_ROOT_EPILOG = """\
Examples:
  agent-fleet runtimes --json
  agent-fleet matrix --agent codex --json
  agent-fleet compare local-controller linux-srv-01 --agent claude --json
  agent-fleet quotas --agent codex --json
  agent-fleet usage --days 7 --json
  agent-fleet usage --sync --days 7 --json
  agent-fleet daemons --host linux-srv-01 --json
  agent-fleet tasks list --status todo --json
  agent-fleet tasks create --title "Audit drift" --target-host linux-srv-01 --agent codex --json
  agent-fleet scan --host linux-srv-01 --json
  agent-fleet backup --output-dir ./backups --json
  agent-fleet restore ./backups/fleet_backup.db --force --json

Exit codes:
  0   Success
  1   Runtime, storage, or state error (e.g. active DB, backup/restore failure)
  2   Invalid CLI arguments, validation error, or unknown selector/target
  130 Interrupted (SIGINT)
"""


def _build_parser(*, json_mode: bool) -> AgentFleetArgumentParser:
    subparser_cls = partial(AgentFleetArgumentParser, json_mode=json_mode)
    p = AgentFleetArgumentParser(
        prog="agent-fleet",
        description="Inspect and manage multi-machine AI coding agents with sanitized JSON output.",
        epilog=_ROOT_EPILOG,
        json_mode=json_mode,
    )
    _add_json_flag(p, is_root=True)
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=subparser_cls)

    sy = sub.add_parser(
        "sync",
        help="Sync host inventory from configured sources into SQLite",
        epilog="Examples:\n  agent-fleet sync --json",
    )
    _add_json_flag(sy)
    sy.set_defaults(fn=cmd_sync)

    rt = sub.add_parser(
        "runtimes",
        help="List known runtimes from local SQLite inventory",
        epilog="Examples:\n  agent-fleet runtimes\n  agent-fleet runtimes --json",
    )
    _add_json_flag(rt)
    rt.set_defaults(fn=cmd_runtimes)

    pr = sub.add_parser(
        "probe",
        help="Run a one-off live probe on a runtime without persisting",
        epilog=(
            "Examples:\n"
            "  agent-fleet probe linux-srv-01 --json\n"
            "  agent-fleet probe workstation-01 --key wsl --json"
        ),
    )
    pr.add_argument("target", help="Runtime id or host name")
    pr.add_argument("--key", default="native", help="Runtime key when target is a host name")
    _add_json_flag(pr)
    pr.set_defaults(fn=cmd_probe)

    sc = sub.add_parser(
        "scan",
        help="Run live probes and persist snapshots into SQLite",
        epilog=(
            "Examples:\n"
            "  agent-fleet scan --host linux-srv-01 --json\n"
            "  agent-fleet scan --runtime <runtime-id> --json"
        ),
    )
    sc.add_argument("--runtime", help="Filter to a single runtime id")
    sc.add_argument("--host", help="Filter to a single host name")
    _add_json_flag(sc)
    sc.set_defaults(fn=cmd_scan)

    mx = sub.add_parser(
        "matrix",
        help="Compact sanitized JSON summary of agents x machines",
        epilog=(
            "Examples:\n"
            "  agent-fleet matrix --json\n"
            "  agent-fleet matrix --agent codex --host linux-srv-01 --json"
        ),
    )
    mx.add_argument("--agent", default=None, help="Filter to a single agent id")
    mx.add_argument("--host", default=None, help="Filter to a host name, host/key, or runtime id")
    mx.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    _add_json_flag(mx)
    mx.set_defaults(fn=cmd_matrix)

    cp = sub.add_parser(
        "compare",
        help="Field-level sanitized diff of the same agent across two machines",
        epilog=(
            "Examples:\n"
            "  agent-fleet compare local-controller linux-srv-01 --agent claude --json\n"
            "  agent-fleet compare workstation-01 workstation-02/wsl --agent codex --json"
        ),
    )
    cp.add_argument("host_a", help="First host name, host/key, or runtime id")
    cp.add_argument("host_b", help="Second host name, host/key, or runtime id")
    cp.add_argument("--agent", required=True, help="Agent id to compare")
    _add_json_flag(cp)
    cp.set_defaults(fn=cmd_compare)

    qt = sub.add_parser(
        "quotas",
        help="Sanitized JSON summary of quota sources and latest readings",
        epilog=(
            "Examples:\n"
            "  agent-fleet quotas --json\n"
            "  agent-fleet quotas --agent codex --json"
        ),
    )
    qt.add_argument("--agent", default=None, help="Filter to a single agent/provider id")
    qt.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    _add_json_flag(qt)
    qt.set_defaults(fn=cmd_quotas)

    us = sub.add_parser(
        "usage",
        help="Aggregated multi-host Magpie token and request usage statistics",
        epilog=(
            "Examples:\n"
            "  agent-fleet usage --days 7 --json\n"
            "  agent-fleet usage --sync --days 7 --json\n"
            "  agent-fleet usage --host corp172-dev --days 30 --json"
        ),
    )
    us.add_argument("--days", type=int, default=7, help="Lookback window in days (default: 7; 0 = all-time)")
    us.add_argument("--host", default=None, help="Filter to a host name, host/key, or runtime id")
    us.add_argument("--provider", default=None, help="Filter to a single provider")
    us.add_argument("--model", default=None, help="Filter to a single model")
    us.add_argument("--agent", default=None, help="Filter to a single client agent")
    us.add_argument("--sync", action="store_true", help="Sync fresh usage.jsonl aggregates from fleet machines first")
    us.add_argument(
        "--sync-days",
        type=int,
        default=usage_service.DEFAULT_SYNC_DAYS,
        help=f"Lookback window in days when --sync is used (default: {usage_service.DEFAULT_SYNC_DAYS}, max: {usage_service.MAX_SYNC_DAYS})",
    )
    us.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    _add_json_flag(us)
    us.set_defaults(fn=cmd_usage)

    tk = sub.add_parser(
        "tasks",
        help="Inspect, create, and deliver task board items",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks list --status todo --json\n"
            '  agent-fleet tasks create --title "Fix lock" --target-host linux-srv-01 --json\n'
            "  agent-fleet tasks deliver --repo /path/to/repo --branch feat/fix --expected-sha <40-hex> --mode local-ff --dry-run --json"
        ),
    )
    _add_json_flag(tk)
    tk_sub = tk.add_subparsers(dest="tasks_cmd", required=True, parser_class=subparser_cls)

    tk_list = tk_sub.add_parser(
        "list",
        help="List task board items",
        epilog="Examples:\n  agent-fleet tasks list --json\n  agent-fleet tasks list --status todo --json",
    )
    tk_list.add_argument(
        "--status", choices=task_service.STATUSES, default=None, help="Filter by status"
    )
    _add_json_flag(tk_list)
    tk_list.set_defaults(fn=cmd_tasks_list)

    tk_create = tk_sub.add_parser(
        "create",
        help="Create a task board item",
        epilog=(
            "Examples:\n"
            '  agent-fleet tasks create --title "Fix auth race" --target-host linux-srv-01 --agent codex --json'
        ),
    )
    tk_create.add_argument("--title", required=True, help="Task title")
    tk_create.add_argument("--description", default="", help="Task description / goal")
    tk_create.add_argument("--target-host", default=None, help="Intended target host name")
    tk_create.add_argument("--agent", default=None, help="Intended agent id")
    tk_create.add_argument("--project-path", default="", help="Project working directory path")
    tk_create.add_argument(
        "--status", choices=task_service.STATUSES, default="todo", help="Initial task status"
    )
    _add_json_flag(tk_create)
    tk_create.set_defaults(fn=cmd_tasks_create)

    tk_deliver = tk_sub.add_parser(
        "deliver",
        help="Run SHA-locked local fast-forward or GitHub PR delivery gate",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks deliver --repo /path/to/repo --branch feat/x --expected-sha <40-hex> --mode local-ff --dry-run --json\n"
            "  agent-fleet tasks deliver --task-id <id> --remote-host corp172-dev --remote-repo /workspace/repo --branch feat/x --expected-sha <40-hex> --mode local-ff --json\n"
            "  agent-fleet tasks deliver --task-id <id> --repo /path/to/repo --pr 42 --expected-sha <40-hex> --mode pr-squash --delete-branch --json"
        ),
    )
    tk_deliver.add_argument("--task-id", default=None, help="Optional FleetTask id to attach delivery evidence to")
    tk_deliver.add_argument("--repo", default=None, help="Local Git repository path (falls back to task project_path)")
    tk_deliver.add_argument("--branch", default=None, help="Source branch name to fetch, verify, or delete")
    tk_deliver.add_argument(
        "--target-branch",
        default=None,
        help="Expected local checked-out branch (local-ff) or PR base branch (pr-*)",
    )
    tk_deliver.add_argument("--expected-sha", required=True, help="Full 40-char commit SHA to lock delivery against")
    tk_deliver.add_argument(
        "--expected-base-sha",
        default=None,
        help="Optional 40-char base commit SHA for local HEAD drift and ancestor verification",
    )
    tk_deliver.add_argument("--remote-host", default=None, help="Optional SSH host/alias to fetch branch from")
    tk_deliver.add_argument(
        "--remote-repo",
        default=None,
        help="Remote repository path on --remote-host (e.g. /workspace/my-repo)",
    )
    tk_deliver.add_argument(
        "--mode",
        choices=(
            "local-ff",
            "local_ff",
            "pr-squash",
            "pr_squash",
            "pr-merge",
            "pr_merge",
            "pr-rebase",
            "pr_rebase",
        ),
        default="local-ff",
        help="Delivery mode (default: local-ff)",
    )
    tk_deliver.add_argument("--pr", type=int, default=None, help="GitHub Pull Request number (required for pr-* modes)")
    tk_deliver.add_argument(
        "--github-repo",
        default=None,
        help="GitHub owner/repo override (auto-detected from --repo origin remote if omitted)",
    )
    tk_deliver.add_argument(
        "--delete-branch",
        action="store_true",
        help="Delete remote source branch after confirmed PR merge (idempotent if already deleted)",
    )
    tk_deliver.add_argument(
        "--dry-run",
        action="store_true",
        help="Read-only preflight check (verifies SHA, clean tree, and PR state without mutating Git/GitHub/DB)",
    )
    tk_deliver.add_argument(
        "--timeout",
        type=int,
        default=delivery_service.DEFAULT_COMMAND_TIMEOUT_S,
        help=f"Hard timeout per git/gh/ssh command in seconds (default: {delivery_service.DEFAULT_COMMAND_TIMEOUT_S})",
    )
    _add_json_flag(tk_deliver)
    tk_deliver.set_defaults(fn=cmd_tasks_deliver)

    dm = sub.add_parser(
        "daemons",
        help="Cached JSON summary of Herdr and Paseo daemon observations",
        epilog=(
            "Examples:\n"
            "  agent-fleet daemons --json\n"
            "  agent-fleet daemons --host linux-srv-01 --json"
        ),
    )
    dm.add_argument("--host", default=None, help="Filter to a host name, host/key, or runtime id")
    dm.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    _add_json_flag(dm)
    dm.set_defaults(fn=cmd_daemons)

    bk = sub.add_parser(
        "backup",
        help="Create consistent SQLite backup with integrity check",
        epilog=(
            "Examples:\n"
            "  agent-fleet backup --json\n"
            "  agent-fleet backup --output-dir ./backups --filename daily.db --overwrite --json"
        ),
    )
    bk.add_argument(
        "--output-dir", default=None, help="Output directory for backup (default: data/backups/)"
    )
    bk.add_argument(
        "--filename",
        default=None,
        help="Custom filename for the backup (default: fleet_backup_YYYYMMDD_HHMMSS.db)",
    )
    bk.add_argument("--overwrite", action="store_true", help="Overwrite existing backup files")
    _add_json_flag(bk)
    bk.set_defaults(fn=cmd_backup)

    rs = sub.add_parser(
        "restore",
        help="Restore SQLite database from verified backup with rollback safety",
        epilog=(
            "Examples:\n"
            "  agent-fleet restore ./backups/fleet_backup.db --json\n"
            "  agent-fleet restore ./backups/fleet_backup.db --target-db ./data/fleet.db --force --json"
        ),
    )
    rs.add_argument("backup_path", help="Path to backup SQLite database file (.db)")
    rs.add_argument(
        "--target-db",
        default=None,
        help="Target SQLite database path (default: configured db_path)",
    )
    rs.add_argument(
        "--force",
        action="store_true",
        help="Bypass target database offline and active WAL checks",
    )
    _add_json_flag(rs)
    rs.set_defaults(fn=cmd_restore)

    return p


def main(argv=None):
    json_mode = _argv_requests_json(argv)
    p = _build_parser(json_mode=json_mode)
    args = p.parse_args(argv)
    args.json = bool(getattr(args, "json", False))

    with _suppress_stderr_logging(args.json):
        try:
            if args.cmd in ("backup", "restore"):
                settings = get_settings()
            else:
                settings = _setup()
            args.fn(settings, args)
        except SystemExit:
            raise
        except KeyboardInterrupt:
            _emit_error(
                "Interrupted by user",
                code="interrupted",
                exit_code=EXIT_INTERRUPTED,
                json_mode=args.json,
                command=_format_command_name(args),
            )
        except Exception as exc:
            _emit_error(
                str(exc),
                code="internal_error",
                exit_code=EXIT_ERROR,
                json_mode=args.json,
                command=_format_command_name(args),
            )


if __name__ == "__main__":
    main()
