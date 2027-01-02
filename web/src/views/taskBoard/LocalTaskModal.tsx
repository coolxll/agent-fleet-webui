import type { FleetTask, TaskDraft, TaskStatus } from '../../taskApi'
import type { TranslationKey } from '../../i18n'
import { getExecutionLabel, localColumns } from './helpers'
import TaskRecoveryPanel from './TaskRecoveryPanel'

type LocalTaskModalProps = {
  selected: FleetTask | undefined
  draft: TaskDraft
  error: string
  busy: boolean
  retrying: boolean
  copiedSession: boolean
  confirmRetryOpen: boolean
  zh: boolean
  t: (key: TranslationKey) => string
  onDraftChange: (draft: TaskDraft) => void
  onClose: () => void
  onSave: () => void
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

export default function LocalTaskModal({
  selected,
  draft,
  error,
  busy,
  retrying,
  copiedSession,
  confirmRetryOpen,
  zh,
  t,
  onDraftChange,
  onClose,
  onSave,
  onCopySessionId,
  onViewSession,
  onSetConfirmRetryOpen,
  onExecuteRetry,
  onResetToTodo,
}: LocalTaskModalProps) {
  return (
    <div
      className="task-modal-backdrop"
      onClick={() => {
        if (!busy) onClose()
      }}
    >
      <section
        className="task-modal"
        role="dialog"
        aria-modal="true"
        aria-label={selected ? (zh ? '任务详情' : 'Task Details') : (zh ? '创建任务' : 'New Task')}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="task-board-heading">
          <h2>{selected ? (zh ? '任务详情' : 'Task Details') : (zh ? '新建任务' : 'New Task')}</h2>
          <button className="btn" disabled={busy} onClick={onClose}>
            {zh ? '关闭' : 'Close'}
          </button>
        </div>
        {error && (
          <div className="task-error" role="alert">
            {error}
          </div>
        )}

        {selected && (
          <TaskRecoveryPanel
            selected={selected}
            zh={zh}
            busy={busy}
            retrying={retrying}
            copiedSession={copiedSession}
            confirmRetryOpen={confirmRetryOpen}
            onCopySessionId={onCopySessionId}
            onViewSession={onViewSession}
            onSetConfirmRetryOpen={onSetConfirmRetryOpen}
            onExecuteRetry={onExecuteRetry}
            onResetToTodo={onResetToTodo}
          />
        )}

        <form
          onSubmit={(event) => {
            event.preventDefault()
            onSave()
          }}
        >
          <label>
            {zh ? '标题' : 'Title'}
            <input
              required
              maxLength={200}
              value={draft.title}
              onChange={(event) => onDraftChange({ ...draft, title: event.target.value })}
            />
          </label>
          <label>
            {zh ? '任务目标' : 'Goal'}
            <textarea
              maxLength={20000}
              rows={3}
              value={draft.goal}
              onChange={(event) => onDraftChange({ ...draft, goal: event.target.value })}
            />
          </label>
          <div className="task-fields">
            <label>
              {zh ? '项目目录' : 'Project Path'}
              <input
                value={draft.project_path}
                onChange={(event) => onDraftChange({ ...draft, project_path: event.target.value })}
              />
            </label>
            <label>
              {zh ? '任务状态' : 'Status'}
              <select
                value={draft.status}
                onChange={(event) =>
                  onDraftChange({ ...draft, status: event.target.value as TaskStatus })
                }
              >
                {localColumns.map((column) => (
                  <option key={column.id} value={column.id}>
                    {t(column.labelKey)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <button className="btn primary" disabled={busy || !draft.title.trim()} type="submit">
            {zh ? '保存任务' : 'Save Task'}
          </button>
        </form>

        {/* 阶段历史与执行记录 */}
        {selected && selected.stages && selected.stages.length > 0 && (
          <div style={{ marginTop: 20, borderTop: '1px solid var(--border, #2b3546)', paddingTop: 14 }}>
            <details>
              <summary style={{ cursor: 'pointer', fontSize: 12, color: 'var(--muted, #8793a8)', marginBottom: 10 }}>
                {zh ? `📋 查看历史执行阶段 (${selected.stages.length})` : `📋 View Execution Stages (${selected.stages.length})`}
              </summary>
              <div style={{ maxHeight: 220, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
                {selected.stages.map((stage) => (
                  <div key={stage.id} className="task-stage" style={{ padding: '8px 10px', margin: 0 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 4 }}>
                      <strong>{stage.host_name} · {stage.agent_id}</strong>
                      <span className="muted">
                        {getExecutionLabel(stage.status, t, zh)} · {new Date(stage.updated_at).toLocaleString()}
                      </span>
                    </div>
                    {stage.native_session_id && (
                      <div style={{ fontSize: 11, color: 'var(--muted, #8793a8)' }}>
                        Session: <code className="mono">{stage.native_session_id}</code>
                      </div>
                    )}
                    {stage.error && (
                      <div style={{ color: '#f87171', fontSize: 11, marginTop: 4, fontFamily: 'monospace' }}>
                        {stage.error}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </details>
          </div>
        )}
      </section>
    </div>
  )
}
