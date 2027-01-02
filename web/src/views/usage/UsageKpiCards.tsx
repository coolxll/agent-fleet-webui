import type { UsageSummary } from '../../api'
import { fmtMs, fmtPct, fmtTokens } from './helpers'

export function UsageKpiCards({
  totals,
  zh,
}: {
  totals: UsageSummary['totals']
  zh: boolean
}) {
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(195px, 1fr))',
        gap: 12,
      }}
    >
      <div className="card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '总 Token 用量' : 'Total Tokens'}
        </div>
        <div className="mono" style={{ fontSize: 24, fontWeight: 700, marginTop: 4, color: '#4c9aff' }}>
          {fmtTokens(totals.total_tokens)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
          In {fmtTokens(totals.input_tokens)} · Out {fmtTokens(totals.output_tokens)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>
          Cache {fmtTokens(totals.cache_read_tokens)}
          {totals.reasoning_tokens > 0 ? ` · Think ${fmtTokens(totals.reasoning_tokens)}` : ''}
        </div>
      </div>

      <div className="card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '非缓存 Token (In+Out)' : 'Non-Cache (In + Out)'}
        </div>
        <div className="mono" style={{ fontSize: 24, fontWeight: 700, marginTop: 4, color: '#3fb950' }}>
          {fmtTokens(totals.billable_tokens)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
          {zh ? '输入' : 'Input'}: {fmtTokens(totals.input_tokens)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>
          {zh ? '输出' : 'Output'}: {fmtTokens(totals.output_tokens)}
        </div>
      </div>

      <div className="card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '总请求数' : 'Total Requests'}
        </div>
        <div className="mono" style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>
          {totals.requests.toLocaleString()}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
          OK {totals.ok_requests.toLocaleString()} · Err {totals.error_requests.toLocaleString()}
        </div>
        <div
          className="mono"
          style={{
            fontSize: 11,
            color: totals.error_rate > 0.1 ? '#f85149' : 'var(--muted)',
            marginTop: 2,
          }}
        >
          {zh ? '错误率' : 'Error rate'}: {fmtPct(totals.error_rate)}
        </div>
      </div>

      <div className="card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '缓存命中率' : 'Cache Hit Rate'}
        </div>
        <div className="mono" style={{ fontSize: 24, fontWeight: 700, marginTop: 4, color: '#a371f7' }}>
          {fmtPct(totals.cache_hit_rate)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
          {zh ? '平均耗时' : 'Avg latency'}: {fmtMs(totals.avg_ms)}
        </div>
        <div className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginTop: 2 }}>
          {zh ? '平均首字' : 'Avg TTFT'}: {fmtMs(totals.avg_ttft_ms)}
        </div>
      </div>

      <div className="card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {zh ? '活跃机器' : 'Active Machines'}
        </div>
        <div className="mono" style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>
          {totals.active_machines}
          <span style={{ fontSize: 14, color: 'var(--muted)', fontWeight: 400 }}>
            {' '}
            / {totals.total_machines}
          </span>
        </div>
        <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 6 }}>
          {zh
            ? `已同步 Magpie：${totals.synced_machines} 台`
            : `Synced with Magpie: ${totals.synced_machines}`}
        </div>
      </div>
    </div>
  )
}
