---
name: agent-fleet
description: Query and coordinate multi-machine coding agents via the agent-fleet CLI (runtimes, matrix, config compare, quotas, usage, daemons, sessions, attention, updates, export, tasks, sync, probe, scan, backup, restore). Use before dispatching remote agent work (e.g. via herdr) or when auditing agent versions, providers, models, quotas, sessions, alerts, and SQLite backups across machines.
---

# Agent Fleet CLI Skill

Use `agent-fleet` to inspect and manage multi-machine AI coding agents (macOS, Linux, Windows, WSL) in compact, sanitized JSON without leaking secrets.

## Invocation & Agent-First (AX) Contract

If `agent-fleet` is on `PATH` (via symlink to `scripts/agent-fleet`):

```bash
agent-fleet <subcommand> [options] --json
```

Otherwise, invoke directly from the repository:

```bash
<repo>/scripts/agent-fleet <subcommand> [options] --json
```

### Uniform `--json` & Error Contract
- **Always pass `--json`** in agent workflows (accepted before or after any subcommand, e.g. `agent-fleet --json runtimes` or `agent-fleet runtimes --json`).
- **Pure stdout**: under `--json`, every subcommand prints a single valid JSON document to `stdout` and suppresses human progress banners on `stderr`.
- **Structured stderr errors**: all failures (including argument/choice validation errors, unknown hosts/agents/sessions/tasks, state conflicts, active DB conflicts, and internal errors) print sanitized JSON to `stderr` and leave `stdout` empty:
  ```json
  {
    "ok": false,
    "error": {
      "code": "invalid_arguments | not_found | conflict | already_exists | database_active | backup_invalid | schema_incompatible | permission_denied | backup_failed | restore_failed | task_error | interrupted | internal_error",
      "message": "<sanitized message>",
      "exit_code": 2
    }
  }
  ```
- **Non-interactive safety**: under `--json`, destructive/confirmable commands (such as `restore` on an active DB) never block on TTY prompts and fail fast with `database_active` unless `--force` is passed.
- **Semantic exit codes**:
  - `0`: success
  - `1`: runtime, storage, or state conflict error (e.g. active DB, active task conflict, backup/restore failure, internal error)
  - `2`: invalid CLI arguments, validation error, or unknown selector/target
  - `130`: interrupted (`SIGINT`)

## Read-Only Commands (Fast, Offline, Side-Effect-Free by Default)

All commands below read only from the local SQLite database and sanitized local stores unless an explicit `--sync` or `--refresh` flag is passed. They never print raw tokens or credentials.

### 1. Known Runtimes (`runtimes`)

List known hosts and runtimes from local SQLite inventory (defaults to compact text; pass `--json` for pure JSON):

```bash
agent-fleet runtimes --json
```

### 2. Fleet Matrix (`matrix`)

Inspect which agents are installed on which machines, with versions, providers, models, masked `base_url`, and warnings:

```bash
agent-fleet matrix --json
agent-fleet matrix --agent codex --json
agent-fleet matrix --host linux-srv-01 --json
agent-fleet matrix --agent claude --host workstation-01 --include-disabled --json
```

### 3. Cross-Machine Config Diff (`compare`)

Diff the same agent across two machines (`<host>`, `<host>/<runtime_key>`, or `<runtime_id>`):

```bash
agent-fleet compare local-controller linux-srv-01 --agent claude --json
agent-fleet compare workstation-01 workstation-02/wsl --agent codex --json
```

Returns field-level sanitized `changes` (`added` / `removed` / `changed`) and `identical: true|false`.

### 4. Quota Summary (`quotas`)

Inspect sanitized quota readings across runtime snapshots, imported accounts, and Magpie source status (offline by default; pass `--refresh` to refresh imported accounts online with per-account error isolation):

```bash
agent-fleet quotas --json
agent-fleet quotas --agent codex --json
agent-fleet quotas --include-disabled --json
agent-fleet quotas --agent codex --refresh --json
```

Check `min_remaining_fraction` and account `status` to avoid dispatching work to exhausted or errored accounts.

### 5. Fleet Usage Statistics (`usage`)

Inspect multi-host Magpie token and request usage aggregated across all machines (read-only from SQLite by default; pass `--sync` to collect fresh `usage.jsonl` aggregates over SSH/local):

```bash
agent-fleet usage --days 7 --json
agent-fleet usage --days 30 --host linux-srv-01 --json
agent-fleet usage --provider codex --days 7 --json
agent-fleet usage --sync --days 7 --json
```

### 6. Daemon Observations (`daemons`)

Inspect cached Herdr and Paseo daemon health, versions, workspace/session counts, and staleness (offline by default; pass `--refresh` to explicitly probe Herdr and Paseo daemons):

```bash
agent-fleet daemons --json
agent-fleet daemons --host linux-srv-01 --include-disabled --json
agent-fleet daemons --host linux-srv-01 --refresh --json
```

### 7. Multi-Host Sessions (`sessions`)

List discovered coding sessions, inspect sanitized transcripts, generate terminal resume commands, and pin/unpin sessions (`sessions list` and `sessions resume` are strictly offline unless `--sync` is passed):

```bash
agent-fleet sessions list --json
agent-fleet sessions list --host linux-srv-01 --agent codex --pinned --limit 20 --json
agent-fleet sessions list --sync --json
agent-fleet sessions transcript <session-id> --limit 10 --json
agent-fleet sessions resume <session-id> --json
agent-fleet sessions pin <session-id> --json
agent-fleet sessions pin <session-id> --unpin --json
```

