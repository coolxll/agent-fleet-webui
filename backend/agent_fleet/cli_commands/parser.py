"""Argument parser definition for the agent-fleet CLI."""

from __future__ import annotations

from functools import partial

from agent_fleet.cli_commands.backup_cmds import cmd_backup, cmd_restore
from agent_fleet.cli_commands.common import (
    AgentFleetArgumentParser,
    _add_json_flag,
    resolve_cli_attr,
)
from agent_fleet.cli_commands.fleet_cmds import (
    cmd_compare,
    cmd_export,
    cmd_matrix,
    cmd_quotas,
)
from agent_fleet.cli_commands.ops_cmds import (
    cmd_attention,
    cmd_daemons,
    cmd_updates,
    cmd_usage,
)
from agent_fleet.cli_commands.runtime_cmds import cmd_probe, cmd_runtimes, cmd_scan, cmd_sync
from agent_fleet.cli_commands.session_cmds import (
    cmd_sessions_list,
    cmd_sessions_pin,
    cmd_sessions_resume,
    cmd_sessions_transcript,
)
from agent_fleet.cli_commands.task_cmds import (
    cmd_tasks_cancel,
    cmd_tasks_create,
    cmd_tasks_deliver,
    cmd_tasks_handoff_preview,
    cmd_tasks_list,
    cmd_tasks_recover,
    cmd_tasks_show,
    cmd_tasks_update,
)
from agent_fleet.services import delivery_service, task_service, usage_service

