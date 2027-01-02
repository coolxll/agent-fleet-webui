# Progress

Last updated: 2027-01-02

Requirements source: `requirements.md` (IDs such as `CFG-3`, `OPS-3`, `UPG-1`, `TASK-1` referenced below).

## Stages

### 1. Skeleton + inventory (done)

* FastAPI + SQLite + SQLAlchemy backend, React/TS/Vite frontend.
* Inventory loaders for Ansible YAML, Ansible INI, `~/.ssh/config` and the
  project YAML format, merged by host name (later refined so `~/.ssh/config`
  is never auto-imported without explicit inventory declaration).
* Verified against the real workspace: 20 hosts / 28 runtimes imported from
  this machine's SSH config and the homelab Ansible inventory.

### 2. Remote collection (done)

* One read-only shell script per runtime, streamed to `sh -s` over one
  `ssh` connection, replying with an `AF<TAB>...` record stream.
* Local runner (controller machine), SSH runner, Windows runner, WSL runner.
* Verified on real hosts: macOS (local), 6 Linux servers, 3 Windows hosts and
  their WSL distros.

### 3. Adapters (done)

* **Codex**, **Claude Code**, **OpenCode**, **Pi**, **Hermes**: detection,
  version, install method, and configuration parsing for all five.
* Fixture-verified: installed, absent, config-only, missing file, empty file,
  unreadable file, malformed TOML/YAML, JSONC comments, secrets present.

### 4. Sanitization (done)

* Whitelist + recursive key dropping + value redaction + URL masking.
* A real leak was found and fixed during development: an OpenCode
  `provider.<name>.options.apiKey` nested under a harmlessly named key.
  The structural `env_keys` field was being dropped by its own sanitizer;
  both issues are now covered by tests.
* Post-fix verification across all 20 real hosts: no credential-shaped string
  appears in any API response.

### 5. Scanning, snapshots, failures (done)

* Bounded concurrency (4 per run, 8 concurrent SSH sessions overall),
  per-runtime timeouts, per-run progress.
* Failed scans keep the last known good data and mark the runtime stale.
* Historical snapshots per runtime.

### 6. Web UI (done)

* Overview (with per-machine scan + enable/disable), Matrix, Inspector with
  filters; scan controls and live progress. Stage 8 added the Compare tab and
  the Export JSON button.

### 7. Tests + docs (done)

* Initial 92 passing tests and baseline documentation.

### 8. Comparison, scopes, scheduling, export (done)

* **Snapshot diff + two-machine comparison**: `services/diff.py` produces
  field-level change records for two installations (same agent on different
  machines) or two snapshots (history of one runtime). UI "Compare" tab.
* **Scope discovery + precedence**: every adapter declares a
  system -> user -> project chain. Claude derives project roots from
  `~/.claude.json`; Codex from its `[projects]` table; OpenCode from its
  declared workspace roots. A second probe pass reads project-scope files
  (`.claude/settings.json`, `.mcp.json`, `opencode.json`, ...), capped at 5
  roots per agent and 30 files per runtime.
  Precedence is applied per agent: Claude merges system < user < local <
  project settings plus project `.mcp.json`; OpenCode parses the single
  highest-precedence readable document; Codex, Pi and Hermes normalize the
  user-scope file and report the system policy as a scope without merging it.
  `resolution` is "effective" only when every scope in the chain was readable
  or definitively absent; otherwise "declared" plus a warning naming the
  unreadable file (CFG-3). The stored values are always declared file values:
  environment variables and CLI flags are outside the probe.
* **Scheduled scanning**: one background loop in the API process, state
  persisted in `app_state` so a restart resumes. A due run is skipped, never
  queued, when a manual run is active.
* **JSON export**: `/api/export` (optionally filtered by runtime, agent, or
  detected-only) returns the whole fleet as one sanitized document; the UI has
  an Export JSON button.

### 9. Antigravity (AGY) and CodeBuddy (done)

Two more agents, both verified on the local machine:

* **Antigravity (AGY)** — binary `agy` (1.4.x). Config lives under
  `~/.gemini/antigravity/`: MCP servers in `mcp_config.json`, skills in
  `antigravity/skills` and `~/.agents/skills`, and selected model inside the
  protobuf-text state file `antigravity_state.pbtxt`.
