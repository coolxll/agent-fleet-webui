import React from 'react'
import { UpgradeIcon, type UpgradeTarget } from '../../components/UpgradeModal'
import { formatDaemonDate, getDaemonStatusLabel } from './helpers'
import type { UnifiedDaemonRow } from './types'

type DaemonRowsViewProps = {
  viewMode: 'table' | 'cards'
  rows: UnifiedDaemonRow[]
  expandedKeys: Set<string>
  busy: string | null
  loading: boolean
  zh: boolean
  onToggleExpand: (key: string) => void
  onRefreshOne: (service: 'paseo' | 'herdr', runtimeId: string) => void
  onSelectUpgrade: (target: UpgradeTarget) => void
}

export default function DaemonRowsView({
  viewMode,
  rows,
  expandedKeys,
  busy,
  loading,
  zh,
  onToggleExpand,
  onRefreshOne,
  onSelectUpgrade,
}: DaemonRowsViewProps) {
  const label = (status: string) => getDaemonStatusLabel(status, zh)

  if (viewMode === 'table') {
    return (
      <div className="daemons-table-container">
        <table className="daemons-table">
          <thead>
            <tr>
              <th>{zh ? '主机与环境' : 'Host & Runtime'}</th>
              <th>{zh ? '服务' : 'Service'}</th>
              <th>{zh ? '运行状态' : 'Status'}</th>
              <th>{zh ? '监听端点 / Socket' : 'Endpoint / Socket'}</th>
              <th>{zh ? '版本' : 'Version'}</th>
              <th>{zh ? '会话与工作区' : 'Workspaces & Sessions'}</th>
              <th style={{ textAlign: 'right' }}>{zh ? '操作' : 'Actions'}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item) => {
              const isExpanded = expandedKeys.has(item.key)
              const isBusy = busy === item.key
              const sessionCount = item.sessions.length
              const wsCount = item.workspaces.length
              return (
                <React.Fragment key={item.key}>
                  <tr className={'daemon-row' + (isExpanded ? ' expanded' : '')}>
                    <td>
                      <strong>{item.host}</strong>
                      <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                        {item.runtime_key}
                      </span>
                    </td>

                    <td>
                      <div className="daemon-service-identity">
                        {item.service === 'paseo' ? (
                          <img
                            src="/icons/paseo.svg"
                            width={18}
                            height={18}
                            alt="Paseo"
                            style={{ verticalAlign: 'middle', borderRadius: 3 }}
                          />
                        ) : (
                          <img
                            src="/icons/herdr.svg"
                            width={18}
                            height={18}
                            alt="Herdr"
                            style={{ verticalAlign: 'middle', borderRadius: 3 }}
                          />
                        )}
                        <strong>{item.serviceLabel}</strong>
                      </div>
                    </td>

                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span
                          className={
                            'tag ' +
                            (item.status === 'running'
                              ? 'ok'
                              : item.status === 'unknown'
                                ? 'unknown'
                                : 'warn')
                          }
                        >
                          {label(item.status)}
                        </span>
                        {item.stale && <span className="tag unknown">{zh ? '待确认' : 'Stale'}</span>}
                      </div>
                      {item.error && (
                        <div className="daemon-error small" style={{ marginTop: 2 }}>
                          {zh ? label(item.error_code || item.status) : item.error}
                        </div>
                      )}
                    </td>

                    <td className="mono small">
                      {item.endpoint ? (
                        <span title={item.endpoint}>
                          {item.endpoint.length > 36
                            ? '…' + item.endpoint.slice(-32)
                            : item.endpoint}
                        </span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>

                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span className="mono small">{item.version ? `v${item.version}` : '—'}</span>
                        {item.upgrade_available && item.latest_version && (
                          <span
                            className="tag warn"
                            style={{
                              cursor: 'pointer',
                              padding: '1px 5px',
                              fontSize: 10,
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: 3,
                            }}
                            title={
                              zh
                                ? `发现新版本 v${item.latest_version}，点击查看升级命令`
                                : `Update available: v${item.latest_version}. Click to upgrade.`
                            }
                            onClick={() =>
                              onSelectUpgrade({
                                agent: item.service,
                                currentVersion: item.version,
                                latestVersion: item.latest_version,
                                host: item.host,
                                runtimeKey: item.runtime_key,
                                packageName: item.package,
                                releaseUrl: item.release_url,
                                runtimeId: item.runtime_id,
                              })
                            }
                          >
                            <UpgradeIcon size={10} />
                            ↑ v{item.latest_version}
                          </span>
                        )}
                      </div>
                    </td>

                    <td>
                      <button
                        className="btn small"
                        onClick={() => onToggleExpand(item.key)}
                        style={{
                          padding: '3px 8px',
                          fontSize: 11,
                          background: isExpanded ? 'rgba(255,255,255,0.1)' : undefined,
                        }}
                      >
                        {item.service === 'herdr'
                          ? `${wsCount} ${zh ? '工作区' : 'ws'} · ${sessionCount} ${zh ? 'Panes' : 'panes'}`
                          : `${sessionCount} ${zh ? '托管会话' : 'sessions'}`}
                        <span style={{ marginLeft: 4 }}>{isExpanded ? '▲' : '▼'}</span>
                      </button>
                    </td>

                    <td style={{ textAlign: 'right' }}>
                      <button
                        className="btn small"
                        disabled={!!busy || !item.enabled}
                        onClick={() => onRefreshOne(item.service, item.runtime_id)}
                      >
                        {isBusy ? '…' : zh ? '刷新' : 'Refresh'}
                      </button>
                    </td>
                  </tr>

                  {/* Expandable Detail Row */}
                  {isExpanded && (
                    <tr className="daemon-expand-row">
                      <td colSpan={7}>
                        <div className="daemon-expand-content">
                          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8, fontSize: 12 }}>
                            <span className="muted">
                              {zh ? '最近成功' : 'Last success'}: {formatDaemonDate(item.last_success_at)} · {zh ? '检查时间' : 'Checked'}: {formatDaemonDate(item.checked_at)}
                            </span>
                            <span className="muted small">
                              {item.service === 'herdr' ? 'Source: Herdr MUX' : 'Source: Paseo CLI'}
                            </span>
                          </div>

                          {item.workspaces.length > 0 && (
                            <div style={{ marginBottom: 10 }}>
                              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4, color: 'var(--muted)' }}>
                                {zh ? '活跃工作区 (Workspaces)' : 'Active Workspaces'}:
                              </div>
                              <div className="daemon-workspaces">
                                {item.workspaces.map((ws, wsIdx) => (
                                  <span className="daemon-workspace-tag" key={ws.workspace_id || wsIdx}>
                                    🏷️ <strong>{ws.label || ws.workspace_id}</strong> ({ws.pane_count}p / {ws.tab_count}t)
                                  </span>
                                ))}
                              </div>
                            </div>
                          )}

                          <div>
                            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6, color: 'var(--muted)' }}>
                              {zh ? '会话与 Agent 详情' : 'Sessions Details'} ({item.sessions.length}):
                            </div>
                            {item.sessions.map((s, idx) => (
                              <div className="daemon-session-item" key={s.external_id || idx}>
                                <div className="daemon-session-title">
                                  <span>
                                    <strong>{s.title || s.external_id}</strong>
                                    <span className="muted small" style={{ marginLeft: 8 }}>
                                      {s.provider_label} · <span className="mono">{s.external_id}</span>
                                    </span>
                                  </span>
                                  <span className={'tag ' + (s.status === 'working' || s.status === 'running' ? 'ok' : 'unknown')}>
                                    {s.status}
                                  </span>
                                </div>
                                {s.cwd && <div className="mono small muted">{s.cwd}</div>}
                              </div>
                            ))}
                            {item.sessions.length === 0 && (
                              <p className="muted small" style={{ margin: 0 }}>
                                {zh ? '暂无活跃会话。' : 'No active sessions.'}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              )
            })}
            {rows.length === 0 && !loading && (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', padding: '24px 0', color: 'var(--muted)' }}>
                  {zh ? '未找到符合条件的守护服务' : 'No daemon services found matching query'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    )
  }

  /* Card view for By Daemon */
  return (
    <div className="daemons-grid">
      {rows.map((item) => {
        const isExpanded = expandedKeys.has(item.key)
        const isBusy = busy === item.key
        return (
          <article className="daemon-card" key={item.key}>
            <div className="daemon-card-head">
              <div className="daemon-service-identity">
                {item.service === 'paseo' ? (
                  <img
                    src="/icons/paseo.svg"
                    width={22}
                    height={22}
                    alt="Paseo"
                    style={{ verticalAlign: 'middle', borderRadius: 4 }}
                  />
                ) : (
                  <img
                    src="/icons/herdr.svg"
                    width={22}
                    height={22}
                    alt="Herdr"
                    style={{ verticalAlign: 'middle', borderRadius: 4 }}
                  />
                )}
                <div>
                  <strong>{item.serviceLabel}</strong>
                  <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                    {item.host} / {item.runtime_key}
                  </span>
                </div>
              </div>
              <button
                className="btn small"
                disabled={!!busy || !item.enabled}
                onClick={() => onRefreshOne(item.service, item.runtime_id)}
              >
                {isBusy ? '…' : zh ? '刷新' : 'Refresh'}
              </button>
            </div>

            <div className="daemon-badges">
              <span className={'tag ' + (item.status === 'running' ? 'ok' : 'warn')}>
                {label(item.status)}
              </span>
              {item.stale && <span className="tag unknown">{zh ? '待确认' : 'Stale'}</span>}
              {item.version && <span className="mono small">v{item.version}</span>}
              {item.upgrade_available && item.latest_version && (
                <span
                  className="tag warn"
                  style={{
                    cursor: 'pointer',
                    padding: '1px 6px',
                    fontSize: 11,
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 3,
                  }}
                  onClick={() =>
                    onSelectUpgrade({
                      agent: item.service,
                      currentVersion: item.version,
                      latestVersion: item.latest_version,
                      host: item.host,
                      runtimeKey: item.runtime_key,
                      packageName: item.package,
                      releaseUrl: item.release_url,
                      runtimeId: item.runtime_id,
                    })
                  }
                >
                  <UpgradeIcon size={11} />
                  ↑ v{item.latest_version}
                </span>
              )}
              {item.workspaces.length > 0 && (
                <span className="tag ok">{item.workspaces.length} {zh ? '工作区' : 'workspaces'}</span>
              )}
            </div>

            <dl className="daemon-facts">
              <dt>{zh ? '通信端点' : 'Endpoint'}</dt>
              <dd className="mono small">{item.endpoint || '—'}</dd>
              <dt>{zh ? '最近检查' : 'Last checked'}</dt>
              <dd>{formatDaemonDate(item.checked_at)}</dd>
              <dt>{zh ? '最近成功' : 'Last success'}</dt>
              <dd>{formatDaemonDate(item.last_success_at)}</dd>
            </dl>

            <button
              className="btn small"
              style={{ marginTop: 4 }}
              onClick={() => onToggleExpand(item.key)}
              aria-expanded={isExpanded}
            >
              {zh ? '活跃会话' : 'Sessions'} ({item.sessions.length}) · {label(item.sessions_status)}
            </button>

            {isExpanded && (
              <div className="daemon-sessions-box">
                {item.sessions.map((s, idx) => (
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
