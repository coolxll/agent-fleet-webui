import type { AgentViewResponse } from '../../api'
import { useI18n } from '../../i18n'
import { parseVariantSignature } from './helpers'

export function ConfigVariantsPanel({
  data,
  customBaselineIdx,
  onSetBaselineIdx,
  onCompareGroupToBaseline,
}: {
  data: AgentViewResponse
  customBaselineIdx: number
  onSetBaselineIdx: (idx: number) => void
  onCompareGroupToBaseline: (groupMachines: string[], baselineIdx: number) => void
}) {
  const { t, language } = useI18n()

  return (
    <div className="panel">
      <h2>
        <span>
          {language === 'zh' ? '配置一致性基准与变体' : 'Configuration Variants & Baseline'}
        </span>
        {data.consistent_configs ? (
          <span className="tag ok">{language === 'zh' ? '全机队完全一致' : 'Fleet Consistent'}</span>
        ) : (
          <span className="tag warn">
            {language === 'zh'
              ? `${data.config_groups.length} 种变体`
              : `${data.config_groups.length} variants`}
          </span>
        )}
      </h2>
      <div className="body">
        {data.config_groups.length === 0 ? (
          <div className="muted small">{t('machines.noAgents')}</div>
        ) : data.consistent_configs ? (
          <div className="muted small" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ color: 'var(--ok)', fontSize: 16 }}>✓</span>
            <span>{t('agents.everyMachineSame')}</span>
            <span className="mono small tag" style={{ marginLeft: 8 }}>
              {data.config_groups[0]?.signature}
            </span>
          </div>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
              gap: 12,
            }}
          >
            {data.config_groups.map((g, idx: number) => {
              const isBaseline = idx === customBaselineIdx
              const parsed = parseVariantSignature(g.signature)
              return (
                <div
                  key={g.signature}
                  className="config-variant-card"
                  style={{
                    border: isBaseline
                      ? '1px solid rgba(63, 185, 80, 0.45)'
                      : '1px solid var(--border)',
                    background: isBaseline ? 'rgba(63, 185, 80, 0.05)' : 'var(--panel-2)',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      marginBottom: 6,
                    }}
                  >
                    <span className={'tag ' + (isBaseline ? 'ok' : 'warn')}>
                      {isBaseline
                        ? language === 'zh'
                          ? g.count > 1
                            ? `主流基线 (${g.count} 台机器)`
                            : `基准配置 (${g.machines[0] || '1 台'})`
                          : `Baseline (${g.count} machines)`
                        : language === 'zh'
                          ? `变体 ${idx + 1} (${g.count} 台机器)`
                          : `Variant ${idx + 1} (${g.count} machines)`}
                    </span>
                    <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                      {!isBaseline && (
                        <>
                          <button
                            className="btn small"
                            style={{ padding: '2px 6px', fontSize: 11 }}
                            onClick={() => onSetBaselineIdx(idx)}
                            title={language === 'zh' ? '将此配置设为对比基准' : 'Set as Baseline'}
                          >
                            {language === 'zh' ? '设为基准' : 'Set Baseline'}
                          </button>
                          <button
                            className="btn small"
                            style={{ padding: '2px 8px', fontSize: 11 }}
                            onClick={() => onCompareGroupToBaseline(g.machines, customBaselineIdx)}
                          >
                            ⚡ {language === 'zh' ? '与基准对比' : 'Diff vs Baseline'}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="small mono" style={{ lineHeight: 1.45 }}>
                    <div>
                      <span className="muted">Model: </span>
                      {parsed.model}
                    </div>
                    <div>
                      <span className="muted">Provider: </span>
                      {parsed.provider}
                    </div>
                    <div
                      style={{
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      <span className="muted">Endpoint: </span>
                      {parsed.endpoint}
                    </div>
                  </div>
                  <div className="small muted" style={{ marginTop: 6, fontSize: 11 }}>
                    {g.machines.slice(0, 3).join(', ')}
                    {g.machines.length > 3 ? ` +${g.machines.length - 3}` : ''}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
