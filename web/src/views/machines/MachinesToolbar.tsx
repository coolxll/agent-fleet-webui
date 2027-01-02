import type { MachineFilterMode } from './helpers'

type MachinesToolbarProps = {
  language: string
  viewMode: 'workbench' | 'table'
  hostsCount: number
  totalBehindCount: number
  search: string
  filterMode: MachineFilterMode
  onLayoutChange: (mode: 'workbench' | 'table') => void
  onUpgradeFleetAll: () => void
  onSearchChange: (val: string) => void
  onFilterModeChange: (mode: MachineFilterMode) => void
  onOpenInventory: () => void
}

export default function MachinesToolbar({
  language,
  viewMode,
  hostsCount,
  totalBehindCount,
  search,
  filterMode,
  onLayoutChange,
  onUpgradeFleetAll,
  onSearchChange,
  onFilterModeChange,
  onOpenInventory,
}: MachinesToolbarProps) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <div className="view-switch">
          <button
            type="button"
            className={viewMode === 'workbench' ? 'active' : ''}
            onClick={() => onLayoutChange('workbench')}
          >
            ⊞ {language === 'zh' ? '工作台模式' : 'Workbench'}
          </button>
          <button
            type="button"
            className={viewMode === 'table' ? 'active' : ''}
            onClick={() => onLayoutChange('table')}
          >
            ☰ {language === 'zh' ? '全宽总览表' : 'Full Table'}
          </button>
        </div>
        <span className="muted small">
          {hostsCount} {hostsCount === 1 ? 'machine' : 'machines'}
        </span>
      </div>

      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        {totalBehindCount > 0 && (
          <button
            className="btn small"
            onClick={onUpgradeFleetAll}
            style={{
              borderColor: 'rgba(210, 153, 34, 0.5)',
              color: '#e3b341',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
            }}
            title={language === 'zh' ? '一键更新全机队所有落后的 Agent' : 'Upgrade all outdated agents across fleet'}
          >
            <span>⚡</span>
            <span>
              {language === 'zh'
                ? `一键更新全机队 (${totalBehindCount})`
                : `Upgrade All Fleet (${totalBehindCount})`}
            </span>
          </button>
        )}

        <input
          type="text"
          placeholder={language === 'zh' ? '搜索机器...' : 'Filter machines...'}
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          style={{ width: 160 }}
        />
        <div className="view-switch">
          <button
            className={filterMode === 'all' ? 'active' : ''}
            onClick={() => onFilterModeChange('all')}
          >
            {language === 'zh' ? '全部' : 'All'}
          </button>
          <button
            className={filterMode === 'online' ? 'active' : ''}
            onClick={() => onFilterModeChange('online')}
          >
            {language === 'zh' ? '在线' : 'Online'}
          </button>
          <button
            className={filterMode === 'behind' ? 'active' : ''}
            onClick={() => onFilterModeChange('behind')}
          >
            {language === 'zh' ? '待升级' : 'Behind'}
          </button>
        </div>

        <button
          type="button"
          className="btn small"
          onClick={onOpenInventory}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
          title={language === 'zh' ? '管理或编辑集群 inventory.yaml' : 'Manage or edit fleet inventory.yaml'}
        >
          <span>⚙️</span>
          <span>{language === 'zh' ? '配置 Inventory' : 'Inventory'}</span>
        </button>
      </div>
    </div>
  )
}
