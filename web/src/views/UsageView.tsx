import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, getErrorMessage, type UsageDailyPoint, type UsageSummary } from '../api'
import { useI18n } from '../i18n'

type WindowOption = { days: number; labelZh: string; labelEn: string }

const WINDOW_OPTIONS: WindowOption[] = [
  { days: 1, labelZh: '今日', labelEn: 'Today' },
  { days: 7, labelZh: '近 7 天', labelEn: '7 Days' },
  { days: 14, labelZh: '近 14 天', labelEn: '14 Days' },
  { days: 30, labelZh: '近 30 天', labelEn: '30 Days' },
  { days: 0, labelZh: '全部', labelEn: 'All' },
]

function fmtTokens(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0'
  if (n >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return String(Math.round(n))
}

function fmtPct(ratio: number | undefined): string {
  if (ratio === undefined || !Number.isFinite(ratio)) return '0.0%'
  return `${(ratio * 100).toFixed(1)}%`
}

function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)}s`
  return `${Math.round(ms)}ms`
}

function fmtRelTime(iso: string | null | undefined, zh: boolean): string {
  if (!iso) return zh ? '从未同步' : 'Never'
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return iso
  const diffSec = Math.max(0, Math.floor((Date.now() - t) / 1000))
  if (diffSec < 60) return zh ? `${diffSec} 秒前` : `${diffSec}s ago`
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return zh ? `${diffMin} 分钟前` : `${diffMin}m ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return zh ? `${diffHr} 小时前` : `${diffHr}h ago`
  const diffDay = Math.floor(diffHr / 24)
  return zh ? `${diffDay} 天前` : `${diffDay}d ago`
}

function shortDay(day: string): string {
  return day.length >= 10 ? day.slice(5) : day
}

function syncBadgeStyle(status: string): { bg: string; color: string; border: string } {
  switch (status) {
    case 'ok':
      return { bg: 'rgba(63, 185, 80, 0.14)', color: '#3fb950', border: 'rgba(63, 185, 80, 0.35)' }
    case 'missing':
      return { bg: 'rgba(139, 149, 166, 0.14)', color: '#8b95a6', border: 'rgba(139, 149, 166, 0.3)' }
    case 'error':
      return { bg: 'rgba(248, 81, 73, 0.14)', color: '#f85149', border: 'rgba(248, 81, 73, 0.35)' }
    default:
      return { bg: 'rgba(210, 153, 34, 0.14)', color: '#d29922', border: 'rgba(210, 153, 34, 0.35)' }
  }
}

