import { useI18n } from '../../i18n'

export interface SessionsFacets {
  agents: string[]
  hosts: string[]
  projects: string[]
}

export function SessionsTopBar({
  searchQuery,
  onSearchChange,
  filterHost,
  onFilterHostChange,
  filterAgent,
  onFilterAgentChange,
  filterProject,
  onFilterProjectChange,
  filterPinned,
  onTogglePinned,
  facets,
  syncing,
  onSync,
}: {
  searchQuery: string
  onSearchChange: (val: string) => void
  filterHost: string
  onFilterHostChange: (val: string) => void
  filterAgent: string
  onFilterAgentChange: (val: string) => void
  filterProject: string
  onFilterProjectChange: (val: string) => void
  filterPinned: boolean
  onTogglePinned: () => void
  facets: SessionsFacets
  syncing: boolean
  onSync: () => void
}) {
  const { t } = useI18n()

  return (
    <div className="sessions-topbar">
      <div className="sessions-search-group">
        <span style={{ fontSize: 16 }}>🔍</span>
        <input
          type="text"
          className="sessions-search-input"
          placeholder={t('sessions.searchPlaceholder')}
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
        />
        {searchQuery && (
          <button className="sessions-clear-btn" onClick={() => onSearchChange('')}>
            ✕
          </button>
        )}
      </div>

      <div className="sessions-filters-group">
        {/* Host filter */}
        <select
          className="session-select"
          value={filterHost}
          onChange={(e) => onFilterHostChange(e.target.value)}
        >
          <option value="">🖥️ {t('sessions.allHosts')}</option>
          {facets.hosts.map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>

        {/* Agent filter */}
        <select
          className="session-select"
          value={filterAgent}
          onChange={(e) => onFilterAgentChange(e.target.value)}
        >
          <option value="">🤖 {t('sessions.allAgents')}</option>
          {facets.agents.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>

        {/* Project filter */}
        <select
          className="session-select"
          value={filterProject}
          onChange={(e) => onFilterProjectChange(e.target.value)}
        >
          <option value="">📁 {t('sessions.allProjects')}</option>
          {facets.projects.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>

        {/* Pinned filter toggle */}
        <button
          className={`btn ${filterPinned ? 'primary' : ''}`}
          onClick={onTogglePinned}
          title={t('sessions.pinnedOnly')}
        >
          ⭐ {t('sessions.pinnedOnly')}
        </button>

        {/* Sync Button */}
        <button
          className="btn primary"
          onClick={onSync}
          disabled={syncing}
          style={{ marginLeft: 'auto' }}
        >
          {syncing ? `🔄 ${t('sessions.syncing')}` : `🔄 ${t('sessions.sync')}`}
        </button>
      </div>
    </div>
  )
}
