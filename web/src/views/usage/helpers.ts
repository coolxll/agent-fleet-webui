export type WindowOption = { days: number; labelZh: string; labelEn: string }

export type UsageChartMode = 'tokens' | 'requests'

export interface SyncBadgeStyle {
  bg: string
  color: string
  border: string
}

export const WINDOW_OPTIONS: WindowOption[] = [
  { days: 1, labelZh: '今日', labelEn: 'Today' },
  { days: 7, labelZh: '近 7 天', labelEn: '7 Days' },
  { days: 14, labelZh: '近 14 天', labelEn: '14 Days' },
  { days: 30, labelZh: '近 30 天', labelEn: '30 Days' },
  { days: 0, labelZh: '全部', labelEn: 'All' },
]

export function fmtTokens(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0'
  if (n >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return String(Math.round(n))
}

export function fmtPct(ratio: number | undefined): string {
  if (ratio === undefined || !Number.isFinite(ratio)) return '0.0%'
  return `${(ratio * 100).toFixed(1)}%`
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)}s`
  return `${Math.round(ms)}ms`
}

export function fmtRelTime(
  iso: string | null | undefined,
  zh: boolean,
  nowMs: number = Date.now()
): string {
  if (!iso) return zh ? '从未同步' : 'Never'
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return iso
  const diffSec = Math.max(0, Math.floor((nowMs - t) / 1000))
  if (diffSec < 60) return zh ? `${diffSec} 秒前` : `${diffSec}s ago`
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return zh ? `${diffMin} 分钟前` : `${diffMin}m ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return zh ? `${diffHr} 小时前` : `${diffHr}h ago`
  const diffDay = Math.floor(diffHr / 24)
  return zh ? `${diffDay} 天前` : `${diffDay}d ago`
}

export function shortDay(day: string): string {
  return day.length >= 10 ? day.slice(5) : day
}

export function syncBadgeStyle(status: string): SyncBadgeStyle {
  switch (status) {
    case 'ok':
      return { bg: 'rgba(63, 185, 80, 0.14)', color: '#3fb950', border: 'rgba(63, 185, 80, 0.35)' }
    case 'missing':
      return {
        bg: 'rgba(139, 149, 166, 0.14)',
        color: '#8b95a6',
        border: 'rgba(139, 149, 166, 0.3)',
      }
    case 'error':
      return { bg: 'rgba(248, 81, 73, 0.14)', color: '#f85149', border: 'rgba(248, 81, 73, 0.35)' }
    default:
      return {
        bg: 'rgba(210, 153, 34, 0.14)',
        color: '#d29922',
        border: 'rgba(210, 153, 34, 0.35)',
      }
  }
}

export function computeSyncDays(windowDays: number): number {
  return windowDays === 0 || windowDays > 30 ? 90 : 30
}

export function computeSharePercent(ratio: number | undefined): number {
  if (ratio === undefined || !Number.isFinite(ratio)) return 0
  return Math.max(0, Math.min(100, Math.round(ratio * 1000) / 10))
}
