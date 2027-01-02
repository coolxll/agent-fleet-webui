import type { HostSummary, MachineDetail, MachineInstallation, Runtime } from '../../api'
import type { TranslationFn } from '../../i18n'

export type HostAgentDetailRow = NonNullable<Runtime['agent_details']>[number] & {
  host: string
  rtKey: string
  osName: string | null
  instId?: string
  rtId: string
}

export type MachineInstallationRow = MachineInstallation & {
  runtimeKey: string
  runtimeKind: string
  runtimeId: string
}

export type MachineFilterMode = 'all' | 'online' | 'behind'

export function formatAgo(iso: string | null, t: TranslationFn, nowMs = Date.now()): string {
  if (!iso) return ''
  const then = new Date(iso).getTime()
  const secs = Math.max(0, Math.floor((nowMs - then) / 1000))
  if (secs < 60) return t('time.ago.s', { n: secs })
  if (secs < 3600) return t('time.ago.m', { n: Math.floor(secs / 60) })
  if (secs < 86400) return t('time.ago.h', { n: Math.floor(secs / 3600) })
  return t('time.ago.d', { n: Math.floor(secs / 86400) })
}

export function isLocalHost(host: HostSummary): boolean {
  const rts = host.runtimes || []
  return host.name.includes('local') || rts.some((rt) => rt.transport === 'local')
}

export function chooseDefaultHostId(
  hosts: HostSummary[],
  prevId: string | null,
  savedId: string | null
): string | null {
  if (prevId && hosts.some((h) => h.id === prevId)) {
    return prevId
  }
  if (savedId && hosts.some((h) => h.id === savedId)) {
    return savedId
  }
  const local = hosts.find((h) => isLocalHost(h))
  return local ? local.id : hosts[0]?.id || null
}

export function filterAndSortHosts(
  hosts: HostSummary[],
  search: string,
  filterMode: MachineFilterMode
): HostSummary[] {
  let list = [...hosts]
  // Pin local host to top
  list.sort((a, b) => {
    const aIsLocal = isLocalHost(a)
    const bIsLocal = isLocalHost(b)
    if (aIsLocal && !bIsLocal) return -1
    if (!aIsLocal && bIsLocal) return 1
    return a.name.localeCompare(b.name)
  })

  if (search.trim()) {
    const q = search.toLowerCase()
    list = list.filter(
      (h) =>
        h.name.toLowerCase().includes(q) ||
        (h.hostname && h.hostname.toLowerCase().includes(q))
    )
  }

  if (filterMode === 'online') {
    list = list.filter((h) => h.runtimes?.some((r) => r.reachable === true))
  } else if (filterMode === 'behind') {
    list = list.filter((h) =>
      h.runtimes?.some((r) =>
        r.agent_details?.some((ad) => ad.version_state === 'behind')
      )
    )
  }
  return list
}

export function countTotalBehindAgents(hosts: HostSummary[]): number {
  let count = 0
  for (const h of hosts) {
    for (const rt of h.runtimes || []) {
      for (const ad of rt.agent_details || []) {
        if (ad.version_state === 'behind') count++
      }
    }
  }
  return count
}

export function getHostLastSuccess(host: HostSummary): string | undefined {
  return (host.runtimes || [])
    .map((r) => r.last_success_at)
    .filter((v): v is string => Boolean(v))
    .sort()
    .reverse()[0]
}

export function getHostAgentDetails(host: HostSummary): HostAgentDetailRow[] {
  const agentDetails: HostAgentDetailRow[] = []
  const seenAgents = new Set<string>()
  for (const rt of host.runtimes || []) {
    for (const ad of rt.agent_details || []) {
      if (!seenAgents.has(ad.agent)) {
        seenAgents.add(ad.agent)
        agentDetails.push({
          ...ad,
          host: host.name,
          rtKey: rt.key,
          osName: rt.os_name,
          instId: ad.id,
          rtId: rt.id,
        })
      }
    }
  }
  return agentDetails
}

export function getHostOsSummary(host: HostSummary): string {
  return Array.from(
    new Set(
      (host.runtimes || [])
        .map((r) => {
          const parts = [r.os_name || r.kind]
          if (r.arch) parts.push(r.arch)
          return parts.filter(Boolean).join(' ')
        })
        .filter(Boolean)
    )
  ).join(' · ')
}

export function getHostUserSummary(host: HostSummary): string {
  return Array.from(
    new Set((host.runtimes || []).map((r) => r.collect_user).filter(Boolean))
  ).join(', ')
}

export function getCurrentInstallations(
  hostDetail: MachineDetail | null,
  activeRuntimeKey: string
): MachineInstallationRow[] {
  if (!hostDetail) return []
  let rts = hostDetail.runtimes || []
  if (activeRuntimeKey !== 'all') {
    rts = rts.filter((r) => r.key === activeRuntimeKey)
  }
  return rts.flatMap((r) =>
    (r.installations || []).map((i) => ({
      ...i,
      runtimeKey: r.key,
      runtimeKind: r.kind,
      runtimeId: r.id,
    }))
  )
}
