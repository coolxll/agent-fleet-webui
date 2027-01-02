import type {
  HerdrObservation,
  HerdrSession,
  HerdrWorkspace,
  PaseoObservation,
  PaseoSession,
} from '../../daemonApi'

export type StatusFilter = 'all' | 'running' | 'stopped' | 'not_installed' | 'error' | 'upgrades'
export type GroupByDimension = 'machine' | 'daemon'
export type ServiceFilter = 'all' | 'paseo' | 'herdr'

export type UnifiedDaemonRow = {
  key: string
  service: 'paseo' | 'herdr'
  serviceLabel: string
  runtime_id: string
  host_id: string
  host: string
  runtime_key: string
  enabled: boolean
  status: string
  installed: boolean | null
  version: string | null
  cli_version: string | null
  latest_version?: string | null
  upgrade_available?: boolean
  package?: string | null
  release_url?: string | null
  checked_at: string | null
  last_success_at: string | null
  stale: boolean
  error_code: string | null
  error: string | null
  endpoint: string | null
  workspaces: HerdrWorkspace[]
  sessions: Array<HerdrSession | PaseoSession>
  sessions_status: string
  isWin: boolean
}

export type MachineDaemonGroup = {
  key: string
  host_id: string
  host: string
  runtime_id: string
  runtime_key: string
  isWin: boolean
  herdr?: HerdrObservation
  paseo?: PaseoObservation
}

export type DaemonStats = {
  running: number
  stopped: number
  notInstalled: number
  error: number
  upgrades: number
  total: number
  machinesCount: number
}
