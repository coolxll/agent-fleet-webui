import { apiGet, apiPost } from './client'
import type {
  AgentMeta,
  AgentViewResponse,
  CompareCandidate,
  FleetExportData,
  InstallationDiff,
  MatrixColumn,
  Overview,
  ScanRun,
  ScanRunSummary,
  ScheduleConfig,
  SchedulePatch,
  SnapshotDiff,
  SnapshotSummary,
} from './types'

export const fleetApi = {
  agents: () => apiGet<{ agents: AgentMeta[] }>('/agents'),
  overview: () => apiGet<Overview>('/overview'),
  matrix: () =>
    apiGet<{ agents: AgentMeta[]; columns: MatrixColumn[]; stale_after_s: number }>('/matrix'),
  scans: () => apiGet<{ runs: ScanRunSummary[] }>('/scans'),
  snapshots: (runtimeId?: string, limit = 100) => {
    const q = new URLSearchParams()
    if (runtimeId) q.set('runtime_id', runtimeId)
    q.set('limit', String(limit))
    return apiGet<{ snapshots: SnapshotSummary[] }>('/snapshots?' + q.toString())
  },
  compare: (agentId: string) =>
    apiGet<{ agent: string; candidates: CompareCandidate[] }>('/compare/' + agentId),
  agentView: (agentId: string) => apiGet<AgentViewResponse>('/agent-view/' + agentId),
  diffInstallations: (a: string, b: string) =>
    apiGet<InstallationDiff>('/diff/installations?a=' + a + '&b=' + b),
  diffSnapshots: (a: string, b: string) =>
    apiGet<SnapshotDiff>('/diff/snapshots?a=' + a + '&b=' + b),
  scan: (id: string) => apiGet<ScanRun>('/scan/' + id),
  activeScans: () => apiGet<{ runs: ScanRunSummary[] }>('/scan/active'),
  startScan: (runtimeIds: string[] | null) =>
    apiPost<{ run_id: string; total: number }>('/scan', {
      runtime_ids: runtimeIds ?? [],
      all: !runtimeIds,
    }),
  updates: () =>
    apiGet<
      Record<
        string,
        {
          source: string
          package: string | null
          latest_available: string | null
          release_url?: string | null
        }
      >
    >('/updates'),
  getSchedule: () => apiGet<ScheduleConfig>('/schedule'),
  updateSchedule: (patch: SchedulePatch) => apiPost<ScheduleConfig>('/schedule', patch, 'PUT'),
  exportData: () => apiGet<FleetExportData>('/export'),
}
