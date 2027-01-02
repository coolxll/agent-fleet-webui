"""Decomposed CLI command modules for agent-fleet."""

from __future__ import annotations

from agent_fleet.cli_commands.backup_cmds import cmd_backup, cmd_restore
from agent_fleet.cli_commands.common import (
    EXIT_ERROR,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_USAGE,
    AgentFleetArgumentParser,
    _add_json_flag,
    _argv_requests_json,
    _emit_error,
    _format_command_name,
    _print_json,
    _setup,
    _suppress_stderr_logging,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import (
    _compact_quota_accounts,
    _is_stale,
    _matches_host,
    _matrix_cell_compact,
    _resolve_runtime_target,
    _sanitize_change_value,
    cmd_compare,
    cmd_matrix,
    cmd_quotas,
)
from agent_fleet.cli_commands.ops_cmds import _fmt_tokens, cmd_daemons, cmd_usage
from agent_fleet.cli_commands.parser import _ROOT_EPILOG, _build_parser
from agent_fleet.cli_commands.runtime_cmds import (
    _probe,
    _resolve_runtime,
    _result_json,
    _scan_all,
    cmd_probe,
    cmd_runtimes,
    cmd_scan,
    cmd_sync,
)
from agent_fleet.cli_commands.task_cmds import (
    cmd_tasks_create,
    cmd_tasks_deliver,
    cmd_tasks_list,
)

__all__ = [
    "AgentFleetArgumentParser",
    "EXIT_ERROR",
    "EXIT_INTERRUPTED",
    "EXIT_OK",
    "EXIT_USAGE",
    "_ROOT_EPILOG",
    "_add_json_flag",
    "_argv_requests_json",
    "_build_parser",
    "_compact_quota_accounts",
    "_emit_error",
    "_fmt_tokens",
    "_format_command_name",
    "_is_stale",
    "_matches_host",
    "_matrix_cell_compact",
    "_print_json",
    "_probe",
    "_resolve_runtime",
    "_resolve_runtime_target",
    "_result_json",
    "_sanitize_change_value",
    "_scan_all",
    "_setup",
    "_suppress_stderr_logging",
    "cmd_backup",
    "cmd_compare",
    "cmd_daemons",
    "cmd_matrix",
    "cmd_probe",
    "cmd_quotas",
    "cmd_restore",
    "cmd_runtimes",
    "cmd_scan",
    "cmd_sync",
    "cmd_tasks_create",
    "cmd_tasks_deliver",
    "cmd_tasks_list",
    "cmd_usage",
    "resolve_cli_attr",
]
