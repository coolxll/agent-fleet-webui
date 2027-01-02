import type { HerdrObservation, PaseoObservation } from '../../daemonApi'
import type {
  DaemonStats,
  MachineDaemonGroup,
  ServiceFilter,
  StatusFilter,
  UnifiedDaemonRow,
} from './types'

export function getDaemonStatusLabel(status: string, zh: boolean): string {
  const labels: Record<string, string> = {
    unknown: zh ? '尚未检查' : 'Not checked',
    running: zh ? '运行中' : 'Running',
    not_installed: zh ? '未安装 / 缺失' : 'Not installed',
    stopped: zh ? '未启动' : 'Stopped',
    not_ready: zh ? '尚未就绪' : 'Not ready',
    connection_failed: zh ? '连接失败' : 'Connection failed',
    authentication_failed: zh ? '认证失败' : 'Auth failed',
    unsupported: zh ? '接口不兼容' : 'Unsupported',
    timeout: zh ? '检查超时' : 'Timed out',
    internal_error: zh ? '检查失败' : 'Failed',
    ok: zh ? '正常' : 'Available',
    unavailable: zh ? '不可用' : 'Unavailable',
  }
  return labels[status] || status
}

export function formatDaemonDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '—'
}

export function checkIsWin(host: string, transport?: string): boolean {
  return host.endsWith('-win') || transport === 'windows'
}

export function buildUnifiedDaemonRows({
  herdrItems,
  paseoItems,
  filter,
  excludeWin,
  search,
}: {
  herdrItems: HerdrObservation[]
  paseoItems: PaseoObservation[]
  filter: ServiceFilter
  excludeWin: boolean
  search: string
}): UnifiedDaemonRow[] {
  const list: UnifiedDaemonRow[] = []

  if (filter === 'all' || filter === 'herdr') {
    for (const item of herdrItems) {
      const isWin = checkIsWin(item.host, item.connection.transport)
      if (excludeWin && isWin) continue

      list.push({
        key: `herdr:${item.runtime_id}`,
        service: 'herdr',
        serviceLabel: 'Herdr',
        runtime_id: item.runtime_id,
        host_id: item.host_id,
        host: item.host,
        runtime_key: item.runtime_key,
        enabled: item.enabled,
        status: item.status,
        installed: item.installed,
        version: item.version,
        cli_version: item.cli_version,
        latest_version: item.latest_version,
        upgrade_available: item.upgrade_available,
        package: item.package,
        release_url: item.release_url,
        checked_at: item.checked_at,
        last_success_at: item.last_success_at,
        stale: item.stale,
        error_code: item.error_code,
        error: item.error,
        endpoint: item.connection.socket,
        workspaces: item.workspaces || [],
        sessions: item.sessions || [],
        sessions_status: item.sessions_status,
        isWin,
      })
    }
  }

  if (filter === 'all' || filter === 'paseo') {
    for (const item of paseoItems) {
      const isWin = checkIsWin(item.host, item.connection.transport)
      if (excludeWin && isWin) continue

      list.push({
        key: `paseo:${item.runtime_id}`,
        service: 'paseo',
        serviceLabel: 'Paseo',
        runtime_id: item.runtime_id,
        host_id: item.host_id,
        host: item.host,
        runtime_key: item.runtime_key,
        enabled: item.enabled,
        status: item.status,
        installed: item.installed,
        version: item.version,
        cli_version: item.cli_version,
        latest_version: item.latest_version,
        upgrade_available: item.upgrade_available,
        package: item.package,
        release_url: item.release_url,
        checked_at: item.checked_at,
        last_success_at: item.last_success_at,
        stale: item.stale,
        error_code: item.error_code,
        error: item.error,
        endpoint: item.connection.endpoint,
        workspaces: [],
        sessions: item.sessions || [],
        sessions_status: item.sessions_status,
        isWin,
      })
    }
  }

  list.sort((a, b) => {
    if (a.host !== b.host) return a.host.localeCompare(b.host)
    if (a.runtime_key !== b.runtime_key) return a.runtime_key.localeCompare(b.runtime_key)
    return a.service.localeCompare(b.service)
  })

  if (!search.trim()) return list
  const q = search.toLowerCase()
  return list.filter(
    (r) =>
      r.host.toLowerCase().includes(q) ||
      r.runtime_key.toLowerCase().includes(q) ||
      r.serviceLabel.toLowerCase().includes(q) ||
      (r.endpoint && r.endpoint.toLowerCase().includes(q))
  )
}

