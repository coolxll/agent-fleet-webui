import type React from 'react'
import type { HostSummary, InstallationDetail, MachineDetail } from '../../api'
import AgentIcon, { agentLabel } from '../../components/AgentIcon'
import AgentDetail from '../../components/AgentDetail'
import { UpgradeIcon, type UpgradeTarget } from '../../components/UpgradeModal'
import type { TranslationFn } from '../../i18n'
import { RuntimeDaemonsSummary } from '../DaemonsView'
import GettingStartedCard from './GettingStartedCard'
import {
  formatAgo,
  getHostLastSuccess,
  isLocalHost,
  type MachineInstallationRow,
} from './helpers'

type MachinesWorkbenchProps = {
  filteredHosts: HostSummary[]
  selectedHostId: string | null
  hostDetail: MachineDetail | null
  activeRuntimeKey: string
  activeInstId: string | null
  instDetail: InstallationDetail | null
  instLoading: boolean
  installedAgents: MachineInstallationRow[]
  uninstalledAgents: MachineInstallationRow[]
  hasNoRemoteHosts: boolean
  onboardingDismissed: boolean
  scanningFleet: boolean
  rescanningHost: string | null
  copiedHost: string | null
  refreshSignal?: number
  language: string
  t: TranslationFn
  isUpgrading: (installationId: string) => boolean
  onSelectHost: (id: string) => void
  onSelectRuntimeKey: (key: string) => void
  onSelectInstId: (id: string) => void
  onDismissOnboarding: () => void
  onOpenInventory: () => void
  onScanFleet: () => void
  onCopySsh: (e: React.MouseEvent, h: { id: string; name: string; hostname?: string | null }) => void
  onRescanHost: (e: React.MouseEvent, h: { id: string; runtimes?: { id: string }[] }) => void
  onTriggerMachineUpgradeAll: (hostId: string, hostName: string) => void
  onTriggerUpgrade: (installationId: string, target: UpgradeTarget) => void
  onOpenUpgradeModal: (target: UpgradeTarget) => void
  onOpenTasksDrawer: () => void
}