_ROOT_EPILOG = """\
Examples:
  agent-fleet runtimes --json
  agent-fleet matrix --agent codex --json
  agent-fleet compare local-controller linux-srv-01 --agent claude --json
  agent-fleet quotas --agent codex --json
  agent-fleet quotas --refresh --json
  agent-fleet usage --days 7 --json
  agent-fleet daemons --host linux-srv-01 --json
  agent-fleet daemons --refresh --json
  agent-fleet sessions list --host linux-srv-01 --limit 20 --json
  agent-fleet sessions transcript <session-id> --limit 10 --json
  agent-fleet sessions resume <session-id> --json
  agent-fleet sessions pin <session-id> --json
  agent-fleet attention --json
  agent-fleet updates --json
  agent-fleet updates --refresh --json
  agent-fleet export --detected-only --json
  agent-fleet tasks list --status todo --json
  agent-fleet tasks show <task-id> --json
  agent-fleet tasks create --title "Audit drift" --target-host linux-srv-01 --agent codex --json
  agent-fleet tasks update <task-id> --status in_progress --json
  agent-fleet tasks handoff-preview <task-id> --json
  agent-fleet tasks cancel <task-id> --json
  agent-fleet tasks recover --json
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
            "  agent-fleet quotas --agent codex --json\n"
            "  agent-fleet quotas --refresh --json"
        ),
    )
    qt.add_argument("--agent", default=None, help="Filter to a single agent/provider id")
    qt.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    qt.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh imported quota accounts online before returning",
    )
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
        help="Inspect, create, update, recover, and deliver task board items",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks list --status todo --json\n"
            "  agent-fleet tasks show <task-id> --json\n"
            '  agent-fleet tasks create --title "Fix lock" --target-host linux-srv-01 --json\n'
            "  agent-fleet tasks update <task-id> --status in_progress --json\n"
            "  agent-fleet tasks handoff-preview <task-id> --json\n"
            "  agent-fleet tasks cancel <task-id> --json\n"
            "  agent-fleet tasks recover --json\n"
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

    tk_show = tk_sub.add_parser(
        "show",
        help="Show details, stages, and recovery info for a single task",
        epilog="Examples:\n  agent-fleet tasks show <task-id>\n  agent-fleet tasks show <task-id> --json",
    )
    tk_show.add_argument("task_id", help="Task id")
    _add_json_flag(tk_show)
    tk_show.set_defaults(fn=resolve_cli_attr("cmd_tasks_show", cmd_tasks_show))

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

    tk_update = tk_sub.add_parser(
        "update",
        help="Update fields on an existing task board item",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks update <task-id> --status in_progress --json\n"
            '  agent-fleet tasks update <task-id> --title "New title" --target-host linux-srv-01 --json'
        ),
    )
    tk_update.add_argument("task_id", help="Task id")
    tk_update.add_argument("--title", default=None, help="Updated task title")
    tk_update.add_argument("--description", default=None, help="Updated task description / goal")
    tk_update.add_argument(
        "--status", choices=task_svc.STATUSES, default=None, help="Updated task status"
    )
    tk_update.add_argument("--target-host", default=None, help="Updated target host metadata")
    tk_update.add_argument("--agent", default=None, help="Updated agent metadata")
    tk_update.add_argument("--project-path", default=None, help="Updated project working directory")
    _add_json_flag(tk_update)
    tk_update.set_defaults(fn=resolve_cli_attr("cmd_tasks_update", cmd_tasks_update))

    tk_preview = tk_sub.add_parser(
        "handoff-preview",
        help="Preview handoff context, prompt, and target Git state for a task",
        epilog=(
            "Examples:\n"
            "  agent-fleet tasks handoff-preview <task-id> --json\n"
            "  agent-fleet tasks handoff-preview <task-id> --runtime linux-srv-01 --agent codex --project-path /workspace/repo --json"
        ),
    )
    tk_preview.add_argument("task_id", help="Task id")
    tk_preview.add_argument(
        "--runtime", default=None, help="Target host name, host/key, or runtime id (inferred if omitted)"
    )
    tk_preview.add_argument(
        "--agent", choices=("claude", "codex"), default=None, help="Target agent id (inferred if omitted)"
    )
    tk_preview.add_argument(
        "--project-path", default=None, help="Target absolute POSIX project path (inferred if omitted)"
    )
    tk_preview.add_argument("--source-session", default=None, help="Optional linked source session id")
    tk_preview.add_argument("--notes", default="", help="Optional handoff instructions")
    tk_preview.add_argument(
        "--session-mode",
        choices=("auto", "new"),
        default="auto",
        help="Session reuse mode (default: auto)",
    )
    _add_json_flag(tk_preview)
    tk_preview.set_defaults(
        fn=resolve_cli_attr("cmd_tasks_handoff_preview", cmd_tasks_handoff_preview)
    )

    tk_cancel = tk_sub.add_parser(
        "cancel",
        help="Cancel an active managed execution for a task",
        epilog="Examples:\n  agent-fleet tasks cancel <task-id> --json",
    )
    tk_cancel.add_argument("task_id", help="Task id")
    _add_json_flag(tk_cancel)
    tk_cancel.set_defaults(fn=resolve_cli_attr("cmd_tasks_cancel", cmd_tasks_cancel))

    tk_recover = tk_sub.add_parser(
        "recover",
        help="Reconcile active/interrupted task stages after restart into unknown/interrupted state",
        epilog="Examples:\n  agent-fleet tasks recover\n  agent-fleet tasks recover --json",
    )
    _add_json_flag(tk_recover)
    tk_recover.set_defaults(fn=resolve_cli_attr("cmd_tasks_recover", cmd_tasks_recover))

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
            "  agent-fleet daemons --host linux-srv-01 --json\n"
            "  agent-fleet daemons --refresh --json"
        ),
    )
    dm.add_argument("--host", default=None, help="Filter to a host name, host/key, or runtime id")
    dm.add_argument("--include-disabled", action="store_true", help="Include disabled hosts")
    dm.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh Herdr and Paseo daemon observations before returning",
    )
    _add_json_flag(dm)
    dm.set_defaults(fn=resolve_cli_attr("cmd_daemons", cmd_daemons))

    ss = sub.add_parser(
        "sessions",
        help="Inspect, pin, resume, and read transcripts of multi-host coding sessions",
        epilog=(
            "Examples:\n"
            "  agent-fleet sessions list --host linux-srv-01 --limit 20 --json\n"
            "  agent-fleet sessions list --pinned --json\n"
            "  agent-fleet sessions transcript <session-id> --limit 10 --json\n"
            "  agent-fleet sessions resume <session-id> --json\n"
            "  agent-fleet sessions pin <session-id> --json"
        ),
    )
    _add_json_flag(ss)
    ss_sub = ss.add_subparsers(dest="sessions_cmd", required=True, parser_class=subparser_cls)

    ss_list = ss_sub.add_parser(
        "list",
        help="List discovered agent sessions (offline by default; pass --sync to refresh)",
        epilog=(
            "Examples:\n"
            "  agent-fleet sessions list --json\n"
            "  agent-fleet sessions list --host linux-srv-01 --agent codex --pinned --limit 20 --json\n"
            "  agent-fleet sessions list --sync --json"
        ),
    )
    ss_list.add_argument("--host", default=None, help="Filter by host name, host/key, or runtime id")
    ss_list.add_argument("--agent", default=None, help="Filter by agent id")
    ss_list.add_argument("--pinned", action="store_true", help="Only show pinned sessions")
    ss_list.add_argument("--limit", type=int, default=50, help="Maximum sessions to return (default: 50)")
    ss_list.add_argument(
        "--sync",
        action="store_true",
        help="Synchronize sessions across enabled runtimes before listing",
    )
    _add_json_flag(ss_list)
    ss_list.set_defaults(fn=resolve_cli_attr("cmd_sessions_list", cmd_sessions_list))

    ss_tr = ss_sub.add_parser(
        "transcript",
        help="Fetch and display sanitized conversation turns for a session",
        epilog=(
            "Examples:\n"
            "  agent-fleet sessions transcript <session-id> --json\n"
            "  agent-fleet sessions transcript <session-id> --limit 10 --json"
        ),
    )
    ss_tr.add_argument("session_id", help="Session id")
    ss_tr.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of most recent turns to return",
    )
    _add_json_flag(ss_tr)
    ss_tr.set_defaults(fn=resolve_cli_attr("cmd_sessions_transcript", cmd_sessions_transcript))

    ss_res = ss_sub.add_parser(
        "resume",
        help="Generate the terminal command to resume a session",
        epilog=(
            "Examples:\n"
            "  agent-fleet sessions resume <session-id>\n"
            "  agent-fleet sessions resume <session-id> --json"
        ),
    )
    ss_res.add_argument("session_id", help="Session id")
    _add_json_flag(ss_res)
    ss_res.set_defaults(fn=resolve_cli_attr("cmd_sessions_resume", cmd_sessions_resume))

    ss_pin = ss_sub.add_parser(
        "pin",
        help="Pin or unpin a session",
        epilog=(
            "Examples:\n"
            "  agent-fleet sessions pin <session-id> --json\n"
            "  agent-fleet sessions pin <session-id> --unpin --json"
        ),
    )
    ss_pin.add_argument("session_id", help="Session id")
    ss_pin.add_argument("--unpin", action="store_true", help="Unpin the session instead of pinning")
    _add_json_flag(ss_pin)
    ss_pin.set_defaults(fn=resolve_cli_attr("cmd_sessions_pin", cmd_sessions_pin))

    att = sub.add_parser(
        "attention",
        help="Aggregated sanitized fleet attention alerts (failed/stale scans, blocked tasks)",
        epilog=(
            "Examples:\n"
            "  agent-fleet attention\n"
            "  agent-fleet attention --json"
        ),
    )
    att.add_argument("--limit", type=int, default=50, help="Maximum alerts to return (default: 50)")
    _add_json_flag(att)
    att.set_defaults(fn=resolve_cli_attr("cmd_attention", cmd_attention))

    upd = sub.add_parser(
        "updates",
        help="Compare installed agent/daemon versions against cached or refreshed upstream releases",
        epilog=(
            "Examples:\n"
            "  agent-fleet updates --json\n"
            "  agent-fleet updates --refresh --json"
        ),
    )
    upd.add_argument(
        "--refresh",
        action="store_true",
        help="Fetch fresh upstream versions from npm/GitHub before comparing",
    )
    _add_json_flag(upd)
    upd.set_defaults(fn=resolve_cli_attr("cmd_updates", cmd_updates))

    exp = sub.add_parser(
        "export",
        help="Export a sanitized fleet snapshot",
        epilog=(
            "Examples:\n"
            "  agent-fleet export --json\n"
            "  agent-fleet export --runtime linux-srv-01 --agent claude --detected-only --json"
        ),
    )
    exp.add_argument(
        "--runtime", default=None, help="Filter to a runtime id, host name, or host/key"
    )
    exp.add_argument("--agent", default=None, help="Filter to a single agent id")
    exp.add_argument(
        "--detected-only",
        action="store_true",
        help="Include only detected installations",
    )
    _add_json_flag(exp)
    exp.set_defaults(fn=resolve_cli_attr("cmd_export", cmd_export))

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
