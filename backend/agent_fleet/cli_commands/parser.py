"""Argument parser definition for the agent-fleet CLI."""

from __future__ import annotations

from functools import partial

from agent_fleet.cli_commands.backup_cmds import cmd_backup, cmd_restore
from agent_fleet.cli_commands.common import (
    AgentFleetArgumentParser,
    _add_json_flag,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import cmd_compare, cmd_matrix, cmd_quotas
from agent_fleet.cli_commands.ops_cmds import cmd_daemons, cmd_usage
from agent_fleet.cli_commands.runtime_cmds import cmd_probe, cmd_runtimes, cmd_scan, cmd_sync
from agent_fleet.cli_commands.task_cmds import (
    cmd_tasks_create,
    cmd_tasks_deliver,
    cmd_tasks_list,
)
from agent_fleet.services import delivery_service, task_service, usage_service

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
    parser_cls = resolve_cli_attr("AgentFleetArgumentParser", AgentFleetArgumentParser)
    usage_svc = resolve_cli_attr("usage_service", usage_service)
    task_svc = resolve_cli_attr("task_service", task_service)
    delivery_svc = resolve_cli_attr("delivery_service", delivery_service)

    subparser_cls = partial(parser_cls, json_mode=json_mode)
    p = parser_cls(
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
    sy.set_defaults(fn=resolve_cli_attr("cmd_sync", cmd_sync))

    rt = sub.add_parser(
        "runtimes",
        help="List known runtimes from local SQLite inventory",
        epilog="Examples:\n  agent-fleet runtimes\n  agent-fleet runtimes --json",
    )
    _add_json_flag(rt)
    rt.set_defaults(fn=resolve_cli_attr("cmd_runtimes", cmd_runtimes))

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
    pr.set_defaults(fn=resolve_cli_attr("cmd_probe", cmd_probe))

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
    sc.set_defaults(fn=resolve_cli_attr("cmd_scan", cmd_scan))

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
    mx.set_defaults(fn=resolve_cli_attr("cmd_matrix", cmd_matrix))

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
    cp.set_defaults(fn=resolve_cli_attr("cmd_compare", cmd_compare))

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
    qt.set_defaults(fn=resolve_cli_attr("cmd_quotas", cmd_quotas))

    us = sub.add_parser(
        "usage",
        help="Aggregated multi-host Magpie token and request usage statistics",
        epilog=(
            "Examples:\n"
            "  agent-fleet usage --days 7 --json\n"
            "  agent-fleet usage --sync --days 7 --json\n"
            "  agent-fleet usage --host dev-box --days 30 --json"
        ),
    )
    us.add_argument(
        "--days",
        type=int,
        default=7,
        help="Lookback window in days (default: 7; 0 = all-time)",
    )
    us.add_argument("--host", default=None, help="Filter to a host name, host/key, or runtime id")
    us.add_argument("--provider", default=None, help="Filter to a single provider")
    us.add_argument("--model", default=None, help="Filter to a single model")
    us.add_argument("--agent", default=None, help="Filter to a single client agent")
    us.add_argument(
        "--sync",
        action="store_true",
        help="Sync fresh usage.jsonl aggregates from fleet machines first",
    )
    us.add_argument(
        "--sync-days",
        type=int,
        default=usage_svc.DEFAULT_SYNC_DAYS,
        help=(
            f"Lookback window in days when --sync is used "
            f"(default: {usage_svc.DEFAULT_SYNC_DAYS}, max: {usage_svc.MAX_SYNC_DAYS})"
        ),
    )
    us.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    _add_json_flag(us)
    us.set_defaults(fn=resolve_cli_attr("cmd_usage", cmd_usage))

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
        "--status", choices=task_svc.STATUSES, default=None, help="Filter by status"
    )
    _add_json_flag(tk_list)
    tk_list.set_defaults(fn=resolve_cli_attr("cmd_tasks_list", cmd_tasks_list))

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
        "--status", choices=task_svc.STATUSES, default="todo", help="Initial task status"
    )
    _add_json_flag(tk_create)
    tk_create.set_defaults(fn=resolve_cli_attr("cmd_tasks_create", cmd_tasks_create))

    tk_deliver = tk_sub.add_parser(
        "deliver",
        help="Run SHA-locked local fast-forward or GitHub PR delivery gate",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks deliver --repo /path/to/repo --branch feat/x --expected-sha <40-hex> --mode local-ff --dry-run --json\n"
            "  agent-fleet tasks deliver --task-id <id> --remote-host dev-box --remote-repo /workspace/repo --branch feat/x --expected-sha <40-hex> --mode local-ff --json\n"
            "  agent-fleet tasks deliver --task-id <id> --repo /path/to/repo --pr 42 --expected-sha <40-hex> --mode pr-squash --delete-branch --json"
        ),
    )
    tk_deliver.add_argument(
        "--task-id", default=None, help="Optional FleetTask id to attach delivery evidence to"
    )
    tk_deliver.add_argument(
        "--repo",
        default=None,
        help="Local Git repository path (falls back to task project_path)",
    )
    tk_deliver.add_argument(
        "--branch", default=None, help="Source branch name to fetch, verify, or delete"
    )
    tk_deliver.add_argument(
        "--target-branch",
        default=None,
        help="Expected local checked-out branch (local-ff) or PR base branch (pr-*)",
    )
    tk_deliver.add_argument(
        "--expected-sha",
        required=True,
        help="Full 40-char commit SHA to lock delivery against",
    )
    tk_deliver.add_argument(
        "--expected-base-sha",
        default=None,
        help="Optional 40-char base commit SHA for local HEAD drift and ancestor verification",
    )
    tk_deliver.add_argument(
        "--remote-host", default=None, help="Optional SSH host/alias to fetch branch from"
    )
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
    tk_deliver.add_argument(
        "--pr",
        type=int,
        default=None,
        help="GitHub Pull Request number (required for pr-* modes)",
    )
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
        default=delivery_svc.DEFAULT_COMMAND_TIMEOUT_S,
        help=(
            f"Hard timeout per git/gh/ssh command in seconds "
            f"(default: {delivery_svc.DEFAULT_COMMAND_TIMEOUT_S})"
        ),
    )
    _add_json_flag(tk_deliver)
    tk_deliver.set_defaults(fn=resolve_cli_attr("cmd_tasks_deliver", cmd_tasks_deliver))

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
    dm.set_defaults(fn=resolve_cli_attr("cmd_daemons", cmd_daemons))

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
    bk.set_defaults(fn=resolve_cli_attr("cmd_backup", cmd_backup))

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
    rs.set_defaults(fn=resolve_cli_attr("cmd_restore", cmd_restore))

    return p
