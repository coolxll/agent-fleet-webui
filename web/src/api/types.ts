export type Runtime = {
  id: string
  host_id: string
  host: string
  key: string
  kind: string
  label: string
  os_name: string | null
  arch: string | null
  home_dir: string | null
  collect_user: string | null
  transport: string
  ssh_target: string | null
  wsl_distro: string | null
  enabled: boolean
  reachable: boolean | null
  last_seen_at: string | null
  last_success_at: string | null
  last_scan_at: string | null
  last_error: string | null
  snapshot_age_s: number | null
  stale: boolean | null
  agents_installed: number
  agents?: string[]
  agent_details?: {
    id?: string
    agent: string
    version: string | null
    channel?: string | null
    status: string
    version_state?: string
    latest_available?: string | null
    package?: string | null
    source?: string | null
    release_url?: string | null
  }[]
}

export type AgentMeta = { id: string; name: string; config_supported: boolean }

export type OperationStatus = 'accepted' | 'running' | 'succeeded' | 'failed' | 'unknown'
export type OperationTargetType = 'host' | 'runner' | 'task' | 'runtime'

export interface OperationLog {
  id: string
  operation_type: string
  target_type: OperationTargetType | string
  target_id: string
  target_name: string | null
  status: OperationStatus
  requested_by: string | null
  started_at: string
  finished_at: string | null
  error: string | null
  details: Record<string, unknown>
}

export interface OperationsResponse {
  operations: OperationLog[]
  total: number
}

export type AttentionItemType = 'scan_failed' | 'scan_stale' | 'task_blocked'
export type AttentionSeverity = 'error' | 'warning'
export type AttentionTargetType = 'host' | 'task'
export type AttentionActionView = 'machines' | 'tasks'

export interface AttentionItem {
  id: string
  type: AttentionItemType
  severity: AttentionSeverity
  target_type: AttentionTargetType
  target_id: string
  target_name: string
  message: string
  first_detected_at: string | null
  last_updated_at: string | null
  action_view: AttentionActionView
  action_payload: Record<string, unknown>
}

export interface AttentionSummary {
  total: number
  items: AttentionItem[]
  counts: {
    error: number
    warning: number
  }
}

export type MatrixCell = {
  state: string
  installation_id: string | null
  version?: string | null
  config_status?: string | null
  error?: string | null
  last_success?: string | null
}

export type MatrixColumn = { runtime: Runtime; cells: Record<string, MatrixCell> }

export type Overview = {
  totals: {
    runtimes: number
    hosts: number
    online: number
    offline: number
    unknown: number
    installations: number
  }
  agents: { id: string; installations: number }[]
  last_successful_scan: string | null
  recent_runs: {
    id: string
    status: string
    started: string | null
    finished: string | null
    total: number
    succeeded: number
    failed: number
  }[]
  stale_after_s: number
}

export type Installation = {
  id: string
  runtime_id: string
  agent: string
  status: string
  detected: boolean
  version: string | null
  version_raw: string | null
  exec_path: string | null
  install_method: string | null
  config_dir: string | null
  detected_at: string | null
  error: string | null
  config_status: string
  runtime?: {
    id: string
    key: string | null
    kind: string | null
    host: string | null
    collect_user: string | null
  }
}

export type ConfigSource = {
  id: string
  scope: string
  path: string
  format: string | null
  kind: string
  present: boolean
  readable: boolean
  size_bytes: number | null
  status: string
  error: string | null
  captured_at: string | null
}

export type QuotaPackage = {
  name: string
  total: number
  used: number
  remaining: number
  count?: number | null
  unit?: string | null
  reset_at?: string | null
}

export type DailyConsumption = {
  name: string
  used: number
  total?: number | null
  remaining?: number | null
  unit?: string | null
  reset_at?: string | null
}

export type QuotaBucket = {
  id?: string | null
  name: string
  window: 'weekly' | '5h' | string
  remaining_fraction: number
  reset_at?: string | null
  reset_kind?: 'expires' | 'partial_expiry' | 'reset'
  used?: number | null
  total?: number | null
  remaining?: number | null
  unit?: string | null
}

export type QuotaGroup = {
  id: string
  name: string
  buckets: QuotaBucket[]
  packages?: QuotaPackage[] | null
  daily_consumption?: DailyConsumption[] | null
}

export type QuotaAccount = {
  email: string
  name: string
  aliases?: string[]
  tier?: { id?: string | null; name?: string | null } | null
  observed_at?: string | null
  groups: QuotaGroup[]
  min_remaining_fraction?: number | null
  packages?: QuotaPackage[] | null
  daily_consumption?: DailyConsumption[] | null
}

