import type { DaemonStats, GroupByDimension, ServiceFilter, StatusFilter } from './types'

type DaemonsToolbarProps = {
  compact: boolean
  zh: boolean
  groupBy: GroupByDimension
  filter: ServiceFilter
  excludeWin: boolean
  statusFilter: StatusFilter
  search: string
  viewMode: 'table' | 'cards'
  busy: string | null
  loading: boolean
  stats: DaemonStats
  machineGroupsCount: number
  filteredMachineGroupsCount: number
  allDaemonRowsCount: number
  filteredDaemonRowsCount: number
  onSetGroupBy: (dim: GroupByDimension) => void
  onSetFilter: (filter: ServiceFilter) => void
  onToggleExcludeWin: (checked: boolean) => void
  onSetStatusFilter: (status: StatusFilter) => void
  onSetSearch: (search: string) => void
  onSetViewMode: (mode: 'table' | 'cards') => void
  onRefreshAll: () => void
  onResetFilters: () => void
}

export default function DaemonsToolbar({
  compact,
  zh,
  groupBy,
  filter,
  excludeWin,
  statusFilter,
  search,
  viewMode,
  busy,
  loading,
  stats,
  machineGroupsCount,
  filteredMachineGroupsCount,
  allDaemonRowsCount,
  filteredDaemonRowsCount,
  onSetGroupBy,
  onSetFilter,
  onToggleExcludeWin,
  onSetStatusFilter,
  onSetSearch,
  onSetViewMode,
  onRefreshAll,
  onResetFilters,
}: DaemonsToolbarProps) {
  return (
    <>
      <div className="daemons-header">
        <div className="daemons-title">
          <h2>
            {compact
              ? zh
                ? '常驻守护服务 (Daemons & Supervisors)'
                : 'Daemons & Supervisors'
              : zh
                ? '守护服务与宿主'
                : 'Daemons & Supervisors'}
          </h2>
          {!compact && (
            <p>
              {zh
                ? '支持按机器或按 Daemon 自由切换，纳管各环境中的 Paseo、Herdr 等守护服务。'
                : 'Centralized observability for Paseo, Herdr and background daemons across all hosts.'}
            </p>
          )}
        </div>

        <div className="daemons-actions">
          {!compact && (
            <>
              {/* Group By Dimension Toggle */}
              <div className="daemons-dimension-switch">
                <button
                  className={'daemons-dimension-btn' + (groupBy === 'machine' ? ' active' : '')}
                  onClick={() => onSetGroupBy('machine')}
                  title={zh ? '按机器节点分组统览' : 'Group by machine'}
                >
                  🖥️ {zh ? '按机器看' : 'By Machine'} ({machineGroupsCount})
                </button>
                <button
                  className={'daemons-dimension-btn' + (groupBy === 'daemon' ? ' active' : '')}
                  onClick={() => onSetGroupBy('daemon')}
                  title={zh ? '按守护服务展开' : 'View by daemon'}
                >
                  ⚡ {zh ? '按 Daemon 看' : 'By Daemon'} ({allDaemonRowsCount})
                </button>
              </div>

              {/* Service filter tabs (if By Daemon) */}
              {groupBy === 'daemon' && (
                <div className="daemons-filter-tabs">
                  <button
                    className={'daemons-filter-btn' + (filter === 'all' ? ' active' : '')}
                    onClick={() => onSetFilter('all')}
                  >
                    {zh ? '全部' : 'All'}
                  </button>
                  <button
                    className={'daemons-filter-btn' + (filter === 'herdr' ? ' active' : '')}
                    onClick={() => onSetFilter('herdr')}
                  >
                    Herdr
                  </button>
                  <button
                    className={'daemons-filter-btn' + (filter === 'paseo' ? ' active' : '')}
                    onClick={() => onSetFilter('paseo')}
                  >
                    Paseo
                  </button>
                </div>
              )}

              {/* Exclude Windows Hosts Toggle */}
              <label
                className="daemons-toggle-label"
                title={zh ? '忽略名称包含 -win 的 Windows 主机' : 'Exclude -win Windows hosts'}
              >
                <input
                  type="checkbox"
                  checked={excludeWin}
                  onChange={(e) => onToggleExcludeWin(e.target.checked)}
                />
                <span>{zh ? '排除 -win 主机' : 'Exclude -win'}</span>
              </label>

              {/* Status Filter dropdown */}
              <select
                value={statusFilter}
                onChange={(e) => onSetStatusFilter(e.target.value as StatusFilter)}
                style={{
                  padding: '5px 10px',
                  fontSize: 12,
                  borderRadius: 6,
                  border: '1px solid var(--border)',
                  background: 'var(--panel)',
                  color: 'inherit',
                  cursor: 'pointer',
                }}
              >
                <option value="all">{zh ? '全部状态' : 'All Status'} ({stats.total})</option>
                <option value="running">{zh ? '● 运行中' : '● Running'} ({stats.running})</option>
                <option value="stopped">{zh ? '● 未启动' : '● Stopped'} ({stats.stopped})</option>
                <option value="not_installed">{zh ? '● 未安装' : '● Not installed'} ({stats.notInstalled})</option>
                {stats.error > 0 && <option value="error">{zh ? '● 异常' : '● Errors'} ({stats.error})</option>}
                {stats.upgrades > 0 && <option value="upgrades">{zh ? '↑ 可升级' : '↑ Has Update'} ({stats.upgrades})</option>}
              </select>

              {/* Keyword search */}
              <input
                type="text"
                placeholder={zh ? '搜索主机 / 端点…' : 'Filter hosts / endpoints…'}
                value={search}
                onChange={(e) => onSetSearch(e.target.value)}
                style={{
                  padding: '5px 10px',
                  fontSize: 12,
                  borderRadius: 6,
                  border: '1px solid var(--border)',
                  background: 'var(--panel)',
                  color: 'inherit',
                  width: 140,
                }}
              />

              {/* View Switcher */}
              <div className="daemons-view-switch">
                <button
                  className={'daemons-view-switch-btn' + (viewMode === 'table' ? ' active' : '')}
                  onClick={() => onSetViewMode('table')}
                  title={zh ? '表格视图' : 'Table View'}
                >
                  ☰ {zh ? '表格' : 'Table'}
                </button>
                <button
                  className={'daemons-view-switch-btn' + (viewMode === 'cards' ? ' active' : '')}
                  onClick={() => onSetViewMode('cards')}
                  title={zh ? '卡片视图' : 'Cards View'}
                >
                  ▦ {zh ? '卡片' : 'Cards'}
                </button>
              </div>
            </>
          )}

          <button
            className="btn small"
            disabled={!!busy || loading}
            onClick={onRefreshAll}
          >
            {busy === 'all' ? (zh ? '检查中…' : 'Checking…') : zh ? '刷新全部服务' : 'Refresh All'}
          </button>
        </div>
      </div>

      {/* Summary stats bar with clickable filter pills */}
      {!compact && (
        <div className="daemons-summary-bar">
          <span
            className={'daemon-stat-pill' + (statusFilter === 'all' ? ' active' : '')}
            onClick={() => onSetStatusFilter('all')}
            title={zh ? '显示全部服务' : 'Show all services'}
          >
            {zh ? '全部实例' : 'All'}: <strong>{stats.total}</strong>
          </span>

          <span
            className={'daemon-stat-pill' + (statusFilter === 'running' ? ' active' : '')}
            onClick={() => onSetStatusFilter(statusFilter === 'running' ? 'all' : 'running')}
            title={zh ? '筛选运行中的服务' : 'Filter running services'}
          >
            <span className="daemon-stat-dot ok" />
            {zh ? '运行中' : 'Running'}: <strong>{stats.running}</strong>
          </span>

          <span
            className={'daemon-stat-pill' + (statusFilter === 'stopped' ? ' active' : '')}
            onClick={() => onSetStatusFilter(statusFilter === 'stopped' ? 'all' : 'stopped')}
            title={zh ? '筛选未启动的服务' : 'Filter stopped services'}
          >
            <span className="daemon-stat-dot warn" />
            {zh ? '未启动' : 'Stopped'}: <strong>{stats.stopped}</strong>
          </span>

          <span
            className={'daemon-stat-pill' + (statusFilter === 'not_installed' ? ' active' : '')}
            onClick={() => onSetStatusFilter(statusFilter === 'not_installed' ? 'all' : 'not_installed')}
            title={zh ? '筛选未安装的服务' : 'Filter not installed'}
          >
            <span className="daemon-stat-dot unknown" />
            {zh ? '未安装' : 'Not installed'}: <strong>{stats.notInstalled}</strong>
          </span>

          {stats.error > 0 && (
            <span
              className={'daemon-stat-pill' + (statusFilter === 'error' ? ' active' : '')}
              onClick={() => onSetStatusFilter(statusFilter === 'error' ? 'all' : 'error')}
              title={zh ? '筛选异常或失败的服务' : 'Filter errors'}
            >
              <span className="daemon-stat-dot bad" />
              {zh ? '异常 / 失败' : 'Errors'}: <strong>{stats.error}</strong>
            </span>
          )}

          {stats.upgrades > 0 && (
            <span
              className={'daemon-stat-pill' + (statusFilter === 'upgrades' ? ' active' : '')}
              onClick={() => onSetStatusFilter(statusFilter === 'upgrades' ? 'all' : 'upgrades')}
              title={zh ? '筛选有新版本的服务' : 'Filter services with updates'}
            >
              <span style={{ color: 'var(--warn, #f59e0b)', fontSize: 11 }}>▲</span>
              {zh ? '可升级' : 'Upgrades'}: <strong>{stats.upgrades}</strong>
            </span>
          )}

          {(statusFilter !== 'all' || search || !excludeWin) && (
            <button
              className="btn small"
              style={{
                padding: '2px 8px',
                fontSize: 11,
                background: 'rgba(255,255,255,0.06)',
                borderColor: 'var(--border)',
                cursor: 'pointer',
              }}
              onClick={onResetFilters}
            >
              ✕ {zh ? '重置过滤' : 'Reset filter'}
            </button>
          )}

          <span style={{ color: 'var(--muted)', marginLeft: 'auto', fontSize: 12 }}>
            {groupBy === 'machine'
              ? zh
                ? `共 ${filteredMachineGroupsCount} 台主机 (${stats.total} 个服务实例)`
                : `${filteredMachineGroupsCount} machines (${stats.total} instances)`
              : zh
                ? `共 ${filteredDaemonRowsCount} 个服务实例`
                : `${filteredDaemonRowsCount} instances`}
          </span>
        </div>
      )}
    </>
  )
}
