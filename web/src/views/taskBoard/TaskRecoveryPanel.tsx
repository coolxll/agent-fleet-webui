import type { FleetTask } from '../../taskApi'
import { resolveTaskRecoveryState } from './helpers'

type TaskRecoveryPanelProps = {
  selected: FleetTask
  zh: boolean
  busy: boolean
  retrying: boolean
  copiedSession: boolean
  confirmRetryOpen: boolean
  onCopySessionId: (sessionId: string) => void
  onViewSession: () => void
  onSetConfirmRetryOpen: (open: boolean) => void
  onExecuteRetry: (
    taskId: string,
    runtimeId?: string | null,
    agentId?: string | null,
    projectPath?: string | null,
    resumeSessionId?: string | null
  ) => void
  onResetToTodo: (taskId: string) => void
}

export default function TaskRecoveryPanel({
  selected,
  zh,
  busy,
  retrying,
  copiedSession,
  confirmRetryOpen,
  onCopySessionId,
  onViewSession,
  onSetConfirmRetryOpen,
  onExecuteRetry,
  onResetToTodo,
}: TaskRecoveryPanelProps) {
  const recovery = resolveTaskRecoveryState(selected, zh)
  if (!recovery) return null

  const {
    reasonCat,
    reasonLabel,
    execPhase,
    reasonMessage,
    targetHost,
    workingDir,
    lastUpdated,
    nativeSessionId,
    hasNativeSession,
    linkedSessionId,
    herdrPane,
    paseoLoc,
    isProcessActive,
    safeToRetry,
    remoteStateUnknown,
    canResume,
    activeTaskId,
    runtimeId,
    agentId,
  } = recovery

  return (
    <div
      className="task-recovery-panel"
      style={{
        marginBottom: 18,
        padding: '16px 18px',
        borderRadius: 10,
        background:
          reasonCat === 'interactive_blocked'
            ? 'rgba(234, 179, 8, 0.09)'
            : reasonCat === 'ssh_disconnected'
              ? 'rgba(59, 130, 246, 0.09)'
              : reasonCat === 'controller_restarted'
                ? 'rgba(168, 85, 247, 0.09)'
                : 'rgba(239, 68, 68, 0.09)',
        border:
          reasonCat === 'interactive_blocked'
            ? '1px solid rgba(234, 179, 8, 0.4)'
            : reasonCat === 'ssh_disconnected'
              ? '1px solid rgba(59, 130, 246, 0.4)'
              : reasonCat === 'controller_restarted'
                ? '1px solid rgba(168, 85, 247, 0.4)'
                : '1px solid rgba(239, 68, 68, 0.4)',
      }}
    >
      {/* Header */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: 12,
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 16 }}>🛠️</span>
          <strong style={{ fontSize: 14 }}>
            {zh ? '任务恢复指引面板' : 'Task Recovery Guidance Panel'}
          </strong>
        </div>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          <span
            className="tag"
            style={{
              fontSize: 11,
              padding: '2px 8px',
              borderRadius: 4,
              fontWeight: 600,
              background:
                reasonCat === 'interactive_blocked'
                  ? '#eab30825'
                  : reasonCat === 'ssh_disconnected'
                    ? '#3b82f625'
                    : reasonCat === 'controller_restarted'
                      ? '#a855f725'
                      : '#ef444425',
              color:
                reasonCat === 'interactive_blocked'
                  ? '#facc15'
                  : reasonCat === 'ssh_disconnected'
                    ? '#60a5fa'
                    : reasonCat === 'controller_restarted'
                      ? '#c084fc'
                      : '#f87171',
            }}
          >
            {reasonLabel}
          </span>
          <span className="tag" style={{ fontSize: 11, padding: '2px 8px', borderRadius: 4 }}>
            {zh ? `阶段: ${execPhase}` : `Phase: ${execPhase}`}
          </span>
        </div>
      </div>

      {/* Failure / Block Reason Box */}
      <div
        style={{
          padding: '10px 12px',
          borderRadius: 6,
          background: 'rgba(0, 0, 0, 0.25)',
          marginBottom: 12,
          fontSize: 12,
          lineHeight: 1.6,
        }}
      >
        <div style={{ color: 'var(--muted, #8793a8)', fontSize: 11, marginBottom: 4 }}>
          {zh ? '阻断 / 中断原因:' : 'Failure / Block Reason:'}
        </div>
        <div style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontFamily: 'monospace' }}>
          {reasonMessage}
        </div>
      </div>

      {/* Meta Attributes Grid */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
          gap: 10,
          fontSize: 12,
          marginBottom: 14,
        }}
      >
        <div style={{ padding: '8px 10px', background: 'rgba(0,0,0,0.15)', borderRadius: 6 }}>
          <span className="muted" style={{ display: 'block', fontSize: 11, marginBottom: 2 }}>
            {zh ? '🖥️ 目标主机 / Runtime' : '🖥️ Target Host / Runtime'}
          </span>
          <strong className="mono">{targetHost || (zh ? '未关联' : 'None')}</strong>
        </div>
        <div style={{ padding: '8px 10px', background: 'rgba(0,0,0,0.15)', borderRadius: 6 }}>
          <span className="muted" style={{ display: 'block', fontSize: 11, marginBottom: 2 }}>
            {zh ? '📁 工作目录' : '📁 Working Directory'}
          </span>
          <span className="mono" title={workingDir} style={{ wordBreak: 'break-all' }}>
            {workingDir || (zh ? '未配置' : 'None')}
          </span>
        </div>
        <div style={{ padding: '8px 10px', background: 'rgba(0,0,0,0.15)', borderRadius: 6 }}>
          <span className="muted" style={{ display: 'block', fontSize: 11, marginBottom: 2 }}>
            {zh ? '🕒 最后更新时间' : '🕒 Last Updated'}
          </span>
          <span>{lastUpdated ? new Date(lastUpdated).toLocaleString() : '-'}</span>
        </div>
      </div>

      {/* Native Session Locator */}
      <div
        style={{
          padding: '10px 12px',
          background: 'rgba(0,0,0,0.2)',
          borderRadius: 8,
          marginBottom: 14,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
          <span style={{ fontWeight: 600, fontSize: 12 }}>
            {zh ? '🔍 原生会话定位 (Native Session Locator)' : '🔍 Native Session Locator'}
          </span>
        </div>

        {hasNativeSession ? (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              flexWrap: 'wrap',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="muted" style={{ fontSize: 11 }}>Session ID:</span>
              <code
                style={{
                  background: '#0004',
                  padding: '2px 6px',
                  borderRadius: 4,
                  fontSize: 12,
                  color: '#58a6ff',
                }}
              >
                {nativeSessionId}
              </code>
              {herdrPane && (
                <span className="tag" style={{ fontSize: 10 }}>
                  Herdr: {String(herdrPane.pane_id || herdrPane.workspace_id || '')}
                </span>
              )}
              {paseoLoc && (
                <span className="tag" style={{ fontSize: 10 }}>
                  Paseo: {String(paseoLoc.endpoint || paseoLoc.session_id || '')}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className="btn small"
                onClick={() => onCopySessionId(nativeSessionId!)}
                style={{ fontSize: 11, padding: '4px 10px' }}
              >
                {copiedSession ? (zh ? '✓ 已复制' : '✓ Copied') : (zh ? '📋 复制 Session ID' : '📋 Copy ID')}
              </button>
              {linkedSessionId && (
                <button
                  type="button"
                  className="btn small"
                  onClick={onViewSession}
                  style={{ fontSize: 11, padding: '4px 10px' }}
                  title={zh ? '前往会话视图查看完整会话' : 'Go to sessions view'}
                >
                  {zh ? '👁️ 查看会话' : '👁️ View Session'}
                </button>
              )}
            </div>
          </div>
        ) : (
          <div
            style={{
              color: '#fbbf24',
              fontSize: 12,
              lineHeight: 1.5,
              padding: '6px 0',
            }}
          >
            {zh
              ? '⚠️ 原生会话已终止或不可定位，历史上下文已脱离。请先核实目标工作区无遗留孤儿进程，确认工作区空闲后方可重新发起交接或重试。'
              : '⚠️ Native session was terminated or unlocatable. Please confirm workspace has no orphaned processes before re-dispatching.'}
          </div>
        )}
      </div>

      {/* Safety Check Status */}
      <div style={{ marginBottom: 14 }}>
        {isProcessActive ? (
          <div
            style={{
              padding: '10px 12px',
              borderRadius: 6,
              background: '#ef444418',
              border: '1px solid #ef444440',
              color: '#f87171',
              fontSize: 12,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <span>🚫</span>
            <span>
              {zh
                ? `工作区冲突警报: 目标工作区当前有活跃执行进程（${activeTaskId || '当前任务'}）。为防止并发执行与冲突，禁止重复派发。`
                : 'Workspace Conflict: An active execution is running on this workspace. Duplicate dispatch is disabled.'}
            </span>
          </div>
        ) : remoteStateUnknown ? (
          <div
            style={{
              padding: '10px 12px',
              borderRadius: 6,
              background: '#eab30818',
              border: '1px solid #eab30840',
              color: '#facc15',
              fontSize: 12,
              display: 'flex',
              alignItems: 'center',
              gap: 8,
            }}
          >
            <span>⚠️</span>
            <span>
              {zh
                ? '工作区状态未知: 控制器重启后尚未验证远端进程状态。重新派发前请确认远端进程已安全终止。'
                : 'Workspace state unknown: Remote process status has not been verified after controller restart.'}
            </span>
          </div>
        ) : (
          <div
            style={{
              fontSize: 12,
              color: '#4ade80',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <span>✅</span>
            <span>
              {zh
                ? '工作区安全核查: 目标工作区处于空闲状态，无运行中冲突进程。'
                : 'Workspace Safety: Target workspace is clear with no conflicting executions.'}
            </span>
          </div>
        )}
      </div>

      {/* Concurrency Guard & Explicit Confirmation before Re-running */}
      {(safeToRetry || remoteStateUnknown) && !isProcessActive && (
        <div
          style={{
            paddingTop: 10,
            borderTop: '1px solid rgba(255,255,255,0.08)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          {!confirmRetryOpen ? (
            <button
              type="button"
              className="btn small primary"
              disabled={busy || retrying}
              onClick={() => onSetConfirmRetryOpen(true)}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
            >
              <span>🔄</span>
              <span>
                {canResume
                  ? (zh ? '恢复原生会话' : 'Resume Native Session')
                  : (zh ? '在工作区启动新会话' : 'Start New Session in Workspace')}
              </span>
            </button>
          ) : (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 10,
                background: 'rgba(0,0,0,0.3)',
                padding: '8px 12px',
                borderRadius: 6,
                border: '1px dashed #eab30880',
                flexWrap: 'wrap',
              }}
            >
              <span style={{ fontSize: 12, color: '#facc15' }}>
                {remoteStateUnknown
                  ? (zh
                      ? '⚠️ 控制器重启后远端状态未知。确认派发？(Remote state is unknown after controller restart. Confirm dispatch?)'
                      : '⚠️ Remote state is unknown after controller restart. Confirm dispatch?')
                  : (zh
                      ? '⚠️ 确认目标工作区无冲突进程，继续重新派发？'
                      : '⚠️ Confirm workspace is clear and proceed with re-dispatch?')}
              </span>
              <button
                type="button"
                className="btn small primary"
                disabled={busy || retrying}
                onClick={() =>
                  onExecuteRetry(
                    selected.id,
                    runtimeId,
                    agentId,
                    workingDir,
                    canResume ? nativeSessionId : null
                  )
                }
                style={{ fontSize: 11 }}
              >
                {retrying
                  ? (zh ? '派发中...' : 'Dispatching...')
                  : (zh ? '✓ 确认重新执行' : '✓ Confirm & Re-run')}
              </button>
              <button
                type="button"
                className="btn small"
                disabled={busy || retrying}
                onClick={() => onSetConfirmRetryOpen(false)}
                style={{ fontSize: 11 }}
              >
                {zh ? '取消' : 'Cancel'}
              </button>
            </div>
          )}

          <button
            type="button"
            className="btn small"
            disabled={busy || retrying}
            onClick={() => onResetToTodo(selected.id)}
            title={zh ? '将任务状态重置为待办' : 'Reset task status to To Do'}
          >
            {zh ? '重置为待办' : 'Reset to Todo'}
          </button>
        </div>
      )}
    </div>
  )
}
