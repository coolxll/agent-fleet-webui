import type { DiffChange, InstallationDiff } from '../../api'
import { useI18n } from '../../i18n'
import { formatDiffSideLabel, formatDiffValue } from './helpers'

export function InlineDiffTable({ diff }: { diff: InstallationDiff }) {
  const { t } = useI18n()
  if (diff.identical) {
    return (
      <div className="muted small" style={{ padding: '8px 0', color: 'var(--ok)' }}>
        ✓{' '}
        {t('diff.identicallyConfigured', {
          hostA: diff.a.runtime?.host || 'A',
          hostB: diff.b.runtime?.host || 'B',
        })}
      </div>
    )
  }

  return (
    <div>
      <div style={{ marginBottom: 10, display: 'flex', gap: 8 }}>
        <span className="tag">{t('diff.changesCount', { count: diff.changes.length })}</span>
      </div>
      <table className="ts-table" style={{ fontSize: 12 }}>
        <thead>
          <tr>
            <th style={{ width: '30%' }}>{t('diff.field')}</th>
            <th style={{ width: '35%' }}>A: {formatDiffSideLabel(diff.a)}</th>
            <th style={{ width: '35%' }}>B: {formatDiffSideLabel(diff.b)}</th>
          </tr>
        </thead>
        <tbody>
          {diff.changes.map((c: DiffChange, i: number) => {
            const valA = formatDiffValue(c.a)
            const valB = formatDiffValue(c.b)
            return (
              <tr key={i}>
                <td className="mono bold">{c.path}</td>
                <td
                  className="mono"
                  style={{ color: c.kind === 'removed' ? 'var(--bad)' : undefined }}
                >
                  {valA !== null ? valA : <span className="muted">null</span>}
                </td>
                <td
                  className="mono"
                  style={{ color: c.kind === 'added' ? 'var(--ok)' : undefined }}
                >
                  {valB !== null ? valB : <span className="muted">null</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function InlineDiffPanel({
  selectedCount,
  diffLoading,
  diffResult,
  onClose,
}: {
  selectedCount: number
  diffLoading: boolean
  diffResult: InstallationDiff | null
  onClose: () => void
}) {
  const { t, language } = useI18n()

  return (
    <div className="panel" style={{ border: '1px solid var(--accent)' }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '10px 14px',
          borderBottom: '1px solid var(--border)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 16 }}>⚖️</span>
          <span style={{ fontWeight: 600, fontSize: 14 }}>
            {language === 'zh' ? '就地字段级配置对比' : 'Inline Field-Level Diff'}
          </span>
          {selectedCount === 1 && (
            <span className="muted small">
              ({language === 'zh' ? '请勾选第 2 台机器进行对比' : 'select 1 more machine to compare'})
            </span>
          )}
        </div>
        <button className="btn small" onClick={onClose}>
          ✕ {t('common.close')}
        </button>
      </div>
      <div className="body">
        {diffLoading && <div className="muted small">{t('common.loading')}</div>}
        {diffResult && <InlineDiffTable diff={diffResult} />}
      </div>
    </div>
  )
}
