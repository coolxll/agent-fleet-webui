import { useEffect, useMemo, useState } from 'react'
import {
  getDaemons,
  refreshDaemons,
  refreshPaseo,
  refreshHerdr,
  type PaseoObservation,
  type HerdrObservation,
} from '../daemonApi'
import UpgradeModal, { type UpgradeTarget } from '../components/UpgradeModal'
import { useI18n } from '../i18n'
import {
  buildMachineDaemonGroups,
  buildUnifiedDaemonRows,
  computeDaemonStats,
  filterDaemonRows,
  filterMachineGroups,
} from './daemons/helpers'
import type { GroupByDimension, ServiceFilter, StatusFilter } from './daemons/types'
import DaemonsToolbar from './daemons/DaemonsToolbar'
import MachineDaemonsView from './daemons/MachineDaemonsView'
import DaemonRowsView from './daemons/DaemonRowsView'
import './daemons.css'

type Props = {
  refreshSignal?: number
  setToast?: (message: string) => void
  runtimeId?: string
  compact?: boolean
  serviceFilterDefault?: ServiceFilter
}

export function RuntimeDaemonsSummary({
  runtimeId,
  refreshSignal,
  setToast,
}: {
  runtimeId: string
  refreshSignal?: number
  setToast?: (msg: string) => void
}) {
  return <DaemonsView runtimeId={runtimeId} refreshSignal={refreshSignal} setToast={setToast} compact />
}

