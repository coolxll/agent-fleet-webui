import type React from 'react'
import type { HostSummary } from '../../api'
import AgentIcon, { agentColor } from '../../components/AgentIcon'
import { UpgradeIcon, type UpgradeTarget } from '../../components/UpgradeModal'
import type { TranslationFn } from '../../i18n'
import GettingStartedCard from './GettingStartedCard'
import {
  formatAgo,
  getHostAgentDetails,
  getHostLastSuccess,
  getHostOsSummary,
  getHostUserSummary,
} from './helpers'

type MachinesTableProps = {
  filteredHosts: HostSummary[]
  hasNoRemoteHosts: boolean
  onboardingDismissed: boolean
  scanningFleet: boolean
  rescanningHost: string | null
  copiedHost: string | null
  language: string
  t: TranslationFn
  isUpgrading: (installationId: string) => boolean
  onDismissOnboarding: () => void
  onOpenInventory: () => void
  onScanFleet: () => void
  onOpenInWorkbench: (hostId: string) => void
  onCopySsh: (e: React.MouseEvent, h: { id: string; name: string; hostname?: string | null }) => void
  onRescanHost: (e: React.MouseEvent, h: { id: string; runtimes?: { id: string }[] }) => void
  onTriggerMachineUpgradeAll: (hostId: string, hostName: string) => void
  onTriggerUpgrade: (installationId: string, target: UpgradeTarget) => void
  onOpenUpgradeModal: (target: UpgradeTarget) => void
  onOpenTasksDrawer: () => void
}

