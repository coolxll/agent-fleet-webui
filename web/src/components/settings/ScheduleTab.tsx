import type { Overview, ScheduleConfig, SchedulePatch } from '../../api'
import { useI18n } from '../../i18n'
import { formatRunStarted, getRunStatusTagClass } from './helpers'

export function ScheduleTab({
  schedule,
  overview,
  onSaveSchedule,
}: {
  schedule: ScheduleConfig | null
  overview: Overview | null
  onSaveSchedule: (patch: SchedulePatch) => void
}) {
  const { t } = useI18n()

  return (
    <div>
      <div className="settings-sub-panel">
        <div className="settings-sub-title">{t('schedule.title')}</div>
        {schedule ? (
          <div
            style={{
              display: 'flex',
              gap: 12,
              alignItems: 'center',
              flexWrap: 'wrap',
              padding: '6px 0',
            }}
          >
            <label
              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}
            >
              <input
                type="checkbox"
                checked={schedule.enabled}
                onChange={(e) => onSaveSchedule({ enabled: e.target.checked })}
              />
              <span>{t('schedule.every')}</span>
            </label>
            <select
              value={schedule.interval_seconds}
              onChange={(e) => onSaveSchedule({ interval_seconds: Number(e.target.value) })}
            >
              <option value={600}>{t('schedule.10m')}</option>
              <option value={1800}>{t('schedule.30m')}</option>
              <option value={3600}>{t('schedule.1h')}</option>
              <option value={21600}>{t('schedule.6h')}</option>
              <option value={86400}>{t('schedule.24h')}</option>
            </select>
            <span className="muted small">
              {schedule.running ? `● ${t('schedule.running')}` : `○ ${t('schedule.idle')}`}
            </span>
          </div>
        ) : (
          <div className="muted small">{t('common.loading')}</div>
        )}
      </div>

      {overview && overview.recent_runs && (
        <div className="settings-sub-panel" style={{ marginTop: 14 }}>
          <div className="settings-sub-title">{t('overview.recentRuns')}</div>
          {overview.recent_runs.length === 0 ? (
            <div className="muted small">{t('overview.noScans')}</div>
          ) : (
            <table className="ts-table" style={{ fontSize: 12 }}>
              <thead>
                <tr>
                  <th>{t('overview.thStarted')}</th>
                  <th>{t('overview.thStatus')}</th>
                  <th>{t('overview.thResult')}</th>
                </tr>
              </thead>
              <tbody>
                {overview.recent_runs.map((r) => (
                  <tr key={r.id}>
                    <td className="small">{formatRunStarted(r.started)}</td>
                    <td>
                      <span className={'tag ' + getRunStatusTagClass(r.status)}>{r.status}</span>
                    </td>
                    <td className="small">
                      {t('overview.runResult', {
                        succeeded: r.succeeded,
                        failed: r.failed,
                        total: r.total,
                      })}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}