export type QuotaSnapshot = {
  source: string
  path?: string | null
  observed_at?: string | null
  accounts: QuotaAccount[]
}

export type QuotaSummary = {
  source?: string | null
  account_count: number
  observed_at?: string | null
  min_remaining_fraction?: number | null
}

export type McpServerConfig = {
  name: string
  transport?: string | null
  url?: string | null
  command?: string | null
  env_keys?: string[] | null
  [key: string]: unknown
}

export type AgentSkillConfig = {
  name: string
  path?: string | null
  [key: string]: unknown
}

export type ConfigScope = {
  scope: string
  path: string
  status: string
}

export type AgentConfig = {
  id: string
  resolution: string
  parse_status: string
  model: string | null
  provider: string | null
  base_url: string | null
  base_url_masked: boolean
  mcp_servers: McpServerConfig[] | null
  skills: AgentSkillConfig[] | null
  settings: Record<string, unknown> | null
  quota?: QuotaSnapshot | null
  unsupported_fields: string[] | null
  sanitized: Record<string, unknown> | null
  warnings: string[] | null
  collected_at: string | null
}

export type RuntimeRef = {
  id: string
  key: string | null
  kind: string | null
  label?: string | null
  host: string | null
  collect_user: string | null
  os_name?: string | null
  last_success_at?: string | null
  reachable?: boolean | null
}

export type InstallationDetail = Installation & {
  config: AgentConfig | null
  sources: ConfigSource[]
  runtime: RuntimeRef
}

export type QuotaEntry = {
  installation_id: string
  agent: string
  host: string | null
  runtime_id: string
  runtime_key: string
  kind: string | null
  collect_user: string | null
  config_status: string
  collected_at: string | null
  quota: QuotaSnapshot
  quota_summary: QuotaSummary | null
}

export type MagpieQuotaSource = {
  available: boolean
  error: string | null
  accounts: {
    id: string
    provider?: string
    email: string | null
    label: string
    plan: string | null
    linked_account_id: string | null
  }[]
}

export type QuotaCollectionSettings = { enabled: boolean; interval_seconds: number }

export type QuotaProviderSummary = {
  agent: string
  name: string
  installations: number
  accounts: number
}

export type QuotaProviderInfo = {
  id: string
  name: string
  agent: string
  credential_label: string
  credential_hint: string
  online: boolean
}

export type ImportedQuotaAccount = {
  id: string
  agent: string
  provider: string
  provider_name: string
  label: string | null
  email: string | null
  name: string | null
  plan: string | null
  status: 'ok' | 'error' | 'unknown'
  last_error: string | null
  created_at: string | null
  updated_at: string | null
  last_refreshed_at: string | null
  quota: QuotaSnapshot | null
  quota_summary: QuotaSummary | null
  credential_source: 'manual' | 'magpie'
  source_account_id?: string | null
  last_checked_at: string | null
  next_query_at: string | null
  error_code: 'auth_required' | 'source_unavailable' | 'query_failed' | null
}

export type QuotasResponse = {
  quotas: QuotaEntry[]
  providers: QuotaProviderSummary[]
  generated_at: string
}

