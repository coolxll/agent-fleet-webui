import type React from 'react'
import type { SessionSummary } from '../../api'
import AgentIcon from '../../components/AgentIcon'
import { useI18n } from '../../i18n'
import {
  formatSessionTime,
  type SessionGroup,
  type TimelineGroupMode,
  type ViewMode,
} from './helpers'

export function SessionsSidebar({
  sessions,
  total,
  loading,
  groups,
  viewMode,
  timelineGroup,
  expandedGroups,
  isSearching,
  selectedSessionId,
  onSelectViewMode,
  onSelectTimelineGroup,
  onToggleGroup,
  onExpandAll,
  onCollapseAll,
  onSelectSession,
  onTogglePin,
}: {
  sessions: SessionSummary[]
  total: number
  loading: boolean
  groups: SessionGroup[]
  viewMode: ViewMode
  timelineGroup: TimelineGroupMode
  expandedGroups: Record<string, boolean>
  isSearching: boolean
  selectedSessionId: string | null
  onSelectViewMode: (mode: ViewMode) => void
  onSelectTimelineGroup: (mode: TimelineGroupMode) => void
  onToggleGroup: (groupId: string) => void
  onExpandAll: () => void
  onCollapseAll: () => void
  onSelectSession: (session: SessionSummary) => void
  onTogglePin: (sid: string, e?: React.MouseEvent) => void
}) {
  const { t } = useI18n()

  const renderSessionCard = (item: SessionSummary, inGroup = false) => {
    const isSelected = selectedSessionId === item.id
    return (
      <div
        key={item.id}
        className={`session-card ${inGroup ? 'in-group' : ''} ${isSelected ? 'active' : ''}`}
        onClick={() => onSelectSession(item)}
      >
        <div className="session-card-top">
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <AgentIcon agent={item.agent_id} size={15} />
            {/* Context-aware badges to minimize clutter */}
            {viewMode !== 'agent' && (
              <span className="session-badge agent">{item.agent_id}</span>
            )}
            {viewMode !== 'machine' && (
              <span className="session-badge host">{item.host_name}</span>
            )}
            {viewMode !== 'project' && item.project_name && (
              <span className="session-badge project" title={item.project_path || ''}>
                {item.project_name}
              </span>
            )}
          </div>

          <button
            className="session-star-btn"
            onClick={(e) => onTogglePin(item.id, e)}
            title={item.is_pinned ? t('sessions.unpin') : t('sessions.pin')}
          >
            {item.is_pinned ? '⭐' : '☆'}
          </button>
        </div>

        <div className="session-card-title">{item.title}</div>

        <div className="session-card-footer">
          <span>{t('sessions.messagesCount', { count: item.message_count })}</span>
          <span>{formatSessionTime(item.updated_at)}</span>
        </div>
      </div>
    )
  }

  const groupCountLabel =
    viewMode === 'project'
      ? t('sessions.projectsCount', { count: groups.length })
      : viewMode === 'machine'
        ? t('sessions.machinesCount', { count: groups.length })
        : viewMode === 'agent'
          ? t('sessions.agentsCount', { count: groups.length })
          : timelineGroup === 'day'
            ? t('sessions.daysCount', { count: groups.length })
            : t('sessions.monthsCount', { count: groups.length })

  const isGroupedMode = viewMode !== 'timeline' || timelineGroup !== 'none'

  return (
    <div className="sessions-master-panel">
      {/* Panel Header */}
      <div className="sessions-panel-header">
        <span style={{ fontWeight: 600, fontSize: 13, color: 'var(--text)' }}>
          {t('sessions.title')}
        </span>
        <span style={{ fontSize: 12, color: 'var(--muted)' }}>
          {isGroupedMode
            ? `${groupCountLabel} · ${t('sessions.sessionsTotal', { count: total })}`
            : t('sessions.sessionsTotal', { count: total })}
        </span>
      </div>

      {/* View Mode Switcher */}
      <div className="sessions-mode-bar">
        <div className="sessions-segmented-control">
          <button
            className={`sessions-mode-tab ${viewMode === 'project' ? 'active' : ''}`}
            onClick={() => onSelectViewMode('project')}
            title={t('sessions.viewMode.byProject')}
          >
            <span>📁</span>
            <span>{t('sessions.viewMode.byProject')}</span>
          </button>
          <button
            className={`sessions-mode-tab ${viewMode === 'machine' ? 'active' : ''}`}
            onClick={() => onSelectViewMode('machine')}
            title={t('sessions.viewMode.byMachine')}
          >
            <span>🖥️</span>
            <span>{t('sessions.viewMode.byMachine')}</span>
          </button>
          <button
            className={`sessions-mode-tab ${viewMode === 'timeline' ? 'active' : ''}`}
            onClick={() => onSelectViewMode('timeline')}
            title={t('sessions.viewMode.timeline')}
          >
            <span>🕒</span>
            <span>{t('sessions.viewMode.timeline')}</span>
          </button>
          <button
            className={`sessions-mode-tab ${viewMode === 'agent' ? 'active' : ''}`}
            onClick={() => onSelectViewMode('agent')}
            title={t('sessions.viewMode.byAgent')}
          >
            <span>🤖</span>
            <span>{t('sessions.viewMode.byAgent')}</span>
          </button>
        </div>
      </div>

      {/* Timeline Optional Grouping Controls */}
      {viewMode === 'timeline' && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '6px 12px',
            background: 'var(--panel-2)',
            borderBottom: '1px solid var(--border)',
          }}
        >
          <span
            style={{
              fontSize: 11,
              color: 'var(--muted)',
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            🕒 {t('sessions.viewMode.timeline')}:
          </span>
          <div className="sessions-segmented-control" style={{ width: 'auto' }}>
            <button
              className={`sessions-mode-tab ${timelineGroup === 'none' ? 'active' : ''}`}
              onClick={() => onSelectTimelineGroup('none')}
              style={{ padding: '2px 8px', fontSize: 11 }}
            >
              {t('sessions.timelineGroup.none')}
            </button>
            <button
              className={`sessions-mode-tab ${timelineGroup === 'day' ? 'active' : ''}`}
              onClick={() => onSelectTimelineGroup('day')}
              style={{ padding: '2px 8px', fontSize: 11 }}
            >
              {t('sessions.timelineGroup.day')}
            </button>
            <button
              className={`sessions-mode-tab ${timelineGroup === 'month' ? 'active' : ''}`}
              onClick={() => onSelectTimelineGroup('month')}
              style={{ padding: '2px 8px', fontSize: 11 }}
            >
              {t('sessions.timelineGroup.month')}
            </button>
          </div>
        </div>
      )}

      {/* Group Expand/Collapse Actions (Only when in grouped modes) */}
      {isGroupedMode && groups.length > 0 && (
        <div className="sessions-group-actions-bar">
          <span>{groupCountLabel}</span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="sessions-text-btn" onClick={onExpandAll}>
              ▾ {t('sessions.expandAll')}
            </button>
            <button className="sessions-text-btn" onClick={onCollapseAll}>
              ▴ {t('sessions.collapseAll')}
            </button>
          </div>
        </div>
      )}

      {/* Scrollable Session List */}
      <div className="sessions-list-scroll">
        {loading && sessions.length === 0 ? (
          <div style={{ padding: 24, textAlign: 'center', color: 'var(--muted)' }}>
            {t('common.loading')}
          </div>
        ) : sessions.length === 0 ? (
          <div style={{ padding: 32, textAlign: 'center', color: 'var(--muted)' }}>
            {t('sessions.empty')}
          </div>
        ) : !isGroupedMode ? (
          // Timeline flat view
          sessions.map((item) => renderSessionCard(item, false))
        ) : (
          // Grouped Accordion View (By Project / Machine / Agent / Date / Month)
          groups.map((group) => {
            const isExpanded = isSearching ? true : !!expandedGroups[group.id]

            return (
              <div key={group.id} className="session-group-container">
                {/* Collapsible Group Header */}
                <div
                  className={`session-group-header ${group.hasPinned ? 'has-pinned' : ''}`}
                  onClick={() => onToggleGroup(group.id)}
                  title={group.subtitle || group.title}
                >
                  <div className="session-group-left">
                    <span className={`session-group-chevron ${isExpanded ? 'expanded' : ''}`}>
                      ▶
                    </span>
                    <span style={{ fontSize: 14 }}>{group.icon}</span>
                    <span className="session-group-title">{group.title}</span>
                    {group.hasPinned && <span title="Contains pinned session">⭐</span>}
                  </div>

                  <div className="session-group-right">
                    {/* If in project view, show distinct host badges */}
                    {viewMode === 'project' && group.hosts.length > 0 && (
                      <div style={{ display: 'flex', gap: 3 }}>
                        {group.hosts.slice(0, 2).map((h) => (
                          <span
                            key={h}
                            className="session-badge host"
                            style={{ fontSize: 10, padding: '1px 4px' }}
                            title={`Runs on ${h}`}
                          >
                            {h}
                          </span>
                        ))}
                        {group.hosts.length > 2 && (
                          <span
                            className="session-badge host"
                            style={{ fontSize: 10, padding: '1px 4px' }}
                            title={group.hosts.join(', ')}
                          >
                            +{group.hosts.length - 2}
                          </span>
                        )}
                      </div>
                    )}

                    {/* Agents mini icons */}
                    <div className="session-group-agents">
                      {group.agents.map((ag) => (
                        <AgentIcon key={ag} agent={ag} size={13} />
                      ))}
                    </div>

                    {/* Sessions count badge */}
                    <span className="session-group-badge-count">{group.items.length}</span>
                  </div>
                </div>

                {/* Group Items Body */}
                {isExpanded && (
                  <div className="session-group-body">
                    {group.items.map((item) => renderSessionCard(item, true))}
                  </div>
                )}
              </div>
            )
          })
        )}

        {sessions.length > 0 && (
          <div
            style={{
              padding: '14px 12px 20px',
              textAlign: 'center',
              fontSize: 11,
              color: 'var(--muted)',
              borderTop: '1px solid rgba(255, 255, 255, 0.04)',
            }}
          >
            {sessions.length >= total
              ? `✓ 已载入全部 ${total} 条历史会话（最早记录至 ${sessions[sessions.length - 1]?.updated_at?.slice(0, 10) || '2026-02'}）`
              : `已载入 ${sessions.length} / ${total} 条会话（包含至 ${sessions[sessions.length - 1]?.updated_at?.slice(0, 10) || ''}）`}
          </div>
        )}
      </div>
    </div>
  )
}