### 8. Fleet Attention Alerts (`attention`)

Inspect aggregated sanitized fleet anomalies (failed scans, stale/never-scanned hosts, blocked/interrupted/failed tasks):

```bash
agent-fleet attention --json
agent-fleet attention --limit 25 --json
```

### 9. Version Updates Check (`updates`)

Compare installed agent and daemon (`herdr`, `paseo`) versions against cached upstream releases (strictly offline by default; pass `--refresh` to query npm/GitHub feeds):

```bash
agent-fleet updates --json
agent-fleet updates --refresh --json
```

### 10. Sanitized Fleet Snapshot Export (`export`)

Export a single sanitized JSON snapshot of the fleet (or filtered subset):

```bash
agent-fleet export --json
agent-fleet export --runtime linux-srv-01 --agent claude --detected-only --json
```

### 11. Task Board & Delivery Gate (`tasks`)

Inspect, create, update, preview handoffs, cancel, recover, and run SHA-locked deliveries for task board items (`tasks list` and `tasks show` are read-only; `tasks create`/`update`/`cancel`/`recover` persist to SQLite; `tasks handoff-preview` runs read-only target Git preflight; `tasks deliver` enforces Mac SSOT SHA pinning):

```bash
agent-fleet tasks list --json
agent-fleet tasks list --status todo --json
agent-fleet tasks show <task-id> --json
agent-fleet tasks create \
  --title "Fix auth refresh race" \
  --description "Reproduce and patch token refresh lock" \
  --target-host linux-srv-01 \
  --agent codex \
  --project-path /workspace/my-repo \
  --status todo \
  --json
agent-fleet tasks update <task-id> \
  --title "Fix auth refresh race (v2)" \
  --description "Updated scope" \
  --status in_progress \
  --target-host linux-srv-01 \
  --agent codex \
  --project-path /workspace/my-repo \
  --json
agent-fleet tasks handoff-preview <task-id> --json
agent-fleet tasks handoff-preview <task-id> \
  --runtime linux-srv-01 --agent codex --project-path /workspace/my-repo \
  --session-mode auto --notes "Continue from latest commit" --json
agent-fleet tasks cancel <task-id> --json
agent-fleet tasks recover --json

# Read-only preflight before merging a remote feature branch into local Mac SSOT repo
agent-fleet tasks deliver \
  --task-id <task-id> \
  --repo /path/to/local/repo \
  --remote-host linux-srv-01 \
  --remote-repo /workspace/my-repo \
  --branch feat/auth-fix \
  --expected-sha <40-char-sha> \
  --mode local-ff \
  --dry-run \
  --json

# SHA-locked GitHub PR squash merge with branch protection classification & idempotent branch cleanup
agent-fleet tasks deliver \
  --task-id <task-id> \
  --repo /path/to/local/repo \
  --pr 42 \
  --expected-sha <40-char-sha> \
  --mode pr-squash \
  --delete-branch \
  --json
```

Valid statuses: `todo`, `in_progress`, `waiting`, `review`, `done`.
Delivery modes: `local-ff` (`local_ff`), `pr-squash` (`pr_squash`), `pr-merge` (`pr_merge`), `pr-rebase` (`pr_rebase`). Pass `--dry-run` for a strictly read-only preflight check.

## Recommended Dispatch Workflow

Before dispatching remote coding work (e.g. via `herdr --machine <host>`):

1. **Check alerts & availability**: run `agent-fleet attention --json` and `agent-fleet matrix --agent <agent> --json` to confirm the target host is reachable (`reachable: true`), has the agent `installed`, and uses the expected `provider`/`model`.
2. **Check quota headroom**: run `agent-fleet quotas --agent <agent> --json` to verify remaining quota (`min_remaining_fraction`) and account health.
3. **Check daemon readiness**: run `agent-fleet daemons --host <host> --json` to confirm `herdr` (or `paseo`) is `running` and not stale.
4. **Inspect prior sessions or log work**: run `agent-fleet sessions list --host <host> --json` or `agent-fleet tasks create --title "..." --target-host <host> --agent <agent> --json`.
5. **Dispatch**: execute via `herdr --machine <host> ...` (or your configured remote runner).

## Live Probe, Inventory Sync & Database Operations (Use Only When Needed)

- `agent-fleet sync --json`: sync host inventory from configured sources (`inventory.yaml` / SSH config / Ansible) into SQLite.
- `agent-fleet probe <target> [--key <key>] --json`: run a one-off live SSH/local probe on a runtime id or host name without persisting.
- `agent-fleet scan [--host <host>] [--runtime <id>] --json`: run live SSH/local probes and persist fresh snapshots into SQLite (`--json` returns a single structured document instead of per-host text banners).
- `agent-fleet backup [--output-dir DIR] [--filename NAME] [--overwrite] --json`: create a consistent SQLite backup using the native online backup API with SHA-256 checksum and `PRAGMA integrity_check`.
- `agent-fleet restore <backup-path> [--target-db PATH] [--force] --json`: restore a verified SQLite backup with offline/WAL checks, automatic pre-restore safety snapshot, atomic swap, and rollback safety (returns `"steps"` inside stdout JSON; fails fast with `database_active` if DB is active without `--force`).

Only run `scan`, `probe`, `sync`, `--refresh`, `backup`, or `restore` when fresh live remote data or database maintenance is explicitly needed.