* **CodeBuddy** — binary `codebuddy` (2.168.x). Config is
  `~/.codebuddy/settings.json` (`model`, `hooks`, `trustedDirectories`);
  project-scope `.mcp.json` files are resolved from `trustedDirectories`.

### 10. Qoder / QoderCN adapter — 8/8 agents (done)

* Added **Qoder** (`qodercli` / `qoderclicn`) supporting both `~/.qoder/` and
  `~/.qoder-cn/` config hierarchies, settings precedence, MCP servers, skills,
  plugins, rules, and `AGENTS.md` instructions.
* All 8 adapters (`agy`, `claude`, `codebuddy`, `codex`, `hermes`, `opencode`,
  `pi`, `qoder`) are fixture-verified and sanitized end-to-end.

### 11. SQLite inventory SSOT, API Bearer auth & operations hardening (done)

* **SQLite inventory SSOT**: migrated hosts, runtimes, and runner metadata to
  SQLite with WebUI CRUD, `inventory.yaml` sync/validation, SSH connectivity
  diagnostics, and Controller public-key inspection.
* **API Bearer authentication (`OPS-3`)**: added `APIAuthMiddleware` driven by
  `AGENT_FLEET_API_SECRET` and `AGENT_FLEET_ALLOW_ANONYMOUS_READONLY`, unified
  WebUI auth headers with 401 interception, and settings-modal token entry.
* **Deployment & backup/restore**: multi-stage Dockerfile + `docker-compose`,
  consistent online SQLite backup (`agent-fleet backup`), PID-checked safe
  offline restore (`agent-fleet restore`), dynamic version injection, and
  configurable `AGENT_FLEET_CORS_ORIGINS`.
* **Attention & notifications**: aggregated attention queue (scan failures,
  stale runtimes, blocked tasks) with optional SSRF-hardened Webhook outbox
  delivery.

### 12. Controlled remote upgrades & audit trail (done)

* Whitelisted, parameterless remote upgrade orchestration (`UPG-1`) across
  POSIX (`sh`) and Windows (`powershell`) via `UPGRADE_RULES` for all 8 agents.
* Per-runtime concurrency locks, persistent operation audit logs, async task
  writeback & restart reconciliation, automatic daemon recycling (`codex`,
  `opencode`), and post-upgrade re-scan.

### 13. Multi-host sessions & sanitized transcripts (done)

* Cross-host session discovery across all 8/8 adapters (Claude, Codex, AGY,
  OpenCode, Pi, Hermes, CodeBuddy, Qoder) using read-only SQLite URI mode and
  project slug/git-root resolution.
* On-demand transcript retrieval & SQLite caching with secret masking, XML
  tool-call deconstruction, session pinning, and one-click resume commands.

### 14. Quotas & fleet-wide usage analytics — 8/8 adapters (done)

* **Quotas**: unified quota store & refresh across Antigravity, Codex,
  CodeBuddy/WorkBuddy, QoderCN (including enterprise pool), Trae, and
  read-only Magpie multi-provider sync.
* **Fleet Usage Analytics**: pre-aggregated daily token/request/latency
  collection across Magpie gateway (`usage.jsonl`) plus native session logs for
  all **8/8 adapters** (`agy`, `codex`, `claude`, `pi`, `opencode`, `hermes`,
  `codebuddy`, `qoder`) with gateway deduplication across local execution,
  remote POSIX Python collectors, and Windows PowerShell collectors.

### 15. Task board, cross-agent handoff & SHA-locked delivery gate (done)

* **Task Board (`TASK-1`)**: GitHub Issues / PR / Actions pipeline board
  alongside local task columns, Workspace/Repository and AgentExecution domain
  models, remote POSIX dispatch & session-lineage handoff, atomic workspace
  execution leases, and explicit interrupt/blocked recovery flows.
* **SHA-Locked Delivery Gate**: Mac SSOT verification and delivery service,
  API, and CLI (`agent-fleet tasks deliver`) supporting local fast-forward and
  PR workflows locked to verified commit SHAs.

### 16. Herdr/Paseo daemon observability & Agent-First (AX) CLI (done)

* **Daemons**: read-only Herdr and Paseo daemon/session cache inspection with
  explicit on-demand refresh (`/api/daemons`, `/api/paseo`, `DaemonsView`).
