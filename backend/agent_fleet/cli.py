"""Command line entry point facade for ``agent-fleet`` (delegates to ``agent_fleet.cli_commands``)."""

from __future__ import annotations

from agent_fleet import models as models
from agent_fleet.adapters import sanitize as sanitize
from agent_fleet.adapters.registry import agent_ids as agent_ids
from agent_fleet.cli_commands import (
    EXIT_ERROR, EXIT_INTERRUPTED, EXIT_OK, EXIT_USAGE,
    AgentFleetArgumentParser, _ROOT_EPILOG,
    _add_json_flag, _argv_requests_json, _build_parser, _compact_quota_accounts,
    _emit_error, _fmt_tokens, _format_command_name, _is_stale, _matches_host,
    _matrix_cell_compact, _print_json, _probe, _resolve_runtime,
    _resolve_runtime_target, _result_json, _sanitize_change_value, _scan_all,
    _setup, _suppress_stderr_logging,
    cmd_attention, cmd_backup, cmd_compare, cmd_daemons, cmd_export, cmd_matrix,
    cmd_probe, cmd_quotas, cmd_restore, cmd_runtimes, cmd_scan,
    cmd_sessions_list, cmd_sessions_pin, cmd_sessions_resume, cmd_sessions_transcript,
    cmd_sync, cmd_tasks_cancel, cmd_tasks_create, cmd_tasks_deliver,
    cmd_tasks_handoff_preview, cmd_tasks_list, cmd_tasks_recover, cmd_tasks_show,
    cmd_tasks_update, cmd_updates, cmd_usage,
)
from agent_fleet.db import (
    create_all as create_all,
    init_engine as init_engine,
    session_scope as session_scope,
)
from agent_fleet.services import (
    attention_service as attention_service,
    delivery_service as delivery_service,
    diff as diff,
    export as export,
    herdr_service as herdr_service,
    magpie_quota as magpie_quota,
    paseo_service as paseo_service,
    persist as persist,
    quota_providers as quota_providers,
    quota_store as quota_store,
    session_service as session_service,
    task_service as task_service,
    updates as updates,
    usage_service as usage_service,
)
from agent_fleet.services.backup_service import create_backup as create_backup
from agent_fleet.services.inventory_sync import (
    add_local_runtime as add_local_runtime,
    sync_inventory as sync_inventory,
)
from agent_fleet.services.restore_service import (
    BackupValidationError as BackupValidationError,
    DatabaseActiveError as DatabaseActiveError,
    RestoreError as RestoreError,
    SchemaIncompatibleError as SchemaIncompatibleError,
    check_target_offline as check_target_offline,
    restore_database as restore_database,
)
from agent_fleet.services.scanner import scan_runtime as scan_runtime, to_ref as to_ref
from agent_fleet.settings import get_settings

__all__ = [
    "AgentFleetArgumentParser", "EXIT_ERROR", "EXIT_INTERRUPTED", "EXIT_OK", "EXIT_USAGE",
    "_ROOT_EPILOG", "_add_json_flag", "_argv_requests_json", "_build_parser",
    "_compact_quota_accounts", "_emit_error", "_fmt_tokens", "_format_command_name",
    "_is_stale", "_matches_host", "_matrix_cell_compact", "_print_json", "_probe",
    "_resolve_runtime", "_resolve_runtime_target", "_result_json", "_sanitize_change_value",
    "_scan_all", "_setup", "_suppress_stderr_logging",
    "cmd_attention", "cmd_backup", "cmd_compare", "cmd_daemons", "cmd_export", "cmd_matrix",
    "cmd_probe", "cmd_quotas", "cmd_restore", "cmd_runtimes", "cmd_scan",
    "cmd_sessions_list", "cmd_sessions_pin", "cmd_sessions_resume", "cmd_sessions_transcript",
    "cmd_sync", "cmd_tasks_cancel", "cmd_tasks_create", "cmd_tasks_deliver",
    "cmd_tasks_handoff_preview", "cmd_tasks_list", "cmd_tasks_recover", "cmd_tasks_show",
    "cmd_tasks_update", "cmd_updates", "cmd_usage", "main",
]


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
