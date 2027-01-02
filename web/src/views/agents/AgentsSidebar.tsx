import AgentIcon, { agentLabel } from '../../components/AgentIcon'
import { useI18n } from '../../i18n'
import { ALL_AGENT_IDS, type AgentSummary } from './helpers'

export function AgentsSidebar({
  activeAgent,
  agentSummaries,
  onSelectAgent,
}: {
  activeAgent: string
  agentSummaries: Record<string, AgentSummary>
  onSelectAgent: (aid: string) => void
}) {
  const { language } = useI18n()

  return (
    <div className="workbench-sidebar">
      <div className="workbench-sidebar-header">
        <span
          style={{
            fontWeight: 600,
            fontSize: 13,
            textTransform: 'uppercase',
            letterSpacing: 0.5,
            color: 'var(--muted)',
          }}
        >
          {language === 'zh' ? '已纳管 AGENT' : 'AGENTS'}
        </span>
      </div>
      <div className="workbench-nav-list">
        {ALL_AGENT_IDS.map((aid) => {
          const summary = agentSummaries[aid]
          const isSelected = activeAgent === aid
          const count = summary?.count ?? 0
          const behind = summary?.behind ?? 0
          const variants = summary?.variants ?? 1

          return (
            <div
              key={aid}
              className={'workbench-nav-item ' + (isSelected ? 'active' : '')}
              onClick={() => onSelectAgent(aid)}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                <AgentIcon agent={aid} size={18} />
                <span className="bold" style={{ fontSize: 13 }}>
                  {agentLabel(aid)}
                </span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                {behind > 0 && (
                  <span
                    className="tag warn"
                    style={{ fontSize: 10, padding: '0 5px' }}
                    title={`${behind} machine(s) behind`}
                  >
                    ⬆️ {behind}
                  </span>
                )}
                {variants > 1 && (
                  <span
                    className="tag"
                    style={{ fontSize: 10, padding: '0 5px', color: 'var(--warn)' }}
                    title={`${variants} config variants`}
                  >
                    ⚠️ {variants}
                  </span>
                )}
                <span className="ts-tag" style={{ fontSize: 11 }}>
                  {count}
                </span>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
