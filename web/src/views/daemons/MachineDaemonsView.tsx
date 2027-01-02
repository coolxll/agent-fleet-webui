import React from 'react'
import { UpgradeIcon, type UpgradeTarget } from '../../components/UpgradeModal'
import { getDaemonStatusLabel } from './helpers'
import type { MachineDaemonGroup } from './types'

type MachineDaemonsViewProps = {
  viewMode: 'table' | 'cards'
  groups: MachineDaemonGroup[]
  expandedKeys: Set<string>
  busy: string | null
  loading: boolean
  zh: boolean
  onToggleExpand: (key: string) => void
  onRefreshMachine: (runtimeId: string) => void
  onRefreshOne: (service: 'paseo' | 'herdr', runtimeId: string) => void
  onSelectUpgrade: (target: UpgradeTarget) => void
}

export default function MachineDaemonsView({
  viewMode,
  groups,
  expandedKeys,
  busy,
  loading,
  zh,
  onToggleExpand,
  onRefreshMachine,
  onRefreshOne,
  onSelectUpgrade,
}: MachineDaemonsViewProps) {
  const label = (status: string) => getDaemonStatusLabel(status, zh)

  if (viewMode === 'table') {
    return (
      <div className="daemons-table-container">
        <table className="daemons-table">
          <thead>
            <tr>
              <th>{zh ? '主机 (Machine)' : 'Machine / Host'}</th>
              <th>{zh ? 'Herdr 守护服务' : 'Herdr Daemon'}</th>
              <th>{zh ? 'Paseo 守护服务' : 'Paseo Daemon'}</th>
              <th>{zh ? '活跃会话 / 拓扑' : 'Active Topology'}</th>
              <th style={{ textAlign: 'right' }}>{zh ? '操作' : 'Actions'}</th>
            </tr>
          </thead>
          <tbody>
            {groups.map((m) => {
              const isExpanded = expandedKeys.has(m.key)
              const isBusy = busy === `machine:${m.runtime_id}`
              const herdrSessCount = m.herdr?.sessions?.length || 0
              const paseoSessCount = m.paseo?.sessions?.length || 0
              const totalSessions = herdrSessCount + paseoSessCount
              const herdrWsCount = m.herdr?.workspaces?.length || 0

              return (
                <React.Fragment key={m.key}>
                  <tr className={'daemon-row' + (isExpanded ? ' expanded' : '')}>
                    {/* Machine Name */}
                    <td>
                      <strong>{m.host}</strong>
                      <div className="muted small">
                        {m.runtime_key !== 'native' ? m.runtime_key : m.isWin ? 'Windows' : 'POSIX'}
                      </div>
                    </td>

                    {/* Herdr Column */}
                    <td>
                      {m.herdr ? (
                        <div className="machine-daemon-cell">
                          <div className="machine-daemon-header">
                            <img src="/icons/herdr.svg" width={16} height={16} alt="Herdr" style={{ borderRadius: 3 }} />
                            <span
                              className={
                                'tag ' +
                                (m.herdr.status === 'running'
                                  ? 'ok'
                                  : m.herdr.status === 'unknown'
                                    ? 'unknown'
                                    : 'warn')
                              }
                            >
                              {label(m.herdr.status)}
                            </span>
                            {m.herdr.version && <span className="mono small">v{m.herdr.version}</span>}
                            {m.herdr.upgrade_available && m.herdr.latest_version && (
                              <span
                                className="tag warn"
                                style={{ cursor: 'pointer', padding: '1px 5px', fontSize: 10, display: 'inline-flex', alignItems: 'center', gap: 2 }}
                                title={zh ? `升级到 v${m.herdr.latest_version}` : `Upgrade to v${m.herdr.latest_version}`}
                                onClick={() =>
                                  onSelectUpgrade({
                                    agent: 'herdr',
                                    currentVersion: m.herdr?.version,
                                    latestVersion: m.herdr?.latest_version,
                                    host: m.host,
                                    runtimeKey: m.runtime_key,
                                    packageName: m.herdr?.package,
                                    releaseUrl: m.herdr?.release_url,
                                    runtimeId: m.runtime_id,
                                  })
                                }
                              >
                                <UpgradeIcon size={10} />
                                ↑ v{m.herdr.latest_version}
                              </span>
                            )}
                          </div>
                          {m.herdr.connection.socket && (
                            <div className="machine-daemon-endpoint" title={m.herdr.connection.socket}>
                              {m.herdr.connection.socket.length > 28
                                ? '…' + m.herdr.connection.socket.slice(-24)
                                : m.herdr.connection.socket}
                            </div>
                          )}
                        </div>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>

                    {/* Paseo Column */}
                    <td>
                      {m.paseo ? (
                        <div className="machine-daemon-cell">
                          <div className="machine-daemon-header">
                            <img src="/icons/paseo.svg" width={16} height={16} alt="Paseo" style={{ borderRadius: 3 }} />
                            <span
                              className={
                                'tag ' +
                                (m.paseo.status === 'running'
                                  ? 'ok'
                                  : m.paseo.status === 'unknown'
                                    ? 'unknown'
                                    : 'warn')
                              }
                            >
                              {label(m.paseo.status)}
                            </span>
                            {m.paseo.version && <span className="mono small">v{m.paseo.version}</span>}
                            {m.paseo.upgrade_available && m.paseo.latest_version && (
                              <span
                                className="tag warn"
                                style={{ cursor: 'pointer', padding: '1px 5px', fontSize: 10, display: 'inline-flex', alignItems: 'center', gap: 2 }}
                                title={zh ? `升级到 v${m.paseo.latest_version}` : `Upgrade to v${m.paseo.latest_version}`}
                                onClick={() =>
                                  onSelectUpgrade({
                                    agent: 'paseo',
                                    currentVersion: m.paseo?.version,
                                    latestVersion: m.paseo?.latest_version,
                                    host: m.host,
                                    runtimeKey: m.runtime_key,
                                    packageName: m.paseo?.package,
                                    releaseUrl: m.paseo?.release_url,
                                    runtimeId: m.runtime_id,
                                  })
                                }
                              >
                                <UpgradeIcon size={10} />
                                ↑ v{m.paseo.latest_version}
                              </span>
                            )}
                          </div>
                          {m.paseo.connection.endpoint && (
                            <div className="machine-daemon-endpoint">{m.paseo.connection.endpoint}</div>
                          )}
                        </div>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>

                    {/* Workspaces & Sessions */}
                    <td>
                      <button
                        className="btn small"
                        onClick={() => onToggleExpand(m.key)}
                        style={{
                          padding: '3px 8px',
                          fontSize: 11,
                          background: isExpanded ? 'rgba(255,255,255,0.1)' : undefined,
                        }}
                      >
                        {herdrWsCount > 0 ? `${herdrWsCount} ${zh ? '工作区' : 'ws'} · ` : ''}
                        {totalSessions} {zh ? '会话' : 'sessions'}
                        <span style={{ marginLeft: 4 }}>{isExpanded ? '▲' : '▼'}</span>
                      </button>
                    </td>

                    {/* Machine Actions */}
                    <td style={{ textAlign: 'right' }}>
                      <button
                        className="btn small"
                        disabled={!!busy}
                        onClick={() => onRefreshMachine(m.runtime_id)}
                        title={zh ? '刷新当前机器的所有守护进程' : 'Refresh all daemons on this machine'}
                      >
                        {isBusy ? '…' : zh ? '整机刷新' : 'Refresh'}
                      </button>
                    </td>
                  </tr>

                  {/* Expandable row showing machine's detailed topology */}
                  {isExpanded && (
                    <tr className="daemon-expand-row">
                      <td colSpan={5}>
                        <div className="daemon-expand-content">
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 16 }}>
                            {/* Herdr detail */}
                            <div>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
                                <img src="/icons/herdr.svg" width={16} height={16} alt="Herdr" />
                                <strong>Herdr</strong>
                                <span className="muted small">({m.herdr?.status || 'not installed'})</span>
                                {m.herdr && (
                                  <button
                                    className="btn small"
                                    style={{ marginLeft: 'auto', padding: '1px 6px', fontSize: 10 }}
                                    onClick={() => onRefreshOne('herdr', m.runtime_id)}
                                  >
                                    {busy === `herdr:${m.runtime_id}` ? '…' : zh ? '刷新' : 'Refresh'}
                                  </button>
                                )}
                              </div>
                              {m.herdr?.workspaces && m.herdr.workspaces.length > 0 && (
                                <div style={{ marginBottom: 6 }}>
                                  <div className="daemon-workspaces">
                                    {m.herdr.workspaces.map((ws, wsIdx) => (
                                      <span className="daemon-workspace-tag" key={ws.workspace_id || wsIdx}>
                                        🏷️ {ws.label || ws.workspace_id} ({ws.pane_count}p)
                                      </span>
                                    ))}
                                  </div>
                                </div>
                              )}
                              {m.herdr?.sessions?.map((s) => (
                                <div className="daemon-session-item" key={s.external_id}>
                                  <div className="daemon-session-title">
                                    <span>{s.title || s.external_id}</span>
                                    <span className={'tag ' + (s.status === 'working' ? 'ok' : 'unknown')}>{s.status}</span>
                                  </div>
                                  <div className="muted small">{s.provider_label} · <span className="mono">{s.external_id}</span></div>
                                </div>
                              ))}
                              {(!m.herdr?.sessions || m.herdr.sessions.length === 0) && (
                                <div className="muted small">{zh ? '暂无活跃 Herdr Panes' : 'No active panes'}</div>
                              )}
                            </div>

                            {/* Paseo detail */}
                            <div>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
                                <img src="/icons/paseo.svg" width={16} height={16} alt="Paseo" />
                                <strong>Paseo</strong>
                                <span className="muted small">({m.paseo?.status || 'not installed'})</span>
                                {m.paseo && (
                                  <button
                                    className="btn small"
                                    style={{ marginLeft: 'auto', padding: '1px 6px', fontSize: 10 }}
                                    onClick={() => onRefreshOne('paseo', m.runtime_id)}
                                  >
                                    {busy === `paseo:${m.runtime_id}` ? '…' : zh ? '刷新' : 'Refresh'}
                                  </button>
                                )}
                              </div>
                              {m.paseo?.sessions?.map((s) => (
                                <div className="daemon-session-item" key={s.external_id}>
                                  <div className="daemon-session-title">
                                    <span>{s.title || s.external_id}</span>
                                    <span className="tag unknown">{s.status}</span>
                                  </div>
                                  <div className="muted small">{s.provider_label} · <span className="mono">{s.external_id}</span></div>
                                </div>
                              ))}
                              {(!m.paseo?.sessions || m.paseo.sessions.length === 0) && (
                                <div className="muted small">{zh ? '暂无托管 Paseo 会话' : 'No managed sessions'}</div>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              )
            })}
            {groups.length === 0 && !loading && (
              <tr>
                <td colSpan={5} style={{ textAlign: 'center', padding: '24px 0', color: 'var(--muted)' }}>
                  {zh ? '未找到符合条件的主机' : 'No machines found matching query'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    )
  }

  /* Card view for By Machine */
  return (
    <div className="daemons-grid">
      {groups.map((m) => {
        const isExpanded = expandedKeys.has(m.key)
        const isBusy = busy === `machine:${m.runtime_id}`
        return (
          <article className="daemon-card" key={m.key}>
            <div className="daemon-card-head">
              <div>
                <strong>{m.host}</strong>
                <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                  {m.runtime_key !== 'native' ? m.runtime_key : m.isWin ? 'Windows' : 'POSIX'}
                </span>
              </div>
              <button
                className="btn small"
                disabled={!!busy}
                onClick={() => onRefreshMachine(m.runtime_id)}
              >
                {isBusy ? '…' : zh ? '整机刷新' : 'Refresh'}
              </button>
            </div>

            <div className="machine-daemon-grid-2">
              {/* Herdr Box */}
              <div style={{ background: 'rgba(255,255,255,0.02)', padding: 10, borderRadius: 8, border: '1px solid var(--border)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                  <img src="/icons/herdr.svg" width={16} height={16} alt="Herdr" />
                  <strong>Herdr</strong>
                </div>
                {m.herdr ? (
                  <>
                    <div className="daemon-badges">
                      <span className={'tag ' + (m.herdr.status === 'running' ? 'ok' : 'warn')}>
                        {label(m.herdr.status)}
                      </span>
                      {m.herdr.version && <span className="mono small">v{m.herdr.version}</span>}
                      {m.herdr.upgrade_available && m.herdr.latest_version && (
                        <span
                          className="tag warn"
                          style={{ cursor: 'pointer', padding: '1px 4px', fontSize: 10 }}
                          onClick={() =>
                            onSelectUpgrade({
                              agent: 'herdr',
                              currentVersion: m.herdr?.version,
                              latestVersion: m.herdr?.latest_version,
                              host: m.host,
                              runtimeKey: m.runtime_key,
                              packageName: m.herdr?.package,
                              releaseUrl: m.herdr?.release_url,
                              runtimeId: m.runtime_id,
                            })
                          }
                        >
                          ↑ v{m.herdr.latest_version}
                        </span>
                      )}
                    </div>
                    <div className="mono small muted" style={{ marginTop: 4, overflowWrap: 'anywhere' }}>
                      {m.herdr.connection.socket || '—'}
                    </div>
                  </>
                ) : (
                  <div className="muted small">{zh ? '未部署' : 'Not deployed'}</div>
                )}
              </div>

              {/* Paseo Box */}
              <div style={{ background: 'rgba(255,255,255,0.02)', padding: 10, borderRadius: 8, border: '1px solid var(--border)' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                  <img src="/icons/paseo.svg" width={16} height={16} alt="Paseo" />
                  <strong>Paseo</strong>
                </div>
                {m.paseo ? (
                  <>
                    <div className="daemon-badges">
                      <span className={'tag ' + (m.paseo.status === 'running' ? 'ok' : 'warn')}>
                        {label(m.paseo.status)}
                      </span>
                      {m.paseo.version && <span className="mono small">v{m.paseo.version}</span>}
                      {m.paseo.upgrade_available && m.paseo.latest_version && (
                        <span
                          className="tag warn"
                          style={{ cursor: 'pointer', padding: '1px 4px', fontSize: 10 }}
                          onClick={() =>
                            onSelectUpgrade({
                              agent: 'paseo',
                              currentVersion: m.paseo?.version,
                              latestVersion: m.paseo?.latest_version,
                              host: m.host,
                              runtimeKey: m.runtime_key,
                              packageName: m.paseo?.package,
                              releaseUrl: m.paseo?.release_url,
                              runtimeId: m.runtime_id,
                            })
                          }
                        >
                          ↑ v{m.paseo.latest_version}
                        </span>
                      )}
                    </div>
                    <div className="mono small muted" style={{ marginTop: 4, overflowWrap: 'anywhere' }}>
                      {m.paseo.connection.endpoint || '—'}
                    </div>
                  </>
                ) : (
                  <div className="muted small">{zh ? '未部署' : 'Not deployed'}</div>
                )}
              </div>
            </div>

            <button
              className="btn small"
              style={{ marginTop: 6 }}
              onClick={() => onToggleExpand(m.key)}
              aria-expanded={isExpanded}
            >
              {zh ? '展开活跃拓扑与会话' : 'Expand Sessions'}
            </button>

            {isExpanded && (
              <div className="daemon-sessions-box">
                {m.herdr?.workspaces && m.herdr.workspaces.length > 0 && (
                  <div style={{ marginBottom: 8 }}>
                    <div className="muted small" style={{ marginBottom: 4 }}>Herdr Workspaces:</div>
                    <div className="daemon-workspaces">
                      {m.herdr.workspaces.map((ws, wsIdx) => (
                        <span className="daemon-workspace-tag" key={ws.workspace_id || wsIdx}>
                          🏷️ {ws.label || ws.workspace_id} ({ws.pane_count}p)
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                <div className="muted small" style={{ marginBottom: 4 }}>Active Sessions:</div>
                {[...(m.herdr?.sessions || []), ...(m.paseo?.sessions || [])].map((s, idx) => (
                  <div className="daemon-session-item" key={s.external_id || idx}>
                    <div className="daemon-session-title">
                      <strong>{s.title || s.external_id}</strong>
                      <span className="tag unknown">{s.status}</span>
                    </div>
                    <div className="muted small">{s.provider_label} · <span className="mono">{s.external_id}</span></div>
                  </div>
                ))}
              </div>
            )}
          </article>
        )
      })}
    </div>
  )
}
