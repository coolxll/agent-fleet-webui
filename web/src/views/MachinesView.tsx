import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  api,
  getErrorMessage,
  type HostSummary,
  type InstallationDetail,
  type MachineDetail,
} from '../api'
import UpgradeModal, { type UpgradeTarget } from '../components/UpgradeModal'
import { useI18n } from '../i18n'
import { useUpgrades } from '../context/UpgradesContext'
import InventoryModal from '../components/InventoryModal'
import { usePolling } from '../hooks/usePolling'
import GettingStartedCard from './machines/GettingStartedCard'
import MachinesToolbar from './machines/MachinesToolbar'
import MachinesWorkbench from './machines/MachinesWorkbench'
import MachinesTable from './machines/MachinesTable'
import {
  chooseDefaultHostId,
  countTotalBehindAgents,
  filterAndSortHosts,
  getCurrentInstallations,
  isLocalHost,
  type MachineFilterMode,
} from './machines/helpers'

export default function MachinesView({
  initialHostId,
  focusHostId,
  refreshSignal,
}: {
  initialHostId?: string
  focusHostId?: string
  refreshSignal?: number
  onOpenMachine?: (id: string, name?: string) => void
} = {}) {
  const { t, language } = useI18n()
  const {
    isUpgrading,
    triggerUpgrade,
    triggerMachineUpgradeAll,
    triggerFleetUpgradeAll,
    openTasksDrawer,
  } = useUpgrades()

  const [hosts, setHosts] = useState<HostSummary[]>([])
  const [selectedHostId, setSelectedHostId] = useState<string | null>(() => {
    return focusHostId || initialHostId || localStorage.getItem('agent_fleet_selected_host') || null
  })
  const lastAppliedFocusHostRef = useRef<string | null>(null)
  const [hostDetail, setHostDetail] = useState<MachineDetail | null>(null)
  const [activeRuntimeKey, setActiveRuntimeKey] = useState<string>('all')
  const [activeInstId, setActiveInstId] = useState<string | null>(null)
  const [instDetail, setInstDetail] = useState<InstallationDetail | null>(null)
  const [instLoading, setInstLoading] = useState(false)
  const [search, setSearch] = useState('')
  const [filterMode, setFilterMode] = useState<MachineFilterMode>('all')
  const [viewMode, setViewMode] = useState<'workbench' | 'table'>(() => {
    return (localStorage.getItem('agent_fleet_machines_layout') as 'workbench' | 'table') || 'workbench'
  })

  const [upgradeTarget, setUpgradeTarget] = useState<UpgradeTarget | null>(null)
  const [inventoryModalOpen, setInventoryModalOpen] = useState(false)
  const [rescanningHost, setRescanningHost] = useState<string | null>(null)
  const [copiedHost, setCopiedHost] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [onboardingDismissed, setOnboardingDismissed] = useState(() => {
    try {
      return localStorage.getItem('agent_fleet_onboarding_dismissed') === 'true'
    } catch {
      return false
    }
  })
  const [scanningFleet, setScanningFleet] = useState(false)

  const selectHost = useCallback((id: string | null) => {
    setSelectedHostId(id)
    if (id) {
      localStorage.setItem('agent_fleet_selected_host', id)
    }
  }, [])

  // Load hosts list while strictly preserving currently selected host
  const loadHosts = useCallback(
    () =>
      api
        .hosts()
        .then((r) => {
          setError(null)
          setHosts(r.hosts)
          setSelectedHostId((prev) => {
            const saved = localStorage.getItem('agent_fleet_selected_host')
            const chosen = chooseDefaultHostId(r.hosts, prev, saved)
            if (chosen && chosen !== prev) {
              localStorage.setItem('agent_fleet_selected_host', chosen)
            }
            return chosen
          })
        })
        .catch((e: unknown) => setError(getErrorMessage(e))),
    []
  )

  useEffect(() => {
    void loadHosts()
  }, [loadHosts])

  // Apply deep-linked focusHostId once when hosts are available, without overriding later manual picks
  useEffect(() => {
    if (!focusHostId) {
      lastAppliedFocusHostRef.current = null
      return
    }
    if (lastAppliedFocusHostRef.current === focusHostId) return
    if (hosts.length === 0) return

    const matched = hosts.find((h) => h.id === focusHostId || h.name === focusHostId)
    if (matched) {
      lastAppliedFocusHostRef.current = focusHostId
      setSelectedHostId(matched.id)
      localStorage.setItem('agent_fleet_selected_host', matched.id)
      setViewMode('workbench')
      setSearch('')
      setFilterMode('all')
    }
  }, [focusHostId, hosts])

  usePolling(loadHosts, 15000, { refreshOnVisible: true })

  // Load machine details preserving active runtime & active installation if still valid
  const loadHostDetail = useCallback((hostId: string) => {
    return api
      .machine(hostId)
      .then((d) => {
        setError(null)
        setHostDetail(d)
        setActiveRuntimeKey((prev) => {
          if (prev === 'all') return 'all'
          const exists = d.runtimes?.some((r) => r.key === prev)
          return exists ? prev : 'all'
        })
        const allInsts = (d.runtimes || []).flatMap((r) => r.installations || [])
        const firstDetected = allInsts.find((i) => i.detected) || allInsts[0]
        setActiveInstId((prev) => {
          if (prev && allInsts.some((i) => i.id === prev)) {
            return prev
          }
          return firstDetected ? firstDetected.id : null
        })
      })
      .catch((e: unknown) => setError(getErrorMessage(e)))
  }, [])

  useEffect(() => {
    if (!selectedHostId) {
      setHostDetail(null)
      return
    }
    void loadHostDetail(selectedHostId)
  }, [selectedHostId, loadHostDetail])

  // Load single installation detail when active installation or refresh signal changes
  useEffect(() => {
    if (!activeInstId) {
      setInstDetail(null)
      return
    }
    let alive = true
    setInstLoading(true)
    api
      .installation(activeInstId)
      .then((d) => {
        if (!alive) return
        setInstDetail(d)
        setInstLoading(false)
      })
      .catch(() => {
        if (!alive) return
        setInstDetail(null)
        setInstLoading(false)
      })
    return () => {
      alive = false
    }
  }, [activeInstId, refreshSignal])

  // Trigger in-place non-destructive reload when refreshSignal fires
  useEffect(() => {
    if (refreshSignal === undefined || refreshSignal === 0) return
    void loadHosts()
    if (selectedHostId) {
      void loadHostDetail(selectedHostId)
    }
  }, [refreshSignal, selectedHostId, loadHosts, loadHostDetail])

  const handleRescanHost = async (e: React.MouseEvent, h: { id: string; runtimes?: { id: string }[] }) => {
    e.stopPropagation()
    const ids = (h.runtimes || []).map((r) => r.id).filter(Boolean)
    if (!ids.length) return
    setRescanningHost(h.id)
    try {
      const res = await api.startScan(ids)
      if (res && res.run_id) {
        let attempts = 0
        while (attempts < 60) {
          await new Promise((resolve) => setTimeout(resolve, 800))
          attempts++
          try {
            const scanRun = await api.scan(res.run_id)
            if (scanRun && scanRun.status !== 'running') {
              break
            }
          } catch {
            break
          }
        }
      }
      await loadHosts()
      if (selectedHostId === h.id) {
        await loadHostDetail(h.id)
      }
    } catch {
      // ignore
    } finally {
      setRescanningHost(null)
    }
  }

  const handleCopySsh = (e: React.MouseEvent, h: { id: string; name: string; hostname?: string | null }) => {
    e.stopPropagation()
    const sshTarget = h.hostname || h.name
    navigator.clipboard.writeText(`ssh ${sshTarget}`)
    setCopiedHost(h.id)
    setTimeout(() => setCopiedHost(null), 2000)
  }

  const handleLayoutChange = (mode: 'workbench' | 'table') => {
    setViewMode(mode)
    localStorage.setItem('agent_fleet_machines_layout', mode)
  }

  const handleDismissOnboarding = () => {
    setOnboardingDismissed(true)
    try {
      localStorage.setItem('agent_fleet_onboarding_dismissed', 'true')
    } catch {
      // ignore
    }
  }

  const handleScanFleet = useCallback(async () => {
    if (scanningFleet) return
    setScanningFleet(true)
    try {
      await api.startScan(null)
      setTimeout(() => {
        void loadHosts()
        setScanningFleet(false)
      }, 3000)
    } catch (err: unknown) {
      setError(getErrorMessage(err))
      setScanningFleet(false)
    }
  }, [scanningFleet, loadHosts])

  const hasNoRemoteHosts = useMemo(
    () => hosts.every((h) => isLocalHost(h)),
    [hosts]
  )

  const filteredHosts = useMemo(
    () => filterAndSortHosts(hosts, search, filterMode),
    [hosts, search, filterMode]
  )

  const currentInstallations = useMemo(
    () => getCurrentInstallations(hostDetail, activeRuntimeKey),
    [hostDetail, activeRuntimeKey]
  )

  const installedAgents = useMemo(
    () => currentInstallations.filter((i) => i.detected),
    [currentInstallations]
  )
  const uninstalledAgents = useMemo(
    () => currentInstallations.filter((i) => !i.detected),
    [currentInstallations]
  )

  const totalBehindCount = useMemo(() => countTotalBehindAgents(hosts), [hosts])

  if (error && hosts.length === 0) return <div className="err">{error}</div>

  return (
    <div>
      {error && (
        <div
          className="err"
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            marginBottom: 12,
          }}
        >
          <span>{error}</span>
          <button
            type="button"
            className="btn small"
            onClick={() => setError(null)}
            style={{ padding: '2px 8px', flexShrink: 0 }}
            aria-label="Dismiss error"
          >
            ✕
          </button>
        </div>
      )}

      <MachinesToolbar
        language={language}
        viewMode={viewMode}
        hostsCount={hosts.length}
        totalBehindCount={totalBehindCount}
        search={search}
        filterMode={filterMode}
        onLayoutChange={handleLayoutChange}
        onUpgradeFleetAll={triggerFleetUpgradeAll}
        onSearchChange={setSearch}
        onFilterModeChange={setFilterMode}
        onOpenInventory={() => setInventoryModalOpen(true)}
      />

      {hosts.length === 0 ? (
        <div style={{ marginTop: 20 }}>
          <GettingStartedCard
            isBanner={false}
            onOpenInventory={() => setInventoryModalOpen(true)}
            onScanFleet={handleScanFleet}
            scanningFleet={scanningFleet}
            t={t}
            language={language}
          />
        </div>
      ) : viewMode === 'workbench' ? (
        <MachinesWorkbench
          filteredHosts={filteredHosts}
          selectedHostId={selectedHostId}
          hostDetail={hostDetail}
          activeRuntimeKey={activeRuntimeKey}
          activeInstId={activeInstId}
          instDetail={instDetail}
          instLoading={instLoading}
          installedAgents={installedAgents}
          uninstalledAgents={uninstalledAgents}
          hasNoRemoteHosts={hasNoRemoteHosts}
          onboardingDismissed={onboardingDismissed}
          scanningFleet={scanningFleet}
          rescanningHost={rescanningHost}
          copiedHost={copiedHost}
          refreshSignal={refreshSignal}
          language={language}
          t={t}
          isUpgrading={isUpgrading}
          onSelectHost={selectHost}
          onSelectRuntimeKey={setActiveRuntimeKey}
          onSelectInstId={setActiveInstId}
          onDismissOnboarding={handleDismissOnboarding}
          onOpenInventory={() => setInventoryModalOpen(true)}
          onScanFleet={handleScanFleet}
          onCopySsh={handleCopySsh}
          onRescanHost={handleRescanHost}
          onTriggerMachineUpgradeAll={triggerMachineUpgradeAll}
          onTriggerUpgrade={triggerUpgrade}
          onOpenUpgradeModal={setUpgradeTarget}
          onOpenTasksDrawer={openTasksDrawer}
        />
      ) : (
        <MachinesTable
          filteredHosts={filteredHosts}
          hasNoRemoteHosts={hasNoRemoteHosts}
          onboardingDismissed={onboardingDismissed}
          scanningFleet={scanningFleet}
          rescanningHost={rescanningHost}
          copiedHost={copiedHost}
          language={language}
          t={t}
          isUpgrading={isUpgrading}
          onDismissOnboarding={handleDismissOnboarding}
          onOpenInventory={() => setInventoryModalOpen(true)}
          onScanFleet={handleScanFleet}
          onOpenInWorkbench={(hostId) => {
            selectHost(hostId)
            setViewMode('workbench')
          }}
          onCopySsh={handleCopySsh}
          onRescanHost={handleRescanHost}
          onTriggerMachineUpgradeAll={triggerMachineUpgradeAll}
          onTriggerUpgrade={triggerUpgrade}
          onOpenUpgradeModal={setUpgradeTarget}
          onOpenTasksDrawer={openTasksDrawer}
        />
      )}

      {upgradeTarget && (
        <UpgradeModal
          target={upgradeTarget}
          onClose={() => setUpgradeTarget(null)}
          onUpgraded={() => {
            void loadHosts()
            if (selectedHostId) {
              void loadHostDetail(selectedHostId)
            }
          }}
        />
      )}

      <InventoryModal
        isOpen={inventoryModalOpen}
        onClose={() => setInventoryModalOpen(false)}
        onSaved={loadHosts}
      />
    </div>
  )
}
