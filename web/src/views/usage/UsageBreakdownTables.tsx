import type {
  UsageAgentRow,
  UsageMachineRow,
  UsageModelRow,
  UsageProviderRow,
} from '../../api'
import { fmtPct, fmtTokens, syncBadgeStyle } from './helpers'
import { ShareBar } from './UsageCharts'

export function UsageMachineTable({
  machines,
  runtimeFilter,
  onToggleRuntime,
  zh,
}: {
  machines: UsageMachineRow[]
  runtimeFilter: string
  onToggleRuntime: (runtimeId: string) => void
  zh: boolean
}) {
  return (
    <div className="card" style={{ padding: '14px 18px' }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: 10,
        }}
      >
        <h3 style={{ margin: 0, fontSize: 14 }}>
          🖥️ {zh ? '按机器统计' : 'Usage by Machine'}
        </h3>
        <span style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '点击机器行可下钻筛选' : 'Click a machine row to filter'}
        </span>
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
          <thead>
            <tr
              style={{
                borderBottom: '1px solid var(--border)',
                color: 'var(--muted)',
                textAlign: 'left',
              }}
            >
              <th style={{ padding: '8px 10px' }}>{zh ? '机器' : 'Machine'}</th>
              <th style={{ padding: '8px 10px' }}>{zh ? '同步状态' : 'Sync'}</th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>
                {zh ? '请求数' : 'Reqs'}
              </th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>Input</th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>Output</th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>Cache Read</th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>
                {zh ? '总 Token' : 'Total Tokens'}
              </th>
              <th style={{ padding: '8px 10px', textAlign: 'right' }}>
                {zh ? '命中率' : 'Cache %'}
              </th>
              <th style={{ padding: '8px 10px', width: 140 }}>{zh ? '占比' : 'Share'}</th>
            </tr>
          </thead>
          <tbody>
            {machines.map((m) => {
              const badge = syncBadgeStyle(m.sync_status)
              const selected = runtimeFilter === m.runtime_id
              return (
                <tr
                  key={m.runtime_id}
                  onClick={() => onToggleRuntime(m.runtime_id)}
                  style={{
                    borderBottom: '1px solid rgba(42, 49, 64, 0.5)',
                    cursor: 'pointer',
                    background: selected ? 'rgba(76, 154, 255, 0.12)' : undefined,
                  }}
                >
                  <td style={{ padding: '9px 10px' }}>
                    <div style={{ fontWeight: 600 }}>{m.host}</div>
                    <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                      {m.kind}
                      {m.runtime_key && m.runtime_key !== 'native' ? ` · ${m.runtime_key}` : ''}
                      {m.source_path ? ` · ${m.source_path}` : ''}
                    </div>
                  </td>
                  <td style={{ padding: '9px 10px' }} title={m.last_error || m.source_path || ''}>
                    <span
                      style={{
                        display: 'inline-block',
                        padding: '2px 7px',
                        borderRadius: 4,
                        fontSize: 11,
                        background: badge.bg,
                        color: badge.color,
                        border: `1px solid ${badge.border}`,
                      }}
                    >
                      {m.sync_status}
                    </span>
                  </td>
                  <td className="mono" style={{ padding: '9px 10px', textAlign: 'right' }}>
                    {m.requests.toLocaleString()}
                  </td>
                  <td
                    className="mono"
                    style={{ padding: '9px 10px', textAlign: 'right', color: '#4c9aff' }}
                  >
                    {fmtTokens(m.input_tokens)}
                  </td>
                  <td
                    className="mono"
                    style={{ padding: '9px 10px', textAlign: 'right', color: '#3fb950' }}
                  >
                    {fmtTokens(m.output_tokens)}
                  </td>
                  <td
                    className="mono"
                    style={{ padding: '9px 10px', textAlign: 'right', color: '#a371f7' }}
                  >
                    {fmtTokens(m.cache_read_tokens)}
                  </td>
                  <td
                    className="mono"
                    style={{ padding: '9px 10px', textAlign: 'right', fontWeight: 600 }}
                  >
                    {fmtTokens(m.total_tokens)}
                  </td>
                  <td
                    className="mono"
                    style={{ padding: '9px 10px', textAlign: 'right', color: 'var(--muted)' }}
                  >
                    {fmtPct(m.cache_hit_rate)}
                  </td>
                  <td style={{ padding: '9px 10px' }}>
                    <ShareBar ratio={m.share} color="#4c9aff" />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function UsageBreakdownGrid({
  byModel,
  byProvider,
  byAgent,
  providerFilter,
  agentFilter,
  onToggleProvider,
  onToggleAgent,
  zh,
}: {
  byModel: UsageModelRow[]
  byProvider: UsageProviderRow[]
  byAgent: UsageAgentRow[]
  providerFilter: string
  agentFilter: string
  onToggleProvider: (provider: string) => void
  onToggleAgent: (agent: string) => void
  zh: boolean
}) {
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))',
        gap: 14,
      }}
    >
      {/* By Model */}
      <div className="card" style={{ padding: '14px 18px' }}>
        <h3 style={{ margin: '0 0 10px 0', fontSize: 14 }}>
          🧠 {zh ? '按模型统计' : 'By Model'}
        </h3>
        {byModel.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
            {zh ? '暂无数据' : 'No data'}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {byModel.slice(0, 15).map((row) => (
              <div key={`${row.provider}:${row.model}`}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    gap: 8,
                    marginBottom: 4,
                  }}
                >
                  <div
                    style={{
                      minWidth: 0,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    <span style={{ fontWeight: 600, fontSize: 13 }}>{row.model}</span>{' '}
                    <span
                      style={{
                        fontSize: 11,
                        color: 'var(--muted)',
                        background: 'var(--panel-2)',
                        padding: '1px 6px',
                        borderRadius: 4,
                      }}
                    >
                      {row.provider}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 12, flexShrink: 0 }}>
                    <strong>{fmtTokens(row.total_tokens)}</strong>{' '}
                    <span style={{ color: 'var(--muted)' }}>
                      ({row.requests.toLocaleString()})
                    </span>
                  </div>
                </div>
                <ShareBar ratio={row.share} color="#a371f7" />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* By Provider */}
      <div className="card" style={{ padding: '14px 18px' }}>
        <h3 style={{ margin: '0 0 10px 0', fontSize: 14 }}>
          🔌 {zh ? '按 Provider 统计' : 'By Provider'}
        </h3>
        {byProvider.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
            {zh ? '暂无数据' : 'No data'}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {byProvider.map((row) => (
              <div
                key={row.provider}
                onClick={() => onToggleProvider(row.provider)}
                style={{
                  cursor: 'pointer',
                  padding: '4px 6px',
                  borderRadius: 6,
                  background:
                    providerFilter === row.provider ? 'rgba(76, 154, 255, 0.12)' : undefined,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    gap: 8,
                    marginBottom: 4,
                  }}
                >
                  <span style={{ fontWeight: 600, fontSize: 13 }}>{row.provider}</span>
                  <div className="mono" style={{ fontSize: 12 }}>
                    <strong>{fmtTokens(row.total_tokens)}</strong>{' '}
                    <span style={{ color: 'var(--muted)' }}>
                      ({row.requests.toLocaleString()} · {fmtPct(row.cache_hit_rate)} cache)
                    </span>
                  </div>
                </div>
                <ShareBar ratio={row.share} color="#3fb950" />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* By Agent */}
      <div className="card" style={{ padding: '14px 18px' }}>
        <h3 style={{ margin: '0 0 10px 0', fontSize: 14 }}>
          🤖 {zh ? '按 Agent / 客户端统计' : 'By Agent / Client'}
        </h3>
        {byAgent.length === 0 ? (
          <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
            {zh ? '暂无数据' : 'No data'}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {byAgent.map((row) => (
              <div
                key={row.agent}
                onClick={() => onToggleAgent(row.agent)}
                style={{
                  cursor: 'pointer',
                  padding: '4px 6px',
                  borderRadius: 6,
                  background: agentFilter === row.agent ? 'rgba(76, 154, 255, 0.12)' : undefined,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    gap: 8,
                    marginBottom: 4,
                  }}
                >
                  <span style={{ fontWeight: 600, fontSize: 13 }}>{row.agent}</span>
                  <div className="mono" style={{ fontSize: 12 }}>
                    <strong>{fmtTokens(row.total_tokens)}</strong>{' '}
                    <span style={{ color: 'var(--muted)' }}>
                      ({row.requests.toLocaleString()})
                    </span>
                  </div>
                </div>
                <ShareBar ratio={row.share} color="#d29922" />
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
