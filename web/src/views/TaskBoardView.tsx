import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getErrorMessage } from '../api'
import {
  FleetTask,
  TaskDraft,
  TaskStatus,
  taskApi,
  GitHubBoardResponse,
  GitHubIssue,
  GitHubPullRequest,
} from '../taskApi'
import { useI18n } from '../i18n'
import { usePolling } from '../hooks/usePolling'
import { serializeHashRoute } from '../hooks/useHashRoute'
import {
  ISSUE_TEMPLATE,
  emptyTaskDraft,
  groupGitHubBoard,
  parseIssueLabels,
} from './taskBoard/helpers'
import GitHubPipelineBoard from './taskBoard/GitHubPipelineBoard'
import {
  GitHubIssueDetailModal,
  GitHubPrDetailModal,
  NewGitHubIssueModal,
} from './taskBoard/GitHubModals'
import LocalTaskColumns from './taskBoard/LocalTaskColumns'
import LocalTaskModal from './taskBoard/LocalTaskModal'
import './taskBoard.css'

export default function TaskBoardView({
  refreshSignal = 0,
  setToast,
  focusTaskId,
}: {
  refreshSignal?: number
  setToast?: (message: string) => void
  focusTaskId?: string
}) {
  const { t, language } = useI18n()
  const zh = language === 'zh'

  const [boardMode, setBoardMode] = useState<'github' | 'local'>(() =>
    focusTaskId ? 'local' : 'github'
  )
  const lastAppliedFocusTaskRef = useRef<string | null>(null)

  // GitHub Board States
  const [ghBoard, setGhBoard] = useState<GitHubBoardResponse | null>(null)
  const [ghLoading, setGhLoading] = useState(false)
  const [selectedIssue, setSelectedIssue] = useState<GitHubIssue | null>(null)
  const [selectedPr, setSelectedPr] = useState<GitHubPullRequest | null>(null)
  const [isNewIssueOpen, setIsNewIssueOpen] = useState(false)
  const [newIssueTitle, setNewIssueTitle] = useState('')
  const [newIssueLabels, setNewIssueLabels] = useState('feat')
  const [newIssueBody, setNewIssueBody] = useState(ISSUE_TEMPLATE)
  const [submittingIssue, setSubmittingIssue] = useState(false)
  const [rerunningRunId, setRerunningRunId] = useState<number | null>(null)

  // Local Task Board States
  const [tasks, setTasks] = useState<FleetTask[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [draft, setDraft] = useState<TaskDraft | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copiedSession, setCopiedSession] = useState(false)
  const [confirmRetryOpen, setConfirmRetryOpen] = useState(false)
  const [retrying, setRetrying] = useState(false)

  const aliveRef = useRef(true)
  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  // 1. Fetch GitHub Board
  const reloadGitHub = useCallback(async () => {
    try {
      const data = await taskApi.getGitHubBoard()
      if (!aliveRef.current) return
      setGhBoard(data)
    } catch (err: unknown) {
      if (!aliveRef.current) return
      console.warn('Failed to fetch github board:', err)
    }
  }, [])

  // 2. Fetch Local Tasks
  const reloadLocal = useCallback(async () => {
    try {
      const result = await taskApi.list()
      if (!aliveRef.current) return
      setTasks(result.tasks)
      setError('')
    } catch (err: unknown) {
      if (!aliveRef.current) return
      setError(getErrorMessage(err))
    }
  }, [])

  useEffect(() => {
    let alive = true
    if (boardMode === 'github') {
      setGhLoading(true)
      reloadGitHub().finally(() => {
        if (alive && aliveRef.current) setGhLoading(false)
      })
    } else {
      void reloadLocal()
    }
    return () => {
      alive = false
    }
  }, [boardMode, reloadGitHub, reloadLocal, refreshSignal])

  // Periodic Polling (overlap-guarded & visibility-aware)
  usePolling(
    () => (boardMode === 'github' ? reloadGitHub() : reloadLocal()),
    6000,
    { refreshOnVisible: true }
  )

  const selected = tasks.find((task) => task.id === selectedId)
  const groupedGitHub = useMemo(() => groupGitHubBoard(ghBoard), [ghBoard])

  const run = async (action: () => Promise<unknown>, message?: string) => {
    setBusy(true)
    setError('')
    try {
      await action()
      await reloadLocal()
      if (message) setToast?.(message)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  const openLocal = useCallback((task: FleetTask) => {
    setSelectedId(task.id)
    setDraft({
      title: task.title,
      goal: task.goal,
      status: task.status,
      project_path: task.project_path,
    })
    setError('')
    setConfirmRetryOpen(false)
    setCopiedSession(false)
  }, [])

  // Switch to local board mode when a new deep-linked focusTaskId arrives
  useEffect(() => {
    if (!focusTaskId) {
      lastAppliedFocusTaskRef.current = null
      return
    }
    if (lastAppliedFocusTaskRef.current !== focusTaskId) {
      setBoardMode('local')
    }
  }, [focusTaskId])

  // Open the deep-linked local task once when task data loads (preserving manual selection afterwards)
  useEffect(() => {
    if (!focusTaskId || boardMode !== 'local') return
    if (lastAppliedFocusTaskRef.current === focusTaskId) return
    const matched = tasks.find((task) => task.id === focusTaskId)
    if (matched) {
      lastAppliedFocusTaskRef.current = focusTaskId
      openLocal(matched)
    }
  }, [focusTaskId, boardMode, tasks, openLocal])

  const handleCopySessionId = async (sessionId: string) => {
    if (!sessionId) return
    try {
      await navigator.clipboard.writeText(sessionId)
      setCopiedSession(true)
      setTimeout(() => setCopiedSession(false), 2000)
      setToast?.(zh ? 'Session ID 已复制到剪贴板' : 'Session ID copied to clipboard')
    } catch {
      setToast?.(sessionId)
    }
  }

  const handleResetToTodo = async (taskId: string) => {
    await run(async () => {
      await taskApi.update(taskId, { status: 'todo' })
      if (draft) setDraft({ ...draft, status: 'todo' })
    }, zh ? '任务已重置为待办' : 'Task reset to To Do')
  }

  const handleExecuteRetry = async (
    taskId: string,
    runtimeId?: string | null,
    agentId?: string | null,
    projectPath?: string | null,
    resumeSessionId?: string | null
  ) => {
    setRetrying(true)
    setError('')
    try {
      const supportedAgents = ['claude', 'codex']
      if (!agentId || !supportedAgents.includes(agentId)) {
        throw new Error(
          zh
            ? `不支持或未知的 Agent 类型: ${agentId || '未指定'}`
            : `Unsupported or unknown agent type: ${agentId || 'unspecified'}`
        )
      }
      const targetAgent = agentId as 'claude' | 'codex'
      if (runtimeId && projectPath) {
        const handoffDraft = {
          runtime_id: runtimeId,
          agent_id: targetAgent,
          project_path: projectPath,
          notes: zh ? '从中断/阻塞状态恢复执行' : 'Resumed from interrupted/blocked state',
          session_mode: (resumeSessionId ? 'auto' : 'new') as 'auto' | 'new',
        }
        const preview = await taskApi.preview(taskId, handoffDraft)
        await taskApi.handoff(taskId, handoffDraft, preview.preview_hash)
        setToast?.(zh ? '已成功重新派发任务执行' : 'Successfully re-dispatched task execution')
      } else {
        await taskApi.update(taskId, { status: 'in_progress' })
        if (draft) setDraft({ ...draft, status: 'in_progress' })
        setToast?.(zh ? '任务状态已更新为进行中' : 'Task updated to in progress')
      }
      setConfirmRetryOpen(false)
      await reloadLocal()
    } catch (err: unknown) {
      setError(getErrorMessage(err))
    } finally {
      setRetrying(false)
    }
  }

  const handleCreateGitHubIssue = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newIssueTitle.trim()) return
    setSubmittingIssue(true)
    try {
      const res = await taskApi.createGitHubIssue({
        title: newIssueTitle.trim(),
        body: newIssueBody.trim(),
        labels: parseIssueLabels(newIssueLabels),
      })
      setToast?.(zh ? `Issue #${res.number || ''} 创建成功` : `Created Issue #${res.number || ''}`)
      setIsNewIssueOpen(false)
      setNewIssueTitle('')
      setNewIssueBody(ISSUE_TEMPLATE)
      await reloadGitHub()
    } catch (err: unknown) {
      setError(getErrorMessage(err))
    } finally {
      setSubmittingIssue(false)
    }
  }

  const handleRerunAction = async (runId: number) => {
    setRerunningRunId(runId)
    try {
      await taskApi.rerunGitHubAction(runId)
      setToast?.(zh ? `已触发重新运行 Action #${runId}` : `Triggered rerun for Action #${runId}`)
      await reloadGitHub()
    } catch (err: unknown) {
      setError(getErrorMessage(err))
    } finally {
      setRerunningRunId(null)
    }
  }

  const handleMoveLocalTask = (taskId: string, status: TaskStatus) => {
    void run(() => taskApi.update(taskId, { status }))
  }

  const handleSaveLocalTask = () => {
    if (!draft) return
    void run(async () => {
      if (selected) await taskApi.update(selected.id, draft)
      else {
        const task = await taskApi.create(draft)
        setSelectedId(task.id)
      }
    }, zh ? '任务已保存' : 'Task saved')
  }

  return (
    <div className="task-board">
      {/* 顶部标题与模式切换 */}
      <div className="task-board-heading">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <h2 style={{ margin: 0 }}>
              {boardMode === 'github'
                ? zh
                  ? '🐙 GitHub 研发全生命周期看板'
                  : '🐙 GitHub Lifecycle Pipeline'
                : zh
                  ? '💻 本地 Agent 执行任务看板'
                  : '💻 Local Agent Tasks'}
            </h2>
            <div
              style={{
                display: 'inline-flex',
                background: 'var(--panel, #141b29)',
                border: '1px solid var(--border, #2b3546)',
                borderRadius: 8,
                padding: 2,
              }}
            >
              <button
                type="button"
                className={`btn small ${boardMode === 'github' ? 'primary' : ''}`}
                style={{ padding: '3px 10px', fontSize: 12 }}
                onClick={() => setBoardMode('github')}
              >
                🐙 GitHub 驱动
              </button>
              <button
                type="button"
                className={`btn small ${boardMode === 'local' ? 'primary' : ''}`}
                style={{ padding: '3px 10px', fontSize: 12 }}
                onClick={() => setBoardMode('local')}
              >
                💻 本地任务
              </button>
            </div>
          </div>
          <p style={{ margin: '6px 0 0' }}>
            {boardMode === 'github'
              ? zh
                ? `以 GitHub Issues 需求为源头，贯穿分支研发、自建 Runner CI 验证、PR Review 到合并闭环。`
                : 'Driven by GitHub Issues, pull requests, and GitHub Actions CI workflow runs.'
              : zh
                ? '一项任务关联多次 Agent 执行。任务进度由你管理，执行状态来自连接事件。'
                : 'Local persistent work stages with cross-agent handoff.'}
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {boardMode === 'github' ? (
            <>
              <button
                type="button"
                className="btn small"
                onClick={() => reloadGitHub()}
                disabled={ghLoading}
                title="刷新 GitHub 数据"
              >
                🔄 {ghLoading ? '刷新中...' : '刷新看板'}
              </button>
              <button
                type="button"
                className="btn primary"
                onClick={() => setIsNewIssueOpen(true)}
                style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
              >
                <span>➕</span>
                <span>提出新 Issue</span>
              </button>
            </>
          ) : (
            <button
              className="btn primary"
              onClick={() => {
                setSelectedId(null)
                setDraft({ ...emptyTaskDraft })
                setError('')
              }}
            >
              ＋ 新建本地任务
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="task-error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      )}

      {/* 模式 1: GITHUB 流水线看板 */}
      {boardMode === 'github' && (
        <div>
          <GitHubPipelineBoard
            repo={ghBoard?.repo}
            grouped={groupedGitHub}
            zh={zh}
            rerunningRunId={rerunningRunId}
            onSelectIssue={setSelectedIssue}
            onSelectPr={setSelectedPr}
            onRerunAction={handleRerunAction}
          />

          {isNewIssueOpen && (
            <NewGitHubIssueModal
              title={newIssueTitle}
              labels={newIssueLabels}
              body={newIssueBody}
              submitting={submittingIssue}
              onTitleChange={setNewIssueTitle}
              onLabelsChange={setNewIssueLabels}
              onBodyChange={setNewIssueBody}
              onSubmit={handleCreateGitHubIssue}
              onClose={() => setIsNewIssueOpen(false)}
            />
          )}

          {selectedIssue && (
            <GitHubIssueDetailModal
              issue={selectedIssue}
              onClose={() => setSelectedIssue(null)}
            />
          )}

          {selectedPr && (
            <GitHubPrDetailModal
              pr={selectedPr}
              onClose={() => setSelectedPr(null)}
            />
          )}
        </div>
      )}

      {/* 模式 2: 本地 AGENT 任务看板 */}
      {boardMode === 'local' && (
        <LocalTaskColumns
          tasks={tasks}
          selectedId={selectedId}
          busy={busy}
          zh={zh}
          t={t}
          onSelectTask={openLocal}
          onMoveTask={handleMoveLocalTask}
        />
      )}

      {/* 本地任务详情模态框 */}
      {draft && (
        <LocalTaskModal
          selected={selected}
          draft={draft}
          error={error}
          busy={busy}
          retrying={retrying}
          copiedSession={copiedSession}
          confirmRetryOpen={confirmRetryOpen}
          zh={zh}
          t={t}
          onDraftChange={setDraft}
          onClose={() => setDraft(null)}
          onSave={handleSaveLocalTask}
          onCopySessionId={handleCopySessionId}
          onViewSession={() => {
            const linkedSessionId =
              selected?.recovery_info?.session_locator?.session_id ||
              selected?.recovery_info?.session_id ||
              selected?.stages?.find((stage) => stage.session_id)?.session_id ||
              null
            window.location.hash = linkedSessionId
              ? serializeHashRoute('sessions', { id: linkedSessionId })
              : serializeHashRoute('sessions')
            setDraft(null)
          }}
          onSetConfirmRetryOpen={setConfirmRetryOpen}
          onExecuteRetry={handleExecuteRetry}
          onResetToTodo={handleResetToTodo}
        />
      )}
    </div>
  )
}
