import type {
  AgentViewInstallation,
  AgentViewResponse,
  InstallationDiffSide,
  Runtime,
} from '../../api'
import type { UpgradeTarget } from '../../components/UpgradeModal'

export const ALL_AGENT_IDS = [
  'claude',
  'codex',
  'agy',
  'opencode',
  'pi',
  'hermes',
  'codebuddy',
  'qoder',
] as const

export interface AgentSummary {
  count: number
  behind: number
  variants: number
}

export interface ParsedVariantSignature {
  model: string
  provider: string
  endpoint: string
}

export function buildInitialAgentSummaries(runtimes: Runtime[]): Record<string, AgentSummary> {
  const map: Record<string, AgentSummary> = {}
  for (const aid of ALL_AGENT_IDS) {
    map[aid] = { count: 0, behind: 0, variants: 1 }
  }
  for (const rt of runtimes) {
    for (const ad of rt.agent_details || []) {
      if (map[ad.agent]) {
        map[ad.agent].count++
        if (ad.version_state === 'behind') {
          map[ad.agent].behind++
        }
      }
    }
  }
  return map
}

export function mergeAgentViewSummaries(
  prev: Record<string, AgentSummary>,
  views: (AgentViewResponse | null)[]
): Record<string, AgentSummary> {
  const updated = { ...prev }
  for (const v of views) {
    if (v && updated[v.agent]) {
      updated[v.agent] = {
        count: v.detected_count,
        behind: v.version?.behind ?? updated[v.agent].behind,
        variants: v.config_groups?.length || 1,
      }
    }
  }
  return updated
}

export function toggleInstallationSelection(selected: string[], instId: string): string[] {
  if (selected.includes(instId)) {
    return selected.filter((id) => id !== instId)
  }
  if (selected.length >= 2) {
    return [selected[1], instId]
  }
  return [...selected, instId]
}

export function findBaselineComparisonIds(
  data: AgentViewResponse | null,
  groupMachines: string[],
  targetBaselineIdx: number
): [string, string] | null {
  if (!data || !data.config_groups || data.config_groups.length < 2) return null
  const baselineGroup = data.config_groups[targetBaselineIdx] || data.config_groups[0]
  const baselineMachines = baselineGroup.machines
  const instA = data.installations.find((i) =>
    baselineMachines.includes(`${i.host}/${i.runtime_key}`)
  )
  const instB = data.installations.find((i) =>
    groupMachines.includes(`${i.host}/${i.runtime_key}`)
  )
  return instA && instB ? [instA.id, instB.id] : null
}

export function sortInstallationsByHost(
  installations: AgentViewInstallation[]
): AgentViewInstallation[] {
  return installations
    .slice()
    .sort((a, b) => (a.host + a.runtime_key).localeCompare(b.host + b.runtime_key))
}

export function parseVariantSignature(signature: string): ParsedVariantSignature {
  const parts = signature.split(' / ')
  return {
    model: parts[0] || '—',
    provider: parts[1] || '—',
    endpoint: parts[2] || '—',
  }
}

export function formatDiffSideLabel(side: InstallationDiffSide): string {
  if (!side.runtime) return side.id
  return (
    side.runtime.host +
    (side.runtime.key && side.runtime.key !== 'native' ? ` [${side.runtime.key}]` : '')
  )
}

export function formatDiffValue(val: unknown): string | null {
  if (val === null || val === undefined) return null
  return String(typeof val === 'object' ? JSON.stringify(val) : val)
}

export function buildUpgradeTarget(
  data: AgentViewResponse,
  inst: AgentViewInstallation
): UpgradeTarget {
  return {
    agent: data.agent,
    currentVersion: inst.version,
    latestVersion: data.version?.latest_available,
    host: inst.host,
    runtimeKey: inst.runtime_key,
    osName: inst.os_name,
    packageName: data.version?.package,
    releaseUrl: data.release_url,
    installationId: inst.id,
    runtimeId: inst.runtime_id,
  }
}
