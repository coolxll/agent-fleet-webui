import type React from 'react'
import type { AgentViewInstallation, AgentViewResponse } from '../../api'
import { UpgradeIcon, type UpgradeTarget } from '../../components/UpgradeModal'
import { useI18n } from '../../i18n'
import { buildUpgradeTarget, sortInstallationsByHost } from './helpers'

export function InstallationsTablePanel({
  data,
  selectedInsts,
  isUpgrading,
  onToggleSelectInst,
  onTriggerUpgrade,
  onTriggerBatchUpgrade,
  onOpenTasksDrawer,
  onOpenUpgradeModal,
  onOpenDetailDrawer,
}: {
  data: AgentViewResponse
  selectedInsts: string[]
  isUpgrading: (instId: string) => boolean
  onToggleSelectInst: (instId: string) => void
  onTriggerUpgrade: (instId: string, target: UpgradeTarget) => void
  onTriggerBatchUpgrade: (instIds: string[]) => void
  onOpenTasksDrawer: () => void
  onOpenUpgradeModal: (target: UpgradeTarget) => void
  onOpenDetailDrawer: (instId: string) => void
}) {
  const { t, language } = useI18n()
  const v = data.version
  const sortedInstallations = sortInstallationsByHost(data.installations)

  const handleUpgradeAction = (
    e: React.MouseEvent,
    inst: AgentViewInstallation,
    stopProp = false
  ) => {
    if (stopProp) e.stopPropagation()
    if (isUpgrading(inst.id)) {
      onOpenTasksDrawer()
      return
    }
    const target = buildUpgradeTarget(data, inst)
    if (e.altKey || e.shiftKey) {
      onOpenUpgradeModal(target)
      return
    }
    onTriggerUpgrade(inst.id, target)
  }

  return (
    <div className="panel">
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '10px 14px',
          borderBottom: '1px solid var(--border)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span
            style={{
              fontWeight: 600,
              fontSize: 13,
              textTransform: 'uppercase',
              color: 'var(--muted)',
              letterSpacing: 0.5,
            }}
          >
            {t('agents.tableTitle')}
          </span>
          {selectedInsts.length > 0 && (
            <button
              className="btn small primary"
              onClick={() => onTriggerBatchUpgrade(selectedInsts)}
              style={{
                fontSize: 11.5,
                padding: '2px 8px',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 4,
              }}
            >
              <span>⚡</span>
              <span>
                {language === 'zh'
                  ? `批量更新选中项 (${selectedInsts.length})`
                  : `Upgrade Selected (${selectedInsts.length})`}
              </span>
            </button>
          )}
          {(v?.behind ?? 0) > 1 && selectedInsts.length === 0 && (
            <button
              className="btn small"
              onClick={() => {
                const behindIds = data.installations
                  .filter((i) => i.version_state === 'behind')
                  .map((i) => i.id)
                onTriggerBatchUpgrade(behindIds)
              }}
              style={{
                borderColor: 'rgba(210, 153, 34, 0.45)',
                color: '#e3b341',
                fontSize: 11.5,
                padding: '2px 8px',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 4,
              }}
            >
              <span>⚡</span>
              <span>
                {language === 'zh'
                  ? `批量更新落后项 (${v?.behind ?? 0})`
                  : `Upgrade All Behind (${v?.behind ?? 0})`}
              </span>
            </button>
          )}
        </div>
        <span className="small muted">
          {language === 'zh'
            ? '勾选 2 台主机即可就地对比字段级配置差异'
            : 'Check 2 machines to view inline differences'}
        </span>
      </div>
      <div className="body" style={{ padding: 0 }}>
        <table className="ts-table">
          <thead>
            <tr>
              <th style={{ width: 44, textAlign: 'center' }}>
                {language === 'zh' ? '对比' : 'Diff'}
              </th>
              <th>{t('agents.thMachine')}</th>
              <th>{t('agents.thVersion')}</th>
              <th>{t('agents.thModel')}</th>
              <th>{t('agents.thProvider')}</th>
              <th style={{ textAlign: 'right' }}>{t('machines.thActions')}</th>
            </tr>
          </thead>
          <tbody>
            {sortedInstallations.map((i) => {
              const isChecked = selectedInsts.includes(i.id)
              const cs = i.config_summary || { model: null, provider: null, base_url: null }
              const isBehind = i.version_state === 'behind'
              const upgrading = isUpgrading(i.id)

              return (
                <tr
                  key={i.id}
                  style={{ background: isChecked ? 'rgba(76, 154, 255, 0.08)' : undefined }}
                >
                  <td style={{ textAlign: 'center', verticalAlign: 'middle' }}>
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() => onToggleSelectInst(i.id)}
                      title={language === 'zh' ? '选择加入对比' : 'Select for comparison'}
                      style={{ cursor: 'pointer' }}
                    />
                  </td>
                  <td>
                    <div className="mono bold" style={{ fontSize: 13.5 }}>
                      {i.host}
                      {i.runtime_key && i.runtime_key !== 'native' && (
                        <span className="ts-tag" style={{ marginLeft: 6 }}>
                          {i.runtime_key}
                        </span>
                      )}
                      {i.collect_user && <span className="muted small"> @{i.collect_user}</span>}
                    </div>
                    <div className="small muted" style={{ marginTop: 2 }}>
                      {i.os_name || i.kind} {i.arch ? `· ${i.arch}` : ''}
                    </div>
                  </td>
                  <td>
                    <div className="ts-version-line">
                      {isBehind && (
                        <UpgradeIcon
                          upgrading={upgrading}
                          title={
                            upgrading
                              ? language === 'zh'
                                ? '正在后台升级中... (点击查看任务中心)'
                                : 'Upgrading in background... (click to view tasks)'
                              : language === 'zh'
                                ? `${t('version.behind', { version: v?.latest_available || '' })} (点击直接升级，Alt+点击查看命令)`
                                : `${t('version.behind', { version: v?.latest_available || '' })} (Click to upgrade directly, Alt+click for manual command)`
                          }
                          onClick={(e) => handleUpgradeAction(e, i, true)}
                        />
                      )}
                      <span className="mono bold">{i.version ? `v${i.version}` : '—'}</span>
                      {i.channel && (
                        <span
                          className="ts-tag"
                          style={{ marginLeft: 6, fontSize: 10, padding: '0 5px' }}
                        >
                          {i.channel}
                        </span>
                      )}
                      {i.version_state === 'latest' && (
                        <span
                          className="tag ok"
                          style={{ marginLeft: 6, fontSize: 10, padding: '0 5px' }}
                        >
                          {t('version.upToDate')}
                        </span>
                      )}
                    </div>
                    <div className="small muted" style={{ marginTop: 2 }}>
                      {i.install_method || '—'}
                    </div>
                  </td>
                  <td className="mono small">{cs.model || <span className="muted">—</span>}</td>
                  <td className="small">
                    {cs.provider || '—'}
                    {cs.base_url ? (
                      <div
                        className="muted mono"
                        style={{
                          fontSize: 11,
                          maxWidth: 200,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {cs.base_url}
                      </div>
                    ) : null}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                      {isBehind && (
                        <button
                          className="btn small"
                          onClick={(e) => handleUpgradeAction(e, i)}
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 4,
                            borderColor: upgrading
                              ? 'rgba(76, 154, 255, 0.45)'
                              : 'rgba(210, 153, 34, 0.45)',
                            color: upgrading ? 'var(--accent)' : '#e3b341',
                          }}
                        >
                          <UpgradeIcon size={12} upgrading={upgrading} />
                          <span>
                            {upgrading
                              ? language === 'zh'
                                ? '更新中...'
                                : 'Updating...'
                              : language === 'zh'
                                ? '升级'
                                : 'Upgrade'}
                          </span>
                        </button>
                      )}
                      <button className="btn small" onClick={() => onOpenDetailDrawer(i.id)}>
                        {language === 'zh' ? '配置详情' : 'Detail'}
                      </button>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
