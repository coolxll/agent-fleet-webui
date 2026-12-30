---
name: agent-fleet
description: Query and coordinate multi-machine coding agents via the agent-fleet CLI (runtimes, matrix, config compare, quotas, tasks, daemons, sync, probe, scan, backup, restore). Use before dispatching remote agent work (e.g. via herdr) or when auditing agent versions, providers, models, quotas, and SQLite backups across machines.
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
- **Structured stderr errors**: all failures (including argument/choice validation errors, unknown hosts/agents, active DB conflicts, and internal errors) print sanitized JSON to `stderr` and leave `stdout` empty:
  ```json
  {
    "ok": false,
    "error": {
      "code": "invalid_arguments | not_found | already_exists | database_active | backup_invalid | schema_incompatible | permission_denied | backup_failed | restore_failed | interrupted | internal_error",
      "message": "<sanitized message>",
      "exit_code": 2
    }
  }
  ```
- **Non-interactive safety**: under `--json`, destructive/confirmable commands (such as `restore` on an active DB) never block on TTY prompts and fail fast with `database_active` unless `--force` is passed.
- **Semantic exit codes**:
  - `0`: success
  - `1`: runtime, storage, or state error (e.g. active DB, backup/restore failure, internal error)
  - `2`: invalid CLI arguments, validation error, or unknown selector/target
  - `130`: interrupted (`SIGINT`)

## Read-Only Commands (Fast, Offline, Side-Effect-Free)

All commands below read only from the local SQLite database and sanitized local quota stores. They never run SSH probes, never make outbound network calls, and never print raw tokens or credentials.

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

Inspect sanitized quota readings across runtime snapshots, imported accounts, and Magpie source status:

```bash
agent-fleet quotas --json
agent-fleet quotas --agent codex --json
agent-fleet quotas --include-disabled --json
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

### 6. Cached Daemon Status (`daemons`)

Inspect cached Herdr and Paseo daemon health, versions, workspace/session counts, and staleness:

```bash
agent-fleet daemons --json
agent-fleet daemons --host linux-srv-01 --include-disabled --json
```

### 7. Task Board & Delivery Gate (`tasks`)

List, create, or run SHA-locked deliveries for task board items (`tasks list` is read-only; `tasks create` persists to local SQLite; `tasks deliver` enforces Mac SSOT SHA pinning before local fast-forward or GitHub PR merge):

```bash
agent-fleet tasks list --json
agent-fleet tasks list --status todo --json
agent-fleet tasks create \
  --title "Fix auth refresh race" \
  --description "Reproduce and patch token refresh lock" \
  --target-host linux-srv-01 \
  --agent codex \
  --project-path /workspace/my-repo \
  --status todo \
  --json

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

1. **Check availability & config**: run `agent-fleet matrix --agent <agent> --json` to confirm the target host is reachable (`reachable: true`), has the agent `installed`, and uses the expected `provider`/`model`.
2. **Check quota headroom**: run `agent-fleet quotas --agent <agent> --json` to verify remaining quota (`min_remaining_fraction`) and account health.
3. **Check daemon readiness**: run `agent-fleet daemons --host <host> --json` to confirm `herdr` (or `paseo`) is `running` and not stale.
4. **Optionally log work**: run `agent-fleet tasks create --title "..." --target-host <host> --agent <agent> --json` to record the task on the fleet board.
5. **Dispatch**: execute via `herdr --machine <host> ...` (or your configured remote runner).

## Live Probe, Inventory Sync & Database Operations (Use Only When Needed)

- `agent-fleet sync --json`: sync host inventory from configured sources (`inventory.yaml` / SSH config / Ansible) into SQLite.
- `agent-fleet probe <target> [--key <key>] --json`: run a one-off live SSH/local probe on a runtime id or host name without persisting.
- `agent-fleet scan [--host <host>] [--runtime <id>] --json`: run live SSH/local probes and persist fresh snapshots into SQLite (`--json` returns a single structured document instead of per-host text banners).
- `agent-fleet backup [--output-dir DIR] [--filename NAME] [--overwrite] --json`: create a consistent SQLite backup using the native online backup API with SHA-256 checksum and `PRAGMA integrity_check`.
- `agent-fleet restore <backup-path> [--target-db PATH] [--force] --json`: restore a verified SQLite backup with offline/WAL checks, automatic pre-restore safety snapshot, atomic swap, and rollback safety (returns `"steps"` inside stdout JSON; fails fast with `database_active` if DB is active without `--force`).

Only run `scan`, `probe`, `sync`, `backup`, or `restore` when fresh live remote data or database maintenance is explicitly needed.
