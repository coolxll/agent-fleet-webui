import type { UsageSummary } from '../../api'
import { fmtRelTime, WINDOW_OPTIONS } from './helpers'

export function UsageHeaderBar({
  data,
  days,
  syncing,
  zh,
  onSelectDays,
  onSync,
}: {
  data: UsageSummary | null
  days: number
  syncing: boolean
  zh: boolean
  onSelectDays: (days: number) => void
  onSync: () => void
}) {
  return (
    <div
      className="card"
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'space-between',
        alignItems: 'center',
        gap: 12,
        padding: '14px 18px',
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <h2 style={{ margin: 0, fontSize: 17 }}>
            📊 {zh ? '集群用量统计' : 'Fleet Usage Analytics'}
          </h2>
          {data?.window.start_day && data?.window.end_day && (
            <span
              className="mono"
              style={{
                fontSize: 12,
                color: 'var(--muted)',
                background: 'var(--panel-2)',
                padding: '2px 8px',
                borderRadius: 5,
                border: '1px solid var(--border)',
              }}
            >
              {data.window.start_day} ~ {data.window.end_day}
            </span>
          )}
        </div>
        <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>
          {zh
            ? `汇总所有机器的 Magpie 网关与原生 Agent 会话日志（AGY / Codex / Claude / Pi / OpenCode，自动去重） · 最近同步：${fmtRelTime(data?.last_sync_at, true)}`
            : `Aggregated Magpie gateway + native agent session logs (AGY / Codex / Claude / Pi / OpenCode, deduplicated) · Last synced: ${fmtRelTime(data?.last_sync_at, false)}`}
        </div>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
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
          {WINDOW_OPTIONS.map((opt) => (
            <button
              key={opt.days}
              onClick={() => onSelectDays(opt.days)}
              style={{
                background: days === opt.days ? 'var(--panel-2)' : 'transparent',
                color: days === opt.days ? 'var(--text)' : 'var(--muted)',
                border: days === opt.days ? '1px solid var(--border)' : '1px solid transparent',
                borderRadius: 5,
                padding: '4px 10px',
                fontSize: 12,
                cursor: 'pointer',
                fontWeight: days === opt.days ? 600 : 400,
              }}
            >
              {zh ? opt.labelZh : opt.labelEn}
            </button>
          ))}
        </div>

        <button
          className="btn primary"
          onClick={onSync}
          disabled={syncing}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
        >
          {syncing ? (
            <>
              <span className="spinner small" />
              <span>{zh ? '同步中...' : 'Syncing...'}</span>
            </>
          ) : (
            <>
              <span>🔄</span>
              <span>{zh ? '同步全部机器用量' : 'Sync Fleet Usage'}</span>
            </>
          )}
        </button>
      </div>
    </div>
  )
}

export function UsageFilterBar({
  filters,
  runtimeFilter,
  providerFilter,
  agentFilter,
  zh,
  onRuntimeChange,
  onProviderChange,
  onAgentChange,
  onClearAll,
}: {
  filters: UsageSummary['filters']
  runtimeFilter: string
  providerFilter: string
  agentFilter: string
  zh: boolean
  onRuntimeChange: (val: string) => void
  onProviderChange: (val: string) => void
  onAgentChange: (val: string) => void
  onClearAll: () => void
}) {
  const hasFilters = Boolean(runtimeFilter || providerFilter || agentFilter)

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
      <select
        className="btn"
        value={runtimeFilter}
        onChange={(e) => onRuntimeChange(e.target.value)}
        style={{ minWidth: 160 }}
      >
        <option value="">{zh ? '全部机器' : 'All Machines'}</option>
        {filters.machines.map((m) => (
          <option key={m.runtime_id} value={m.runtime_id}>
            {m.host}
            {m.runtime_key && m.runtime_key !== 'native' ? `/${m.runtime_key}` : ''} ({m.kind})
          </option>
        ))}
      </select>

      <select
        className="btn"
        value={providerFilter}
        onChange={(e) => onProviderChange(e.target.value)}
        style={{ minWidth: 150 }}
      >
        <option value="">{zh ? '全部 Provider' : 'All Providers'}</option>
        {filters.providers.map((p) => (
          <option key={p} value={p}>
            {p}
          </option>
        ))}
      </select>

      <select
        className="btn"
        value={agentFilter}
        onChange={(e) => onAgentChange(e.target.value)}
        style={{ minWidth: 140 }}
      >
        <option value="">{zh ? '全部 Agent' : 'All Agents'}</option>
        {filters.agents.map((a) => (
          <option key={a} value={a}>
            {a}
          </option>
        ))}
      </select>

      {hasFilters && (
        <button
          className="btn"
          onClick={onClearAll}
          style={{ fontSize: 12, color: 'var(--accent)' }}
        >
          ✕ {zh ? '重置筛选' : 'Clear filters'}
        </button>
      )}
    </div>
  )
}

export function UsageNeverSyncedCallout({
  syncing,
  zh,
  onSync,
}: {
  syncing: boolean
  zh: boolean
  onSync: () => void
}) {
  return (
    <div
      className="card"
      style={{
        padding: '28px 20px',
        textAlign: 'center',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 10,
      }}
    >
      <div style={{ fontSize: 28 }}>📡</div>
      <div style={{ fontSize: 15, fontWeight: 600 }}>
        {zh ? '尚未同步集群 Magpie 用量数据' : 'No fleet usage data synced yet'}
      </div>
      <div style={{ fontSize: 13, color: 'var(--muted)', maxWidth: 520 }}>
        {zh
          ? '点击下方按钮从本机及所有已纳管的远端机器只读汇总 Magpie usage.jsonl，之后即可随时离线查看 7 天 / 30 天跨机器总用量。'
          : 'Click below to read-only aggregate Magpie usage.jsonl across local and remote fleet machines into SQLite.'}
      </div>
      <button
        className="btn primary"
        onClick={onSync}
        disabled={syncing}
        style={{ marginTop: 4 }}
      >
        {syncing
          ? zh
            ? '正在同步...'
            : 'Syncing...'
          : zh
            ? '🔄 立即同步所有机器用量'
            : '🔄 Sync Fleet Usage Now'}
      </button>
    </div>
  )
}
