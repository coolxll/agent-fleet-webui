import { useCallback, useEffect, useState } from 'react'
import { api, getErrorMessage, type UsageSummary } from '../api'
import { useI18n } from '../i18n'
import { computeSyncDays, type UsageChartMode } from './usage/helpers'
import {
  UsageFilterBar,
  UsageHeaderBar,
  UsageNeverSyncedCallout,
} from './usage/UsageControls'
import { DailyChart } from './usage/UsageCharts'
import { UsageKpiCards } from './usage/UsageKpiCards'
import { UsageBreakdownGrid, UsageMachineTable } from './usage/UsageBreakdownTables'

export default function UsageView({
  refreshSignal,
  setToast,
}: {
  refreshSignal?: number
  setToast?: (msg: string | null) => void
}) {
  const { language } = useI18n()
  const zh = language === 'zh'

  const [days, setDays] = useState<number>(7)
  const [runtimeFilter, setRuntimeFilter] = useState<string>('')
  const [providerFilter, setProviderFilter] = useState<string>('')
  const [agentFilter, setAgentFilter] = useState<string>('')
  const [chartMode, setChartMode] = useState<UsageChartMode>('tokens')
  const [data, setData] = useState<UsageSummary | null>(null)
  const [loading, setLoading] = useState<boolean>(true)
  const [syncing, setSyncing] = useState<boolean>(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.usage({
        days,
        runtime_id: runtimeFilter || undefined,
        provider: providerFilter || undefined,
        agent: agentFilter || undefined,
      })
      setData(res)
      setError(null)
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [days, runtimeFilter, providerFilter, agentFilter])

  useEffect(() => {
    load()
  }, [load, refreshSignal])

  const handleSync = async () => {
    setSyncing(true)
    setError(null)
    try {
      const res = await api.syncUsage({ days: computeSyncDays(days) })
      await load()
      if (setToast) {
        setToast(
          zh
            ? `用量同步完成：${res.synced} 台有数据，${res.missing} 台未安装 Magpie，${res.errors} 台失败`
            : `Usage synced: ${res.synced} ok, ${res.missing} missing Magpie, ${res.errors} errors`
        )
      }
    } catch (e: unknown) {
      setError(getErrorMessage(e))
    } finally {
      setSyncing(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <UsageHeaderBar
        data={data}
        days={days}
        syncing={syncing}
        zh={zh}
        onSelectDays={setDays}
        onSync={handleSync}
      />

      {data && (
        <UsageFilterBar
          filters={data.filters}
          runtimeFilter={runtimeFilter}
          providerFilter={providerFilter}
          agentFilter={agentFilter}
          zh={zh}
          onRuntimeChange={setRuntimeFilter}
          onProviderChange={setProviderFilter}
          onAgentChange={setAgentFilter}
          onClearAll={() => {
            setRuntimeFilter('')
            setProviderFilter('')
            setAgentFilter('')
          }}
        />
      )}

      {error && (
        <div className="err" style={{ margin: 0 }}>
          {error}
        </div>
      )}

      {data && !data.last_sync_at && (
        <UsageNeverSyncedCallout syncing={syncing} zh={zh} onSync={handleSync} />
      )}

      {data?.totals && <UsageKpiCards totals={data.totals} zh={zh} />}

      {data && (
        <div className="card" style={{ padding: '14px 18px' }}>
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: 10,
              flexWrap: 'wrap',
              gap: 8,
            }}
          >
            <h3 style={{ margin: 0, fontSize: 14 }}>📈 {zh ? '每日趋势' : 'Daily Trend'}</h3>
            <div
              style={{
                display: 'inline-flex',
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 6,
                padding: 2,
                gap: 2,
              }}
            >
              <button
                onClick={() => setChartMode('tokens')}
                style={{
                  background: chartMode === 'tokens' ? 'var(--panel-2)' : 'transparent',
                  color: chartMode === 'tokens' ? 'var(--text)' : 'var(--muted)',
                  border: 'none',
                  borderRadius: 4,
                  padding: '3px 10px',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                Tokens
              </button>
              <button
                onClick={() => setChartMode('requests')}
                style={{
                  background: chartMode === 'requests' ? 'var(--panel-2)' : 'transparent',
                  color: chartMode === 'requests' ? 'var(--text)' : 'var(--muted)',
                  border: 'none',
                  borderRadius: 4,
                  padding: '3px 10px',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                {zh ? '请求数' : 'Requests'}
              </button>
            </div>
          </div>
          <DailyChart daily={data.daily} mode={chartMode} zh={zh} />
        </div>
      )}

      {data && (
        <UsageMachineTable
          machines={data.by_machine}
          runtimeFilter={runtimeFilter}
          onToggleRuntime={(id) => setRuntimeFilter((prev) => (prev === id ? '' : id))}
          zh={zh}
        />
      )}

      {data && (
        <UsageBreakdownGrid
          byModel={data.by_model}
          byProvider={data.by_provider}
          byAgent={data.by_agent}
          providerFilter={providerFilter}
          agentFilter={agentFilter}
          onToggleProvider={(p) => setProviderFilter((prev) => (prev === p ? '' : p))}
          onToggleAgent={(a) => setAgentFilter((prev) => (prev === a ? '' : a))}
          zh={zh}
        />
      )}

      {loading && !data && (
        <div style={{ padding: 28, textAlign: 'center', color: 'var(--muted)' }}>
          {zh ? '加载中...' : 'Loading...'}
        </div>
      )}
    </div>
  )
}