export type ScanTask = {
  id: string
  runtime_id: string
  status: string
  duration_ms: number | null
  agents_found: number
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export type ScanRun = {
  id: string
  status: string
  triggered_by: string
  started_at: string | null
  finished_at: string | null
  total: number
  succeeded: number
  ok?: number
  failed: number
  concurrency: number
  live: { done: number; ok: number; failed: number; status: string | null }
  tasks: ScanTask[]
}

export type ScanRunSummary = {
  id: string
  status: string
  triggered_by?: string
  started?: string | null
  started_at?: string | null
  finished?: string | null
  finished_at?: string | null
  total: number
  succeeded: number
  ok?: number
  failed: number
  concurrency?: number
  live?: { done: number; ok: number; failed: number; status: string | null }
}

export type SnapshotSummary = {
  id: string
  runtime_id: string
  created_at: string | null
  agents_found: number
}

export type HostSummary = {
  id: string
  name: string
  hostname: string | null
  source: string
  group: string | null
  enabled: boolean
  tags: Record<string, unknown> | string[] | null
  runtimes?: Runtime[]
}

export type MachineInstallation = {
  id: string
  agent: string
  status: string
  detected: boolean
  version: string | null
  channel?: string | null
  version_state?: string
  latest_available?: string | null
  package?: string | null
  source?: string | null
  release_url?: string | null
  exec_path: string | null
  install_method: string | null
  config_dir: string | null
  config_status: string
  error: string | null
  config_summary: {
    model: string | null
    provider: string | null
    base_url: string | null
    parse_status: string | null
    resolution: string | null
    channel?: string | null
  } | null
}

export type MachineRuntime = {
  id: string
  key: string
  kind: string
  os_name: string | null
  collect_user?: string | null
  reachable: boolean | null
  stale: boolean | null
  agents_installed: number
  last_error: string | null
  installations: MachineInstallation[]
}

export type MachineDetail = {
  id: string
  name: string
  hostname: string | null
  enabled: boolean
  agents_detected: number
  runtimes: MachineRuntime[]
}

export type AgentViewInstallation = {
  id: string
  runtime_id?: string
  host: string
  runtime_key: string
  kind: string
  os_name?: string | null
  arch?: string | null
  ssh_target?: string | null
  collect_user: string | null
  status: string
  detected: boolean
  version: string | null
  install_method: string | null
  config_status: string
  config_summary: {
    model: string | null
    provider: string | null
    base_url: string | null
    parse_status: string | null
    resolution: string | null
    channel?: string | null
  } | null
  channel?: string | null
  version_state: string
  latest_available?: string | null
  package?: string | null
  source?: string | null
}

export type AgentViewResponse = {
  agent: string
  name: string
  release_url?: string | null
  detected_count: number
  consistent_configs: boolean
  config_groups: { signature: string; machines: string[]; count: number }[]
  installations: AgentViewInstallation[]
  version: {
    package: string | null
    latest_available: string | null
    source: string
    release_url?: string | null
    latest_installed: string | null
    distinct_versions: string[]
    up_to_date: number
    behind: number
    unknown_source: boolean
    error?: string
  }
}

export type ScheduleConfig = {
  enabled: boolean
  interval_seconds: number
  running?: boolean
  next_run_at?: string | null
  last_run_at?: string | null
  [key: string]: unknown
}

export type SchedulePatch = {
  enabled?: boolean
  interval_seconds?: number
}

export type FleetExportData = {
  counts?: {
    hosts?: number
    runtimes?: number
    installations?: number
  }
  [key: string]: unknown
}

export type TokenCheckResult = {
  valid: boolean
  authRequired: boolean
  message?: string
}

export type DiffChange = { path: string; kind: string; a: unknown; b: unknown }

export type InstallationDiffSide = {
  id: string
  agent: string
  runtime_id: string
  runtime?: RuntimeRef | null
}

export type InstallationDiff = {
  kind: string
  same_agent: boolean
  identical: boolean
  a: InstallationDiffSide
  b: InstallationDiffSide
  changes: DiffChange[]
}

export type SnapshotDiffSide = {
  id: string
  runtime_id: string
  runtime?: RuntimeRef | null
  created_at?: string | null
}

export type SnapshotDiff = {
  kind: string
  identical: boolean
  a: SnapshotDiffSide
  b: SnapshotDiffSide
  per_agent: Record<string, DiffChange[]>
  changes: DiffChange[]
}

export type CompareCandidate = {
  installation_id: string
  agent: string
  status: string
  version: string | null
  runtime_id: string
  host: string | null
  runtime_key: string | null
  kind: string | null
  user: string | null
  model: string | null
  config_status: string
  collected_at: string | null
}

export type SystemVersion = {
  version: string
  commit: string
  commit_short: string
  build_time: string | null
  is_release: boolean
}

export type NotificationConfig = {
  webhook_enabled: boolean
  webhook_url: string | null
  has_secret: boolean
  webhook_secret_masked: string | null
  base_url: string
}

export type NotificationConfigUpdate = {
  webhook_enabled?: boolean
  webhook_url?: string | null
  webhook_secret?: string | null
  base_url?: string | null
}

export type UsageMetrics = {
  requests: number
  ok_requests: number
  error_requests: number
  error_rate: number
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  reasoning_tokens: number
  total_tokens: number
  billable_tokens: number
  cache_hit_rate: number
  avg_ms: number | null
  avg_ttft_ms: number | null
  share?: number
}

export type UsageDailyPoint = UsageMetrics & {
  day: string
}

export type UsageMachineRow = UsageMetrics & {
  runtime_id: string
  host: string
  runtime_key: string
  kind: string
  label: string
  sync_status: 'ok' | 'missing' | 'error' | 'never' | string
  computer_id: string | null
  source_path: string | null
  records_scanned: number
  last_record_at: string | null
  last_sync_at: string | null
  last_error: string | null
}

export type UsageModelRow = UsageMetrics & {
  model: string
  provider: string
}

export type UsageProviderRow = UsageMetrics & {
  provider: string
}

export type UsageAgentRow = UsageMetrics & {
  agent: string
}

export type UsageSummary = {
  window: {
    days: number | null
    start_day: string | null
    end_day: string | null
    tz_offset_minutes: number
  }
  last_sync_at: string | null
  totals: UsageMetrics & {
    active_machines: number
    synced_machines: number
    total_machines: number
  }
  daily: UsageDailyPoint[]
  by_machine: UsageMachineRow[]
  by_model: UsageModelRow[]
  by_provider: UsageProviderRow[]
  by_agent: UsageAgentRow[]
  filters: {
    machines: {
      runtime_id: string
      host: string
      runtime_key: string
      label: string
      kind: string
    }[]
    providers: string[]
    agents: string[]
  }
}

export type UsageSyncResponse = {
  ok: boolean
  days: number
  tz_offset_minutes: number
  total_runtimes: number
  synced: number
  missing: number
  errors: number
  synced_at: string | null
  results: {
    runtime_id: string
    host: string
    runtime_key: string
    status: string
    records_scanned: number
    buckets: number
    computer_id: string | null
    last_record_at: string | null
    error: string | null
  }[]
}

export type SessionSummary = {
  id: string
  runtime_id: string
  host_name: string
  agent_id: string
  session_key: string
  title: string
  project_path: string | null
  project_name: string
  file_path: string | null
  started_at: string | null
  updated_at: string | null
  message_count: number
  token_count: number | null
  is_pinned: boolean
  summary: string | null
  resume_command: string
  has_cached_transcript: boolean
}

export type SessionsResponse = {
  items: SessionSummary[]
  total: number
  facets: {
    agents: string[]
    hosts: string[]
    projects: string[]
  }
}

export type ToolCall = {
  id?: string
  name?: string
  input?: unknown
  arguments?: unknown
  result?: unknown
  output?: unknown
}

export type ConversationTurn = {
  role: 'user' | 'assistant' | 'tool'
  content: string
  thinking?: string | null
  tool_calls?: ToolCall[] | null
  timestamp?: string | null
}

export type SessionTranscriptResponse = {
  session_id: string
  turns: ConversationTurn[]
  has_secrets_masked: boolean
  masked_count: number
  cached: boolean
  cached_at: string | null
}

export type UpgradeTask = {
  task_id: string
  installation_id: string
  runtime_id: string
  agent: string
  host: string
  status: 'pending' | 'running' | 'completed' | 'failed'
  started_at: number
  finished_at?: number | null
  duration_ms: number
  ok?: boolean | null
  exit_code?: number | null
  stdout: string
  stderr: string
  error?: string | null
  old_version?: string | null
  new_version?: string | null
  scan_refreshed?: boolean
}

// For backwards compatibility
export type UpgradeResult = UpgradeTask

export type InventoryRawResponse = {
  ok: boolean
  exists: boolean
  path: string
  content: string
  example_content: string
}

export type InventoryValidateResponse = {
  ok: boolean
  valid: boolean
  error: string | null
  summary: {
    type?: string
    host_count?: number
    hosts_count?: number
    hosts?: string[]
    wsl_count?: number
    kinds?: Record<string, number>
    [key: string]: unknown
  }
}

export type InventorySaveResponse = {
  ok: boolean
  path: string
  summary?: Record<string, unknown>
  sync_result?: Record<string, unknown>
}

export type AntigravityClientStatus = {
  client_id: string
  is_default: boolean
  configured: boolean
  masked_secret: string | null
  source: 'env' | 'file' | 'none'
}

export type AntigravitySettingsResponse = {
  ok: boolean
  clients: AntigravityClientStatus[]
}

export type InventoryHostRuntime = {
  id: string
  key: string
  kind: string
  transport: string
  enabled: boolean
  reachable: boolean | null
  last_seen_at: string | null
}

export type InventoryHost = {
  id: string
  name: string
  hostname: string
  description?: string
  inventory_source?: string
  group?: string
  tags?: Record<string, unknown>
  ssh_host?: string
  ssh_port?: number
  ssh_user?: string
  proxy?: string
  runner_enabled: boolean
  runner_max_concurrency: number
  runner_labels: string[]
  target_repos: string[]
  enabled: boolean
  created_at?: string
  updated_at?: string
  runtimes?: InventoryHostRuntime[]
  runtimes_count?: number
}

export type InventoryHostPayload = {
  name?: string
  hostname?: string
  description?: string
  group?: string
  tags?: Record<string, unknown>
  ssh_host?: string
  ssh_port?: number
  ssh_user?: string
  proxy?: string
  runner_enabled?: boolean
  runner_max_concurrency?: number
  runner_labels?: string[]
  target_repos?: string[]
  enabled?: boolean
}

export type SSHTestResult = {
  ok: boolean
  host: string
  ssh_target: string
  latency_ms?: number
  banner?: string
  error?: string
  suggestion?: string
  uname?: string
}