export default function DaemonsView({
  refreshSignal,
  setToast,
  runtimeId,
  compact = false,
  serviceFilterDefault = 'all',
}: Props) {
  const { language } = useI18n()
  const zh = language === 'zh'
  const [groupBy, setGroupBy] = useState<GroupByDimension>(() => {
    return (localStorage.getItem('fleet_daemons_group_by') as GroupByDimension) || 'machine'
  })
  const [excludeWin, setExcludeWin] = useState<boolean>(() => {
    const saved = localStorage.getItem('fleet_daemons_exclude_win')
    return saved === null ? true : saved !== 'false'
  })
  const [filter, setFilter] = useState<ServiceFilter>(serviceFilterDefault)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [search, setSearch] = useState('')
  const [viewMode, setViewMode] = useState<'table' | 'cards'>(() => {
    return (localStorage.getItem('fleet_daemons_view_mode') as 'table' | 'cards') || 'table'
  })
  const [paseoItems, setPaseoItems] = useState<PaseoObservation[]>([])
  const [herdrItems, setHerdrItems] = useState<HerdrObservation[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(new Set())
  const [upgradeTarget, setUpgradeTarget] = useState<UpgradeTarget | null>(null)

  const toggleExpand = (key: string) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const handleSetViewMode = (mode: 'table' | 'cards') => {
    setViewMode(mode)
    localStorage.setItem('fleet_daemons_view_mode', mode)
  }

  const handleSetGroupBy = (dim: GroupByDimension) => {
    setGroupBy(dim)
    localStorage.setItem('fleet_daemons_group_by', dim)
  }

  const handleToggleExcludeWin = (checked: boolean) => {
    setExcludeWin(checked)
    localStorage.setItem('fleet_daemons_exclude_win', checked ? 'true' : 'false')
  }

  useEffect(() => {
    let active = true
    setLoading(true)
    getDaemons(runtimeId)
      .then((res) => {
        if (!active) return
        setPaseoItems(res.paseo || [])
        setHerdrItems(res.herdr || [])
        setError(null)
      })
      .catch((e: unknown) => {
        if (active) setError(e instanceof Error ? e.message : String(e))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [runtimeId, refreshSignal])

  async function handleRefreshAll() {
    setBusy('all')
    setError(null)
    try {
      const res = await refreshDaemons(runtimeId ? [runtimeId] : undefined)
      setPaseoItems(res.paseo || [])
      setHerdrItems(res.herdr || [])
      setToast?.(zh ? '所有守护服务检查完成' : 'All daemon checks completed')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  async function handleRefreshOne(service: 'paseo' | 'herdr', targetRuntimeId: string) {
    const key = `${service}:${targetRuntimeId}`
    setBusy(key)
    setError(null)
    try {
      if (service === 'paseo') {
        const res = await refreshPaseo([targetRuntimeId])
        setPaseoItems((old) =>
          old.map((row) => res.items.find((x) => x.runtime_id === row.runtime_id) || row)
        )
      } else {
        const res = await refreshHerdr([targetRuntimeId])
        setHerdrItems((old) =>
          old.map((row) => res.items.find((x) => x.runtime_id === row.runtime_id) || row)
        )
      }
      setToast?.(
        zh
          ? `${service === 'paseo' ? 'Paseo' : 'Herdr'} 状态检查完成`
          : `${service === 'paseo' ? 'Paseo' : 'Herdr'} check completed`
      )
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  async function handleRefreshMachine(targetRuntimeId: string) {
    const key = `machine:${targetRuntimeId}`
    setBusy(key)
    setError(null)
    try {
      const res = await refreshDaemons([targetRuntimeId])
      setPaseoItems((old) =>
        old.map((row) => res.paseo.find((x) => x.runtime_id === row.runtime_id) || row)
      )
      setHerdrItems((old) =>
        old.map((row) => res.herdr.find((x) => x.runtime_id === row.runtime_id) || row)
      )
      setToast?.(zh ? '机器守护服务刷新完成' : 'Machine daemons refreshed')
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const allDaemonRows = useMemo(
    () => buildUnifiedDaemonRows({ herdrItems, paseoItems, filter, excludeWin, search }),
    [excludeWin, filter, herdrItems, paseoItems, search]
  )

  const machineGroups = useMemo(
    () => buildMachineDaemonGroups({ herdrItems, paseoItems, excludeWin, search }),
    [excludeWin, herdrItems, paseoItems, search]
  )

  const stats = useMemo(
    () => computeDaemonStats(allDaemonRows, machineGroups.length),
    [allDaemonRows, machineGroups.length]
  )

  const daemonRows = useMemo(
    () => filterDaemonRows(allDaemonRows, statusFilter),
    [allDaemonRows, statusFilter]
  )

  const filteredMachineGroups = useMemo(
    () => filterMachineGroups(machineGroups, statusFilter),
    [machineGroups, statusFilter]
  )

  return (
    <section className={'daemons-view' + (compact ? ' daemons-compact' : '')}>
      <DaemonsToolbar
        compact={compact}
        zh={zh}
        groupBy={groupBy}
        filter={filter}
        excludeWin={excludeWin}
        statusFilter={statusFilter}
        search={search}
        viewMode={viewMode}
        busy={busy}
        loading={loading}
        stats={stats}
        machineGroupsCount={machineGroups.length}
        filteredMachineGroupsCount={filteredMachineGroups.length}
        allDaemonRowsCount={allDaemonRows.length}
        filteredDaemonRowsCount={daemonRows.length}
        onSetGroupBy={handleSetGroupBy}
        onSetFilter={setFilter}
        onToggleExcludeWin={handleToggleExcludeWin}
        onSetStatusFilter={setStatusFilter}
        onSetSearch={setSearch}
        onSetViewMode={handleSetViewMode}
        onRefreshAll={handleRefreshAll}
        onResetFilters={() => {
          setStatusFilter('all')
          setSearch('')
          handleToggleExcludeWin(true)
        }}
      />

      {error && (
        <div role="alert" className="daemon-error" style={{ marginBottom: 12 }}>
          {error}
        </div>
      )}
      {loading && !allDaemonRows.length && (
        <p className="muted">{zh ? '正在读取守护服务状态…' : 'Loading daemons status…'}</p>
      )}

      {groupBy === 'machine' ? (
        <MachineDaemonsView
          viewMode={viewMode}
          groups={filteredMachineGroups}
          expandedKeys={expandedKeys}
          busy={busy}
          loading={loading}
          zh={zh}
          onToggleExpand={toggleExpand}
          onRefreshMachine={handleRefreshMachine}
          onRefreshOne={handleRefreshOne}
          onSelectUpgrade={setUpgradeTarget}
        />
      ) : (
        <DaemonRowsView
          viewMode={viewMode}
          rows={daemonRows}
          expandedKeys={expandedKeys}
          busy={busy}
          loading={loading}
          zh={zh}
          onToggleExpand={toggleExpand}
          onRefreshOne={handleRefreshOne}
          onSelectUpgrade={setUpgradeTarget}
        />
      )}

      {upgradeTarget && (
        <UpgradeModal
          target={upgradeTarget}
          onClose={() => setUpgradeTarget(null)}
          onSubmitted={() => {
            setToast?.(
              zh
                ? `已触发 ${upgradeTarget.agent} 升级任务`
                : `Upgrade triggered for ${upgradeTarget.agent}`
            )
          }}
        />
      )}
    </section>
  )
}
