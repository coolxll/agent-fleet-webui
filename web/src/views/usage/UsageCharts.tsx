import { useMemo, useState } from 'react'
import type { UsageDailyPoint } from '../../api'
import { computeSharePercent, fmtTokens, shortDay, type UsageChartMode } from './helpers'

export function DailyChart({
  daily,
  mode,
  zh,
}: {
  daily: UsageDailyPoint[]
  mode: UsageChartMode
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
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#4c9aff',
                    display: 'inline-block',
                  }}
                />
                {zh ? '输入' : 'Input'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#3fb950',
                    display: 'inline-block',
                  }}
                />
                {zh ? '输出' : 'Output'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#a371f7',
                    display: 'inline-block',
                  }}
                />
                {zh ? '缓存读取' : 'Cache Read'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#d29922',
                    display: 'inline-block',
                  }}
                />
                {zh ? '缓存写入' : 'Cache Write'}
              </span>
            </>
          ) : (
            <>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#3fb950',
                    display: 'inline-block',
                  }}
                />
                {zh ? '成功请求' : 'OK'}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: 2,
                    background: '#f85149',
                    display: 'inline-block',
                  }}
                />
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
            <strong>{hovered.day}</strong> · {zh ? '总计' : 'Total'}{' '}
            {fmtTokens(hovered.total_tokens)} ( In {fmtTokens(hovered.input_tokens)} / Out{' '}
            {fmtTokens(hovered.output_tokens)} / Cache {fmtTokens(hovered.cache_read_tokens)}) ·{' '}
            {hovered.requests.toLocaleString()} {zh ? '次请求' : 'reqs'}
            {hovered.error_requests > 0 ? ` (${hovered.error_requests} err)` : ''}
          </div>
        )}
      </div>
    </div>
  )
}

export function ShareBar({ ratio, color = '#4c9aff' }: { ratio?: number; color?: string }) {
  const pct = computeSharePercent(ratio)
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
      <span
        className="mono"
        style={{ fontSize: 11, color: 'var(--muted)', width: 42, textAlign: 'right' }}
      >
        {pct.toFixed(1)}%
      </span>
    </div>
  )
}
