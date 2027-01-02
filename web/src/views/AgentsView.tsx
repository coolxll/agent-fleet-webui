import { useEffect, useState } from 'react'
import {
  api,
  getErrorMessage,
  type AgentViewResponse,
  type InstallationDiff,
} from '../api'
import InstallationDrawer from '../components/InstallationDrawer'
import UpgradeModal, { type UpgradeTarget } from '../components/UpgradeModal'
import { useI18n } from '../i18n'
import { useUpgrades } from '../context/UpgradesContext'
import {
  buildInitialAgentSummaries,
  findBaselineComparisonIds,
  mergeAgentViewSummaries,
  toggleInstallationSelection,
  type AgentSummary,
} from './agents/helpers'
import { AgentsSidebar } from './agents/AgentsSidebar'
import { AgentSummaryCards } from './agents/AgentSummaryCards'
import { ConfigVariantsPanel } from './agents/ConfigVariantsPanel'
import { InstallationsTablePanel } from './agents/InstallationsTablePanel'
import { InlineDiffPanel } from './agents/InlineDiffPanel'

export default function AgentsView({
  selectedAgentId,
  refreshSignal,
  onSelectAgent,
}: {
  selectedAgentId?: string
  refreshSignal?: number
  onSelectAgent?: (id: string | null) => void
} = {}) {
  const { t } = useI18n()
  const {
    isUpgrading,
    triggerUpgrade,
    triggerBatchUpgrade,
    triggerAgentUpgradeAll,
    openTasksDrawer,
  } = useUpgrades()

  const [activeAgent, setActiveAgent] = useState<string>(() => {
    return selectedAgentId || localStorage.getItem('agent_fleet_active_agent') || 'claude'
  })
  const [agentSummaries, setAgentSummaries] = useState<Record<string, AgentSummary>>({})
  const [data, setData] = useState<AgentViewResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [upgradeTarget, setUpgradeTarget] = useState<UpgradeTarget | null>(null)
  const [drawerInstId, setDrawerInstId] = useState<string | null>(null)
  const [customBaselineIdx, setCustomBaselineIdx] = useState<number>(0)
  const [refreshCount, setRefreshCount] = useState(0)

  // Compare state: selected installation IDs (up to 2)
  const [selectedInsts, setSelectedInsts] = useState<string[]>([])
  const [diffResult, setDiffResult] = useState<InstallationDiff | null>(null)
  const [diffLoading, setDiffLoading] = useState(false)

  useEffect(() => {
    if (refreshSignal === undefined || refreshSignal === 0) return
    setRefreshCount((c) => c + 1)
  }, [refreshSignal])

  // Load summary counts and upgrade status across all agents immediately
  useEffect(() => {
    let alive = true
    api
      .runtimes()
      .then(async (rtsRes) => {
        if (!alive) return
        const map = buildInitialAgentSummaries(rtsRes.runtimes)
        setAgentSummaries(map)

        const detectedAids = Object.keys(map).filter((aid) => map[aid].count > 0)
        if (detectedAids.length > 0) {
          try {
            const views = await Promise.all(
              detectedAids.map((aid) => api.agentView(aid).catch(() => null))
            )
            if (!alive) return
            setAgentSummaries((prev) => mergeAgentViewSummaries(prev, views))
          } catch {
            // Keep initial counts from runtimes
          }
        }
      })
      .catch(() => undefined)

    return () => {
      alive = false
    }
  }, [refreshCount])

  // Clear comparison when activeAgent changes
  useEffect(() => {
    setSelectedInsts([])
    setDiffResult(null)
  }, [activeAgent])

  // When active agent changes or refresh occurs, load its agent-view data
  useEffect(() => {
    if (!activeAgent) return
    let alive = true
    setLoading(true)
    setError(null)

    api
      .agentView(activeAgent)
      .then((d) => {
        if (!alive) return
        setData(d)
        setLoading(false)
        setAgentSummaries((prev) => ({
          ...prev,
          [activeAgent]: {
            count: d.detected_count,
            behind: d.version?.behind || 0,
            variants: d.config_groups?.length || 1,
          },
        }))
      })
      .catch((e: unknown) => {
        if (!alive) return
        setError(getErrorMessage(e))
        setLoading(false)
      })

    return () => {
      alive = false
    }
  }, [activeAgent, refreshCount])

  const handleSelectAgent = (aid: string) => {
    setActiveAgent(aid)
    localStorage.setItem('agent_fleet_active_agent', aid)
    onSelectAgent?.(aid)
  }

  const triggerDiff = async (idA: string, idB: string) => {
    setDiffLoading(true)
    try {
      const res = await api.diffInstallations(idA, idB)
      setDiffResult(res)
    } catch {
      setDiffResult(null)
    } finally {
      setDiffLoading(false)
    }
  }

  const handleToggleSelectInst = async (instId: string) => {
    const next = toggleInstallationSelection(selectedInsts, instId)
    setSelectedInsts(next)

    if (next.length === 2) {
      triggerDiff(next[0], next[1])
    } else {
      setDiffResult(null)
    }
  }

  const handleCompareGroupToBaseline = (
    groupMachines: string[],
    targetBaselineIdx = customBaselineIdx
  ) => {
    const pair = findBaselineComparisonIds(data, groupMachines, targetBaselineIdx)
    if (pair) {
      setSelectedInsts(pair)
      triggerDiff(pair[0], pair[1])
    }
  }

  return (
    <div className="workbench-layout">
      <AgentsSidebar
        activeAgent={activeAgent}
        agentSummaries={agentSummaries}
        onSelectAgent={handleSelectAgent}
      />

      <div className="workbench-content">
        {loading && (
          <div className="muted" style={{ padding: 24 }}>
            {t('common.loading')}
          </div>
        )}
        {error && (
          <div className="err" style={{ margin: 16 }}>
            {error}
          </div>
        )}

        {data && !loading && (
          <div>
            <AgentSummaryCards
              data={data}
              onTriggerAgentUpgradeAll={triggerAgentUpgradeAll}
            />

            <ConfigVariantsPanel
              data={data}
              customBaselineIdx={customBaselineIdx}
              onSetBaselineIdx={setCustomBaselineIdx}
              onCompareGroupToBaseline={handleCompareGroupToBaseline}
            />

            <InstallationsTablePanel
              data={data}
              selectedInsts={selectedInsts}
              isUpgrading={isUpgrading}
              onToggleSelectInst={handleToggleSelectInst}
              onTriggerUpgrade={triggerUpgrade}
              onTriggerBatchUpgrade={triggerBatchUpgrade}
              onOpenTasksDrawer={openTasksDrawer}
              onOpenUpgradeModal={setUpgradeTarget}
              onOpenDetailDrawer={setDrawerInstId}
            />

            {selectedInsts.length > 0 && (
              <InlineDiffPanel
                selectedCount={selectedInsts.length}
                diffLoading={diffLoading}
                diffResult={diffResult}
                onClose={() => {
                  setSelectedInsts([])
                  setDiffResult(null)
                }}
              />
            )}
          </div>
        )}
      </div>

      <InstallationDrawer
        installationId={drawerInstId}
        onClose={() => setDrawerInstId(null)}
      />

      {upgradeTarget && (
        <UpgradeModal
          target={upgradeTarget}
          onClose={() => setUpgradeTarget(null)}
          onUpgraded={() => {
            setRefreshCount((c) => c + 1)
          }}
        />
      )}
    </div>
  )
}