export function buildMachineDaemonGroups({
  herdrItems,
  paseoItems,
  excludeWin,
  search,
}: {
  herdrItems: HerdrObservation[]
  paseoItems: PaseoObservation[]
  excludeWin: boolean
  search: string
}): MachineDaemonGroup[] {
  const map = new Map<string, MachineDaemonGroup>()

  for (const h of herdrItems) {
    const isWin = checkIsWin(h.host, h.connection.transport)
    if (excludeWin && isWin) continue
    const key = h.runtime_id || h.host
    const existing = map.get(key)
    if (!existing) {
      map.set(key, {
        key,
        host_id: h.host_id,
        host: h.host,
        runtime_id: h.runtime_id,
        runtime_key: h.runtime_key,
        isWin,
        herdr: h,
      })
    } else {
      existing.herdr = h
    }
  }

  for (const p of paseoItems) {
    const isWin = checkIsWin(p.host, p.connection.transport)
    if (excludeWin && isWin) continue
    const key = p.runtime_id || p.host
    const existing = map.get(key)
    if (!existing) {
      map.set(key, {
        key,
        host_id: p.host_id,
        host: p.host,
        runtime_id: p.runtime_id,
        runtime_key: p.runtime_key,
        isWin,
        paseo: p,
      })
    } else {
      existing.paseo = p
    }
  }

  const list = Array.from(map.values())
  list.sort((a, b) => {
    if (a.host !== b.host) return a.host.localeCompare(b.host)
    return a.runtime_key.localeCompare(b.runtime_key)
  })

  if (!search.trim()) return list
  const q = search.toLowerCase()
  return list.filter(
    (m) =>
      m.host.toLowerCase().includes(q) ||
      m.runtime_key.toLowerCase().includes(q) ||
      (m.herdr?.connection.socket && m.herdr.connection.socket.toLowerCase().includes(q)) ||
      (m.paseo?.connection.endpoint && m.paseo.connection.endpoint.toLowerCase().includes(q))
  )
}

export function computeDaemonStats(rows: UnifiedDaemonRow[], machinesCount: number): DaemonStats {
  let running = 0
  let stopped = 0
  let notInstalled = 0
  let error = 0
  let upgrades = 0

  for (const r of rows) {
    if (r.status === 'running') running++
    else if (r.status === 'stopped' || r.status === 'not_ready') stopped++
    else if (r.status === 'not_installed' || r.installed === false) notInstalled++
    else error++

    if (r.upgrade_available && r.latest_version) upgrades++
  }

  return {
    running,
    stopped,
    notInstalled,
    error,
    upgrades,
    total: rows.length,
    machinesCount,
  }
}

export type DaemonStatusSubject = {
  status: string
  installed?: boolean | null
  error?: string | null
  upgrade_available?: boolean
  latest_version?: string | null
}

export function matchesDaemonStatus(subject: DaemonStatusSubject | undefined, statusFilter: StatusFilter): boolean {
  if (statusFilter === 'all') return true
  if (!subject) return false
  if (statusFilter === 'running') return subject.status === 'running'
  if (statusFilter === 'stopped') {
    return subject.status === 'stopped' || subject.status === 'not_ready'
  }
  if (statusFilter === 'not_installed') {
    return subject.status === 'not_installed' || subject.installed === false
  }
  if (statusFilter === 'error') {
    return (
      subject.status === 'internal_error' ||
      subject.status === 'timeout' ||
      subject.status === 'connection_failed' ||
      subject.status === 'authentication_failed' ||
      subject.status === 'unsupported' ||
      Boolean(subject.error)
    )
  }
  if (statusFilter === 'upgrades') {
    return Boolean(subject.upgrade_available && subject.latest_version)
  }
  return true
}

export function filterDaemonRows(rows: UnifiedDaemonRow[], statusFilter: StatusFilter): UnifiedDaemonRow[] {
  if (statusFilter === 'all') return rows
  return rows.filter((r) => matchesDaemonStatus(r, statusFilter))
}

export function filterMachineGroups(
  groups: MachineDaemonGroup[],
  statusFilter: StatusFilter
): MachineDaemonGroup[] {
  if (statusFilter === 'all') return groups
  return groups.filter(
    (m) => matchesDaemonStatus(m.herdr, statusFilter) || matchesDaemonStatus(m.paseo, statusFilter)
  )
}