function DailyChart({
  daily,
  mode,
  zh,
}: {
  daily: UsageDailyPoint[]
  mode: 'tokens' | 'requests'
  zh: boolean
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const maxVal = useMemo(() => {
    let m = 0
    for (const d of daily) {
      const v = mode === 'tokens' ? d.total_tokens : d.requests
      if (v > m) m = v
    }
    return m || 1
  }, [daily, mode])

  if (!daily.length) {
    return (
      <div style={{ padding: '28px 0', textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
        {zh ? '当前时间窗口暂无每日趋势数据' : 'No daily data in this window'}
      </div>
    )
  }

  const chartH = 180
  const padTop = 14
  const padBottom = 26
  const plotH = chartH - padTop - padBottom
  const count = daily.length
  const slotW = Math.max(24, Math.min(68, Math.floor(880 / Math.max(count, 1))))
  const svgW = Math.max(420, count * slotW + 24)
  const barW = Math.max(10, Math.min(38, slotW - 12))
  const hovered = hoverIdx !== null ? daily[hoverIdx] : null

  return (
    <div style={{ position: 'relative' }}>
      <div style={{ overflowX: 'auto', paddingBottom: 4 }}>
        <svg
          width="100%"
          viewBox={`0 0 ${svgW} ${chartH}`}
          style={{ display: 'block', minWidth: Math.min(svgW, 560), height: chartH }}
        >
          {/* Horizontal guide lines */}
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const y = padTop + plotH * (1 - f)
            return (
              <line
                key={f}
                x1={8}
                x2={svgW - 8}
                y1={y}
                y2={y}
                stroke="var(--border)"
                strokeDasharray={f === 0 ? undefined : '3 3'}
                strokeOpacity={f === 0 ? 0.9 : 0.5}
              />
            )
          })}

          {daily.map((d, i) => {
            const cx = 12 + i * slotW + slotW / 2
            const x = cx - barW / 2
            const isHover = hoverIdx === i

            let segments: { value: number; color: string }[]
            if (mode === 'tokens') {
              segments = [
                { value: d.input_tokens, color: '#4c9aff' },
                { value: d.output_tokens, color: '#3fb950' },
                { value: d.cache_read_tokens, color: '#a371f7' },
                { value: d.cache_write_tokens, color: '#d29922' },
              ]
            } else {
              segments = [
                { value: d.ok_requests, color: '#3fb950' },
                { value: d.error_requests, color: '#f85149' },
              ]
            }

            let curY = padTop + plotH
            const rects = segments
              .filter((s) => s.value > 0)
              .map((s, idx) => {
                const h = Math.max(1.5, (s.value / maxVal) * plotH)
                curY -= h
                return (
                  <rect
                    key={idx}
                    x={x}
                    y={curY}
                    width={barW}
                    height={h}
                    rx={idx === segments.length - 1 ? 3 : 0}
                    fill={s.color}
                    fillOpacity={isHover ? 1 : 0.85}
                  />
                )
              })

            const showLabel = count <= 14 || i % Math.ceil(count / 12) === 0 || i === count - 1
            return (
              <g
                key={d.day}
                onMouseEnter={() => setHoverIdx(i)}
                onMouseLeave={() => setHoverIdx(null)}
                style={{ cursor: 'pointer' }}
              >
                <rect
                  x={12 + i * slotW}
                  y={padTop}
                  width={slotW}
                  height={plotH}
                  fill={isHover ? 'rgba(76, 154, 255, 0.08)' : 'transparent'}
                />
                {rects}
                {showLabel && (
                  <text
                    x={cx}
                    y={chartH - 7}
                    textAnchor="middle"
                    fill={isHover ? 'var(--text)' : 'var(--muted)'}
                    fontSize={11}
                  >
                    {shortDay(d.day)}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      </div>

      {/* Legend + hover readout */}
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 10,
          marginTop: 6,
          fontSize: 12,
          color: 'var(--muted)',
          minHeight: 22,
        }}
      >
        <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'center' }}>
          {mode === 'tokens' ? (
            <>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#4c9aff', display: 'inline-block' }} />
                {zh ? '输入' : 'Input'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#3fb950', display: 'inline-block' }} />
                {zh ? '输出' : 'Output'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#a371f7', display: 'inline-block' }} />
                {zh ? '缓存读取' : 'Cache Read'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#d29922', display: 'inline-block' }} />
                {zh ? '缓存写入' : 'Cache Write'}
              </span>
            </>
          ) : (
            <>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#3fb950', display: 'inline-block' }} />
                {zh ? '成功请求' : 'OK'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 2, background: '#f85149', display: 'inline-block' }} />
                {zh ? '失败/中断' : 'Error'}
              </span>
            </>
          )}
        </div>

        {hovered && (
          <div
            className="mono"
            style={{
              color: 'var(--text)',
              background: 'var(--panel-2)',
              border: '1px solid var(--border)',
              borderRadius: 6,
              padding: '3px 10px',
              fontSize: 12,
            }}
          >
            <strong>{hovered.day}</strong> · {zh ? '总计' : 'Total'} {fmtTokens(hovered.total_tokens)} (
            In {fmtTokens(hovered.input_tokens)} / Out {fmtTokens(hovered.output_tokens)} / Cache{' '}
            {fmtTokens(hovered.cache_read_tokens)}) · {hovered.requests.toLocaleString()}{' '}
            {zh ? '次请求' : 'reqs'}
            {hovered.error_requests > 0 ? ` (${hovered.error_requests} err)` : ''}
          </div>
        )}
      </div>
    </div>
  )
}

function ShareBar({ ratio, color = '#4c9aff' }: { ratio?: number; color?: string }) {
  const pct = Math.max(0, Math.min(100, Math.round((ratio || 0) * 1000) / 10))
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 110 }}>
      <div
        style={{
          flex: 1,
          height: 6,
          background: 'var(--panel-2)',
          borderRadius: 3,
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: `${pct}%`,
            height: '100%',
            background: color,
            borderRadius: 3,
            transition: 'width 0.25s ease',
          }}
        />
      </div>
      <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', width: 42, textAlign: 'right' }}>
        {pct.toFixed(1)}%
      </span>
    </div>
  )
}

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
  const [chartMode, setChartMode] = useState<'tokens' | 'requests'>('tokens')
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
      const syncDays = days === 0 || days > 30 ? 90 : 30
      const res = await api.syncUsage({ days: syncDays })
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

  const hasFilters = Boolean(runtimeFilter || providerFilter || agentFilter)
  const totals = data?.totals

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Header & Controls */}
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
          {/* Time window selector */}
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
                onClick={() => setDays(opt.days)}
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
            onClick={handleSync}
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

      {/* Facet filters */}
      {data && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <select
            className="btn"
            value={runtimeFilter}
            onChange={(e) => setRuntimeFilter(e.target.value)}
            style={{ minWidth: 160 }}
          >
            <option value="">{zh ? '全部机器' : 'All Machines'}</option>
            {data.filters.machines.map((m) => (
              <option key={m.runtime_id} value={m.runtime_id}>
                {m.host}
                {m.runtime_key && m.runtime_key !== 'native' ? `/${m.runtime_key}` : ''} ({m.kind})
              </option>
            ))}
          </select>

          <select
            className="btn"
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            style={{ minWidth: 150 }}
          >
            <option value="">{zh ? '全部 Provider' : 'All Providers'}</option>
            {data.filters.providers.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>

          <select
            className="btn"
            value={agentFilter}
            onChange={(e) => setAgentFilter(e.target.value)}
            style={{ minWidth: 140 }}
          >
            <option value="">{zh ? '全部 Agent' : 'All Agents'}</option>
            {data.filters.agents.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>

          {hasFilters && (
            <button
              className="btn"
              onClick={() => {
                setRuntimeFilter('')
                setProviderFilter('')
                setAgentFilter('')
              }}
              style={{ fontSize: 12, color: 'var(--accent)' }}
            >
              ✕ {zh ? '重置筛选' : 'Clear filters'}
            </button>
          )}
        </div>
      )}

      {error && (
        <div className="err" style={{ margin: 0 }}>
          {error}
        </div>
      )}

      {/* Never-synced callout */}
      {data && !data.last_sync_at && (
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
          <button className="btn primary" onClick={handleSync} disabled={syncing} style={{ marginTop: 4 }}>
            {syncing
              ? zh
                ? '正在同步...'
                : 'Syncing...'
              : zh
                ? '🔄 立即同步所有机器用量'
                : '🔄 Sync Fleet Usage Now'}
          </button>
        </div>
      )}

      {/* KPI Summary Cards */}
      {totals && (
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
            <div className="mono" style={{ fontSize: 11, color: totals.error_rate > 0.1 ? '#f85149' : 'var(--muted)', marginTop: 2 }}>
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
      )}

      {/* Daily Trend Chart */}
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
            <h3 style={{ margin: 0, fontSize: 14 }}>
              📈 {zh ? '每日趋势' : 'Daily Trend'}
            </h3>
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

      {/* By Machine Table (Core Multi-Host Breakdown) */}
      {data && (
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
                <tr style={{ borderBottom: '1px solid var(--border)', color: 'var(--muted)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 10px' }}>{zh ? '机器' : 'Machine'}</th>
                  <th style={{ padding: '8px 10px' }}>{zh ? '同步状态' : 'Sync'}</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>{zh ? '请求数' : 'Reqs'}</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>Input</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>Output</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>Cache Read</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>{zh ? '总 Token' : 'Total Tokens'}</th>
                  <th style={{ padding: '8px 10px', textAlign: 'right' }}>{zh ? '命中率' : 'Cache %'}</th>
                  <th style={{ padding: '8px 10px', width: 140 }}>{zh ? '占比' : 'Share'}</th>
                </tr>
              </thead>
              <tbody>
                {data.by_machine.map((m) => {
                  const badge = syncBadgeStyle(m.sync_status)
                  const selected = runtimeFilter === m.runtime_id
                  return (
                    <tr
                      key={m.runtime_id}
                      onClick={() =>
                        setRuntimeFilter((prev) => (prev === m.runtime_id ? '' : m.runtime_id))
                      }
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
                      <td className="mono" style={{ padding: '9px 10px', textAlign: 'right', color: '#4c9aff' }}>
                        {fmtTokens(m.input_tokens)}
                      </td>
                      <td className="mono" style={{ padding: '9px 10px', textAlign: 'right', color: '#3fb950' }}>
                        {fmtTokens(m.output_tokens)}
                      </td>
                      <td className="mono" style={{ padding: '9px 10px', textAlign: 'right', color: '#a371f7' }}>
                        {fmtTokens(m.cache_read_tokens)}
                      </td>
                      <td className="mono" style={{ padding: '9px 10px', textAlign: 'right', fontWeight: 600 }}>
                        {fmtTokens(m.total_tokens)}
                      </td>
                      <td className="mono" style={{ padding: '9px 10px', textAlign: 'right', color: 'var(--muted)' }}>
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
      )}

      {/* Model / Provider / Agent Breakdown Grid */}
      {data && (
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
            {data.by_model.length === 0 ? (
              <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
                {zh ? '暂无数据' : 'No data'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {data.by_model.slice(0, 15).map((row) => (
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
                      <div style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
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
                        <span style={{ color: 'var(--muted)' }}>({row.requests.toLocaleString()})</span>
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
            {data.by_provider.length === 0 ? (
              <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
                {zh ? '暂无数据' : 'No data'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {data.by_provider.map((row) => (
                  <div
                    key={row.provider}
                    onClick={() =>
                      setProviderFilter((prev) => (prev === row.provider ? '' : row.provider))
                    }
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
            {data.by_agent.length === 0 ? (
              <div style={{ color: 'var(--muted)', fontSize: 12, padding: '12px 0' }}>
                {zh ? '暂无数据' : 'No data'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {data.by_agent.map((row) => (
                  <div
                    key={row.agent}
                    onClick={() => setAgentFilter((prev) => (prev === row.agent ? '' : row.agent))}
                    style={{
                      cursor: 'pointer',
                      padding: '4px 6px',
                      borderRadius: 6,
                      background:
                        agentFilter === row.agent ? 'rgba(76, 154, 255, 0.12)' : undefined,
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
                        <span style={{ color: 'var(--muted)' }}>({row.requests.toLocaleString()})</span>
                      </div>
                    </div>
                    <ShareBar ratio={row.share} color="#d29922" />
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {loading && !data && (
        <div style={{ padding: 28, textAlign: 'center', color: 'var(--muted)' }}>
          {zh ? '加载中...' : 'Loading...'}
        </div>
      )}
    </div>
  )
}
