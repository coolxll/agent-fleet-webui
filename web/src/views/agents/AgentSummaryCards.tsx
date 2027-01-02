import type { AgentViewResponse } from '../../api'
import AgentIcon from '../../components/AgentIcon'
import { useI18n } from '../../i18n'

export function AgentSummaryCards({
  data,
  onTriggerAgentUpgradeAll,
}: {
  data: AgentViewResponse
  onTriggerAgentUpgradeAll: (agent: string) => void
}) {
  const { t, language } = useI18n()
  const v = data.version

  return (
    <div className="cards" style={{ marginBottom: 16 }}>
      <div className="card">
        <div className="label">{t('agents.agent')}</div>
        <div
          className="value"
          style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 19 }}
        >
          <AgentIcon agent={data.agent} size={22} />
          <span>{data.name}</span>
        </div>
        <div className="hint" style={{ marginTop: 4 }}>
          {data.detected_count} {language === 'zh' ? '台机器已安装' : 'machines installed'}
        </div>
      </div>

      <div className="card">
        <div className="label">
          {v?.unknown_source
            ? t('agents.latestVersion')
            : v?.source === 'github'
              ? t('agents.latestOnGithub')
              : t('agents.latestOnNpm')}
        </div>
        <div className="value mono" style={{ fontSize: 18 }}>
          {v?.latest_available || <span className="muted">{t('common.unknown')}</span>}
        </div>
        <div className="hint">
          {v?.package ? (
            <a
              href={data.release_url || `https://www.npmjs.com/package/${v.package}`}
              target="_blank"
              rel="noreferrer"
              style={{ color: 'var(--accent)', textDecoration: 'none' }}
            >
              {v.package}
            </a>
          ) : (
            t('agents.noRegistry')
          )}
        </div>
      </div>

      <div className="card">
        <div className="label">{t('agents.upToDate')}</div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div className="value" style={{ color: 'var(--ok)', fontSize: 20 }}>
            {v?.up_to_date || 0}
          </div>
          {(v?.behind ?? 0) > 0 && (
            <button
              className="btn small"
              onClick={() => onTriggerAgentUpgradeAll(data.agent)}
              style={{
                borderColor: 'rgba(210, 153, 34, 0.5)',
                color: '#e3b341',
                fontSize: 11,
                padding: '2px 8px',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 4,
              }}
              title={
                language === 'zh'
                  ? `一键升级全机队所有落后的 ${data.name}`
                  : `Upgrade all outdated ${data.name} across fleet`
              }
            >
              <span>⚡</span>
              <span>
                {language === 'zh'
                  ? `一键更新全机队 (${v?.behind ?? 0})`
                  : `Upgrade All (${v?.behind ?? 0})`}
              </span>
            </button>
          )}
        </div>
        <div className="hint" style={{ marginTop: 4 }}>
          {v?.behind ? (
            <span style={{ color: 'var(--warn)' }}>{t('agents.behind', { count: v.behind })}</span>
          ) : (
            t('version.upToDate')
          )}
        </div>
      </div>

      <div className="card">
        <div className="label">{t('agents.config')}</div>
        <div className="value" style={{ fontSize: 18 }}>
          {data.consistent_configs ? (
            <span style={{ color: 'var(--ok)' }}>{t('agents.consistent')}</span>
          ) : (
            <span style={{ color: 'var(--warn)' }}>
              {t('agents.variants', { count: data.config_groups.length })}
            </span>
          )}
        </div>
        <div className="hint">
          {data.consistent_configs ? t('agents.consistentHint') : t('agents.differHint')}
        </div>
      </div>
    </div>
  )
}
