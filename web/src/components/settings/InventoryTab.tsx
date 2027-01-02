import type { Runtime } from '../../api'
import { useI18n } from '../../i18n'
import InventoryManager from '../InventoryManager'

export function InventoryTab({
  runtimes,
  onDataChanged,
  onToggleRuntime,
  onDeleteRuntime,
}: {
  runtimes: Runtime[]
  onDataChanged?: () => void
  onToggleRuntime: (rt: Runtime) => void
  onDeleteRuntime: (rt: Runtime) => void
}) {
  const { t, language } = useI18n()

  return (
    <div>
      <InventoryManager onDataChanged={onDataChanged} />

      <div className="settings-sub-panel" style={{ marginTop: 18 }}>
        <div className="settings-sub-title">
          {language === 'zh' ? '独立环境与扫描开关' : 'Runtimes Control'}
        </div>
        <table className="ts-table" style={{ fontSize: 12 }}>
          <thead>
            <tr>
              <th>{t('overview.thHost')}</th>
              <th>{t('overview.thKind')}</th>
              <th>{t('overview.thTransport')}</th>
              <th style={{ textAlign: 'right' }}>{t('overview.thEnabled')}</th>
              <th style={{ textAlign: 'right', width: 60 }}>{t('overview.thRemove')}</th>
            </tr>
          </thead>
          <tbody>
            {runtimes.map((r) => (
              <tr key={r.id}>
                <td className="mono">
                  {r.host}
                  {r.key && r.key !== 'native' && (
                    <span className="ts-tag" style={{ marginLeft: 6 }}>
                      {r.key}
                    </span>
                  )}
                </td>
                <td>
                  <span className="tag">{r.kind}</span>
                </td>
                <td className="small muted">{r.transport}</td>
                <td style={{ textAlign: 'right' }}>
                  <button
                    className={'tag ' + (r.enabled ? 'ok' : 'unknown')}
                    style={{ cursor: 'pointer' }}
                    onClick={() => onToggleRuntime(r)}
                  >
                    {r.enabled ? t('common.on') : t('common.off')}
                  </button>
                </td>
                <td style={{ textAlign: 'right' }}>
                  <button
                    className="tag bad"
                    style={{ cursor: 'pointer' }}
                    onClick={() => onDeleteRuntime(r)}
                    title={t('overview.removeTitle')}
                  >
                    ✕
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