export default function MachinesTable({
  filteredHosts,
  hasNoRemoteHosts,
  onboardingDismissed,
  scanningFleet,
  rescanningHost,
  copiedHost,
  language,
  t,
  isUpgrading,
  onDismissOnboarding,
  onOpenInventory,
  onScanFleet,
  onOpenInWorkbench,
  onCopySsh,
  onRescanHost,
  onTriggerMachineUpgradeAll,
  onTriggerUpgrade,
  onOpenUpgradeModal,
  onOpenTasksDrawer,
}: MachinesTableProps) {
  return (
    <div>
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
      <div className="panel" style={{ overflow: 'hidden' }}>
        <div className="body" style={{ padding: 0 }}>
          <table className="ts-table">
            <thead>
              <tr>
                <th style={{ minWidth: 200 }}>{t('machines.thMachine')}</th>
                <th style={{ minWidth: 160 }}>{t('machines.thAddresses')}</th>
                <th style={{ minWidth: 280 }}>{t('machines.thVersion')}</th>
                <th style={{ textAlign: 'right', minWidth: 120 }}>{t('machines.thActions')}</th>
              </tr>
            </thead>
            <tbody>
              {filteredHosts.map((h) => {
                const rts = h.runtimes || []
                const online = rts.some((r) => r.reachable === true)
                const offline = rts.length > 0 && rts.every((r) => r.reachable === false)
                const agentDetails = getHostAgentDetails(h)
                const allAgentIds: string[] = Array.from(
                  new Set(rts.flatMap((r) => r.agents || []))
                )
                const osStrings = getHostOsSummary(h)
                const userString = getHostUserSummary(h)
                const lastSuccess = getHostLastSuccess(h)

                return (
                  <tr key={h.id}>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span className={'dot ' + (online ? 'on' : offline ? 'off' : 'unk')} />
                        <span
                          className="ts-machine-name"
                          onClick={() => onOpenInWorkbench(h.id)}
                          title={h.name}
                        >
                          {h.name}
                        </span>
                      </div>
                      <div className="ts-tag-row">
                        {userString && <span className="ts-tag">@{userString}</span>}
                        {rts.some((r) => r.transport === 'ssh') && (
                          <span className="ts-tag blue">SSH</span>
                        )}
                        {rts.some((r) => r.wsl_distro) && (
                          <span className="ts-tag">WSL</span>
                        )}
                        {lastSuccess && (
                          <span className="muted small" style={{ fontSize: 11 }}>
                            {formatAgo(lastSuccess, t)}
                          </span>
                        )}
                        {!h.enabled && <span className="tag unknown">{t('common.excluded')}</span>}
                      </div>
                    </td>

                    <td>
                      <div className="mono small" style={{ color: 'var(--text)' }}>
                        {h.hostname || h.name}
                      </div>
                      <div className="muted small" style={{ marginTop: 4 }}>
                        {rts.map((r) => r.ssh_target || r.key).filter(Boolean).join(', ')}
                      </div>
                    </td>

                    <td>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, alignItems: 'center' }}>
                        {agentDetails.length > 0 ? (
                          agentDetails.map((ad) => {
                            const isBehind = ad.version_state === 'behind'
                            const upgradingThis = Boolean(ad.instId && isUpgrading(ad.instId))
                            return (
                              <div
                                key={ad.agent}
                                className={'ts-agent-item ' + (isBehind ? 'behind' : '')}
                              >
                                <AgentIcon agent={ad.agent} size={15} />
                                <span className="mono small" style={{ fontSize: 11.5 }}>
                                  {ad.version ? `v${ad.version}` : '—'}
                                </span>
                                {ad.channel && (
                                  <span className="ts-tag" style={{ fontSize: 9, padding: '0 3px' }}>{ad.channel}</span>
                                )}
                                {isBehind && (
                                  <UpgradeIcon
                                    size={12}
                                    upgrading={upgradingThis}
                                    title={
                                      upgradingThis
                                        ? (language === 'zh' ? '正在后台升级中... (点击查看任务中心)' : 'Upgrading in background... (click to view tasks)')
                                        : (language === 'zh'
                                            ? `${t('version.behind', { version: ad.latest_available || '' })} (点击直接升级，Alt+点击查看命令)`
                                            : `${t('version.behind', { version: ad.latest_available || '' })} (Click to upgrade directly, Alt+click for manual command)`)
                                    }
                                    onClick={(e) => {
                                      e.stopPropagation()
                                      if (upgradingThis) {
                                        onOpenTasksDrawer()
                                        return
                                      }
                                      const target: UpgradeTarget = {
                                        agent: ad.agent,
                                        currentVersion: ad.version,
                                        latestVersion: ad.latest_available,
                                        host: ad.host,
                                        runtimeKey: ad.rtKey,
                                        osName: ad.osName,
                                        packageName: ad.package,
                                        releaseUrl: ad.release_url,
                                        installationId: ad.instId,
                                        runtimeId: ad.rtId,
                                      }
                                      if (e.altKey || e.shiftKey) {
                                        onOpenUpgradeModal(target)
                                        return
                                      }
                                      if (ad.instId) {
                                        onTriggerUpgrade(ad.instId, target)
                                      }
                                    }}
                                  />
                                )}
                              </div>
                            )
                          })
                        ) : allAgentIds.length > 0 ? (
                          allAgentIds.map((a: string) => (
                            <span
                              key={a}
                              className="machine-agent-dot"
                              style={{ color: agentColor(a) }}
                              title={a}
                            >
                              <AgentIcon agent={a} size={18} />
                            </span>
                          ))
                        ) : (
                          <span className="muted small">{t('machines.noAgents')}</span>
                        )}
                      </div>
                      <div className="ts-os-line">{osStrings || '—'}</div>
                    </td>

                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                        {agentDetails.some((ad) => ad.version_state === 'behind') && (
                          <button
                            className="btn small"
                            onClick={() => onTriggerMachineUpgradeAll(h.id, h.name)}
                            style={{ borderColor: 'rgba(210, 153, 34, 0.45)', color: '#e3b341', display: 'inline-flex', alignItems: 'center', gap: 3 }}
                            title={language === 'zh' ? '一键更新此机器上的所有落后 Agent' : 'Upgrade all behind on this machine'}
                          >
                            <span>⚡</span>
                            <span>{language === 'zh' ? '一键更新' : 'Upgrade All'}</span>
                          </button>
                        )}
                        <button
                          className="btn small"
                          onClick={(e) => onRescanHost(e, h)}
                          disabled={rescanningHost === h.id}
                          title={t('machines.action.rescan')}
                        >
                          {rescanningHost === h.id ? '...' : t('common.scan')}
                        </button>
                        <button
                          className="btn small"
                          onClick={(e) => onCopySsh(e, h)}
                          title={t('machines.action.copySsh')}
                        >
                          {copiedHost === h.id ? t('common.copied') : 'SSH'}
                        </button>
                        <button
                          className="btn small"
                          onClick={() => onOpenInWorkbench(h.id)}
                          title={language === 'zh' ? '在工作台中打开' : 'Open in Workbench'}
                        >
                          ➔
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
    </div>
  )
}