* **Agent-First CLI**: unified `--json` contract across `sync`, `runtimes`,
  `probe`, `scan`, `matrix`, `compare`, `quotas`, `tasks`, `daemons`, `usage`,
  `backup`, and `restore`, with clean stdout JSON, structured stderr errors,
  standard exit codes (`0/1/2/130`), and paired `skills/agent-fleet/SKILL.md`.

### 17. Phases 1–4 modularization & CI/Vitest guardrails (done)

* **Backend modularization**: decomposed monolithic `routes.py` into 8 domain
  routers, `cli.py` into `cli_commands/`, and large services into facade +
  domain subpackages (`services/{sessions,usage,delivery,notifications,tasks,actions}/`)
  with narrowed exception handling and PEP 621 packaging (`pyproject.toml`).
* **Frontend modularization**: eliminated all TypeScript `any` debt, added a
  shared `usePolling` hook, modularized `api/` and `styles/`, decomposed large
  views/components (`TaskBoard`, `Daemons`, `Machines`, `Usage`, `Sessions`,
  `Agents`, `ToolCallView`, `SettingsModal`), and added a Vitest unit suite.
* **CI & docs guardrails**: enforced `ruff`, `pytest`, TypeScript `typecheck`,
  `vitest`, and `vite build` in CI; added `docs/module-map.md` and refreshed
  architecture, delivery, and agent guides.

## Verified on real machines

| Machine | Runtime | Result |
| --- | --- | --- |
| local-controller (macOS 26.5 arm64) | macos | all 5 baseline + AGY/CodeBuddy/Qoder agents probed |
| linux-srv-01 (Ubuntu 24.04) | linux | codex, claude, opencode, hermes, qoder-cn verified |
| linux-srv-02 (Ubuntu) | linux | codex, claude, opencode, hermes, codebuddy verified |
| wsl-node-01 | wsl | codex, opencode, pi, hermes verified |
| runner-node-01 | linux | codex, claude, opencode, pi verified |
| vps-edge-01 | linux | reachable, no agents installed |
| win-workstation-01 | windows | Windows 11 native PowerShell probe + WSL distro |
| win-workstation-02 | windows | 4 agents + WSL distro |
| win-desktop-01 | windows | reachable; WSL archlinux probed |
| offline-srv-01 | - | unreachable: connection timed out (reported, not crashed) |

## WSL & fleet scope policy (established 2026-10-18)

* WSL distros are reached through their own SSH endpoints (`wsl-node-01`,
  `win-workstation-01-wsl`, ...), so `wsl.exe -l -q` auto-discovery is off by
  default (`AGENT_FLEET_DISCOVER_WSL=false`). Inventory kind hints apply only
  before the first observed probe.
* Fleet membership is declaratively scoped in inventory with explicit exclude
  rules rather than scraping `~/.ssh/config`.

## Known limitations / open items

* **Windows config parsing**: uses the same adapters as POSIX, so a few
  Windows-specific layout variants report `partial` rather than `parsed`.
* **Cross-agent merge semantics**: Claude merges system/user/local/project
  settings; OpenCode takes the highest-precedence document; Codex, Pi, and
  Hermes normalize only the user-scope file (system policy is reported as a
  scope without merging). Claude's per-project MCP servers recorded in
  `~/.claude.json` are listed separately with a warning.
* **Declared vs. runtime values**: `effective` resolution covers config files
  in the chain only; live environment variables and CLI flags are not observed.
* **Project-scope pass failure**: if the project-scope probe pass fails,
  project scopes show `not_probed` while `resolution` stays `effective` for the
  already-read chain.
* **Skill frontmatter**: skills are discovered by directory / `SKILL.md`
  presence; frontmatter metadata is not parsed.
* **Housekeeping**: renamed WSL distros leave stale runtime rows until
  removed via `DELETE /api/runtimes/{id}`; historical scan snapshots are not
  automatically pruned.
* **Windows native execution gaps**: task board handoff dispatch currently
  requires POSIX streaming (cannot target native Windows PowerShell runtimes
  directly); remote Windows PowerShell usage collection for Hermes SQLite
  (`~/.hermes/state.db`) relies on `python3`/`python` being available on the
  Windows host, and native OpenCode SQLite usage collection on Windows is not
  yet implemented.
* **Windows bare-metal CI**: PowerShell upgrade/usage scripts are unit-tested
  and syntax-verified, with full bare-metal Windows CI runner coverage still
  pending.