export default function MachinesWorkbench({
  filteredHosts,
  selectedHostId,
  hostDetail,
  activeRuntimeKey,
  activeInstId,
  instDetail,
  instLoading,
  installedAgents,
  uninstalledAgents,
  hasNoRemoteHosts,
  onboardingDismissed,
  scanningFleet,
  rescanningHost,
  copiedHost,
  refreshSignal,
  language,
  t,
  isUpgrading,
  onSelectHost,
  onSelectRuntimeKey,
  onSelectInstId,
  onDismissOnboarding,
  onOpenInventory,
  onScanFleet,
  onCopySsh,
  onRescanHost,
  onTriggerMachineUpgradeAll,
  onTriggerUpgrade,
  onOpenUpgradeModal,
  onOpenTasksDrawer,
}: MachinesWorkbenchProps) {
  return (
    <div className="workbench-layout">
      {/* Left Machine Sidebar */}
      <div className="workbench-sidebar" style={{ width: 280 }}>
        <div className="workbench-sidebar-header">
          <span style={{ fontWeight: 600, fontSize: 13, textTransform: 'uppercase', letterSpacing: 0.5, color: 'var(--muted)' }}>
            {language === 'zh' ? '机器列表' : 'MACHINES'}
          </span>
        </div>
        <div className="workbench-nav-list">
          {filteredHosts.map((h) => {
            const rts = h.runtimes || []
            const online = rts.some((r) => r.reachable === true)
            const offline = rts.length > 0 && rts.every((r) => r.reachable === false)
            const isSelected = selectedHostId === h.id
            const isLocal = isLocalHost(h)
            const hasBehind = rts.some((r) =>
              r.agent_details?.some((ad) => ad.version_state === 'behind')
            )
            const lastSuccess = getHostLastSuccess(h)
            const agentIds: string[] = Array.from(
              new Set(rts.flatMap((r) => r.agents || []))
            )

            return (
              <div
                key={h.id}
                className={'workbench-nav-item ' + (isSelected ? 'active' : '')}
                onClick={() => onSelectHost(h.id)}
                style={{ flexDirection: 'column', alignItems: 'stretch', gap: 6, padding: '10px 12px' }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                    <span className={'dot ' + (online ? 'on' : offline ? 'off' : 'unk')} />
                    <span className="mono bold" style={{ fontSize: 13.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {isLocal ? `★ ${h.name}` : h.name}
                    </span>
                    {isLocal && (
                      <span className="tag ok" style={{ fontSize: 9, padding: '0 4px' }}>
                        {language === 'zh' ? '本机' : 'local'}
                      </span>
                    )}
                  </div>
                  {hasBehind && (
                    <span className="tag warn" style={{ fontSize: 10, padding: '0 5px' }}>
                      ⬆️
                    </span>
                  )}
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 2 }}>
                  <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                    {agentIds.slice(0, 5).map((a) => (
                      <span key={a} style={{ display: 'inline-flex' }}>
                        <AgentIcon agent={a} size={15} />
                      </span>
                    ))}
                    {agentIds.length > 5 && (
                      <span className="muted small" style={{ fontSize: 11 }}>+{agentIds.length - 5}</span>
                    )}
                    {agentIds.length === 0 && (
                      <span className="muted small" style={{ fontSize: 11 }}>{t('machines.noAgents')}</span>
                    )}
                  </div>
                  {lastSuccess && (
                    <span className="muted small" style={{ fontSize: 11 }}>
                      {formatAgo(lastSuccess, t)}
                    </span>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Right Machine Control Plane */}
      <div className="workbench-content">
        {hasNoRemoteHosts && !onboardingDismissed && (
          <GettingStartedCard
            isBanner={true}
            onDismiss={onDismissOnboarding}
            onOpenInventory={onOpenInventory}
            onScanFleet={onScanFleet}
            scanningFleet={scanningFleet}
            t={t}
            language={language}
          />
        )}
        {!hostDetail ? (
          <div className="muted" style={{ padding: 24 }}>{t('common.loading')}</div>
        ) : (
          <div>
            {/* Machine Header */}
            <div className="panel" style={{ marginBottom: 14 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 16px' }}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span
                      className={
                        'dot ' +
                        (hostDetail.runtimes.some((r) => r.reachable === true)
                          ? 'on'
                          : hostDetail.runtimes.some((r) => r.reachable === false)
                            ? 'off'
                            : 'unk')
                      }
                    />
                    <span className="mono bold" style={{ fontSize: 18 }}>
                      {hostDetail.name}
                    </span>
                    {hostDetail.hostname && hostDetail.hostname !== hostDetail.name && (
                      <span className="muted small mono">({hostDetail.hostname})</span>
                    )}
                  </div>
                  <div className="muted small" style={{ marginTop: 4 }}>
                    {hostDetail.runtimes.map((r) => r.os_name || r.kind).filter(Boolean).join(' · ') || '—'}
                    {hostDetail.runtimes.some((r) => r.collect_user) && (
                      <span> · @{hostDetail.runtimes.map((r) => r.collect_user).filter(Boolean).join(', ')}</span>
                    )}
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <button
                    className="btn small"
                    onClick={(e) => onCopySsh(e, hostDetail)}
                  >
                    {copiedHost === hostDetail.id ? t('common.copied') : '📋 ' + t('machines.action.copySsh')}
                  </button>
                  <button
                    className="btn primary small"
                    onClick={(e) => onRescanHost(e, hostDetail)}
                    disabled={rescanningHost === hostDetail.id}
                  >
                    {rescanningHost === hostDetail.id ? '...' : `🔄 ${t('common.scan')}`}
                  </button>
                </div>
              </div>

              {/* Runtime Filter Pills if multiple runtimes (e.g. Native + WSL) */}
              {hostDetail.runtimes.length > 1 && (
                <div style={{ display: 'flex', gap: 6, padding: '0 16px 12px', alignItems: 'center' }}>
                  <span className="muted small">{language === 'zh' ? '环境:' : 'Runtime:'}</span>
                  <button
                    className={'btn small ' + (activeRuntimeKey === 'all' ? 'primary' : '')}
                    onClick={() => onSelectRuntimeKey('all')}
                    style={{ padding: '2px 8px', fontSize: 12 }}
                  >
                    {language === 'zh' ? '全部环境' : 'All Runtimes'}
                  </button>
                  {hostDetail.runtimes.map((r) => (
                    <button
                      key={r.id}
                      className={'btn small ' + (activeRuntimeKey === r.key ? 'primary' : '')}
                      onClick={() => onSelectRuntimeKey(r.key)}
                      style={{ padding: '2px 8px', fontSize: 12 }}
                    >
                      {r.key === 'native' ? t('machine.nativeEnvironment') : `WSL: ${r.key}`}
                      {r.reachable === false && <span style={{ color: 'var(--bad)', marginLeft: 4 }}>●</span>}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {(hostDetail.runtimes || [])
              .filter((rt) => activeRuntimeKey === 'all' || rt.key === activeRuntimeKey)
              .map((rt) => (
                <RuntimeDaemonsSummary key={rt.id} runtimeId={rt.id} refreshSignal={refreshSignal} />
              ))}

            {/* Horizontal Agent Switcher Strip */}
            <div style={{ marginBottom: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <span style={{ fontWeight: 600, fontSize: 13, textTransform: 'uppercase', color: 'var(--muted)', letterSpacing: 0.5 }}>
                  {language === 'zh' ? '已安装 AGENT (点击即刻切换下方配置)' : 'INSTALLED AGENTS'}
                </span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  {installedAgents.some((i) => i.version_state === 'behind') && hostDetail && (
                    <button
                      className="btn small"
                      onClick={() => onTriggerMachineUpgradeAll(selectedHostId!, hostDetail.name)}
                      style={{
                        borderColor: 'rgba(210, 153, 34, 0.5)',
                        color: '#e3b341',
                        padding: '2px 8px',
                        fontSize: 11.5,
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 4,
                      }}
                      title={language === 'zh' ? '一键更新此机器上的所有落后 Agent' : 'Upgrade all behind agents on this machine'}
                    >
                      <span>⚡</span>
                      <span>
                        {language === 'zh'
                          ? `一键更新本机 (${installedAgents.filter((i) => i.version_state === 'behind').length})`
                          : `Upgrade All Behind (${installedAgents.filter((i) => i.version_state === 'behind').length})`}
                      </span>
                    </button>
                  )}
                  <span className="small muted">
                    {installedAgents.length} {language === 'zh' ? '个已检出' : 'installed'}
                  </span>
                </div>
              </div>

              {installedAgents.length === 0 ? (
                <div className="panel" style={{ padding: 16, textAlign: 'center' }}>
                  <span className="muted small">{t('machine.noAgentsOnMachine')}</span>
                </div>
              ) : (
                <div className="agent-switcher-strip">
                  {installedAgents.map((i) => {
                    const isSelected = activeInstId === i.id
                    const isBehind = i.version_state === 'behind'
                    const cs = i.config_summary || { model: null }

                    return (
                      <div
                        key={i.id}
                        className={'agent-switcher-card ' + (isSelected ? 'active ' : '') + (isBehind ? 'behind' : '')}
                        onClick={() => onSelectInstId(i.id)}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <AgentIcon agent={i.agent} size={20} />
                            <span className="bold" style={{ fontSize: 13.5 }}>
                              {agentLabel(i.agent)}
                            </span>
                          </div>
                          {isBehind && (
                            <UpgradeIcon
                              size={13}
                              upgrading={isUpgrading(i.id)}
                              title={
                                isUpgrading(i.id)
                                  ? (language === 'zh' ? '正在后台升级中... (点击查看任务中心)' : 'Upgrading in background... (click to view tasks)')
                                  : (language === 'zh'
                                      ? `${t('version.behind', { version: i.latest_available || '' })} (点击直接升级，Alt+点击查看命令)`
                                      : `${t('version.behind', { version: i.latest_available || '' })} (Click to upgrade directly, Alt+click for manual command)`)
                              }
                              onClick={(e) => {
                                e.stopPropagation()
                                if (isUpgrading(i.id)) {
                                  onOpenTasksDrawer()
                                  return
                                }
                                const target: UpgradeTarget = {
                                  agent: i.agent,
                                  currentVersion: i.version,
                                  latestVersion: i.latest_available,
                                  host: hostDetail?.name,
                                  runtimeKey: i.runtimeKey,
                                  packageName: i.package,
                                  releaseUrl: i.release_url,
                                  installationId: i.id,
                                  runtimeId: i.runtimeId,
                                }
                                if (e.altKey || e.shiftKey) {
                                  onOpenUpgradeModal(target)
                                  return
                                }
                                onTriggerUpgrade(i.id, target)
                              }}
                            />
                          )}
                        </div>

                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 4 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                            <span className="mono bold" style={{ fontSize: 12 }}>
                              {i.version ? `v${i.version}` : '—'}
                            </span>
                            {i.channel && (
                              <span className="ts-tag" style={{ fontSize: 9, padding: '0 4px' }}>{i.channel}</span>
                            )}
                            {i.version_state === 'latest' && (
                              <span className="tag ok" style={{ fontSize: 9, padding: '0 4px' }}>{t('version.upToDate')}</span>
                            )}
                          </div>
                          {i.runtimeKey !== 'native' && (
                            <span className="ts-tag" style={{ fontSize: 10 }}>{i.runtimeKey}</span>
                          )}
                        </div>

                        <div className="mono small muted" style={{ marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: 11 }}>
                          {cs.model || <span style={{ opacity: 0.6 }}>{t('machine.noModelSet')}</span>}
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}

              {uninstalledAgents.length > 0 && (
                <div className="muted small" style={{ marginTop: 8, fontSize: 12 }}>
                  <span>+ {uninstalledAgents.length} {language === 'zh' ? '个未安装' : 'not installed'}: </span>
                  {uninstalledAgents.map((a) => agentLabel(a.agent)).join(', ')}
                </div>
              )}
            </div>

            {/* Active Agent Configuration Details (Inline Workbench Panel) */}
            {instLoading ? (
              <div className="panel" style={{ padding: 24, textAlign: 'center' }}>
                <span className="muted small">{t('common.loading')}</span>
              </div>
            ) : instDetail ? (
              <div>
                <AgentDetail
                  detail={instDetail}
                  machineName={`${hostDetail.name}${instDetail.runtime?.key && instDetail.runtime.key !== 'native' ? ` [${instDetail.runtime.key}]` : ''}`}
                />
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}
