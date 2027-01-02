import type {
  FleetTask,
  GitHubActionRun,
  GitHubBoardResponse,
  GitHubIssue,
  GitHubPullRequest,
  TaskDraft,
  TaskRecoveryReasonCategory,
  TaskStatus,
} from '../../taskApi'
import type { TranslationKey } from '../../i18n'

export type LocalColumnDef = {
  id: TaskStatus
  labelKey: TranslationKey
  fallbackZh: string
  fallbackEn: string
}

export const localColumns: LocalColumnDef[] = [
  { id: 'todo', labelKey: 'tasks.column.todo', fallbackZh: '待办', fallbackEn: 'To Do' },
  { id: 'in_progress', labelKey: 'tasks.column.in_progress', fallbackZh: '进行中', fallbackEn: 'In Progress' },
  { id: 'waiting', labelKey: 'tasks.column.waiting', fallbackZh: '等待我', fallbackEn: 'Waiting for Input' },
  { id: 'review', labelKey: 'tasks.column.review', fallbackZh: '待验收', fallbackEn: 'In Review' },
  { id: 'done', labelKey: 'tasks.column.done', fallbackZh: '已完成', fallbackEn: 'Completed' },
]

export const emptyTaskDraft: TaskDraft = {
  title: '',
  goal: '',
  project_path: '',
  status: 'todo',
}

export const ISSUE_TEMPLATE = `## 1. 问题与证据
当前行为、复现步骤/代码具体位置，区分既有事实与推测。

## 2. 唯一目标 / 交付物
完成后会改变什么，涉及的核心模块与 Owner。

## 3. 范围 / 非目标 (Out of Scope)
本次明确做与不做的事情。

## 4. 验收标准
1. 标准项 1
2. 标准项 2

## 5. 验证方式与风险
本地与 CI 自动化测试核验。

## 6. 关闭条件 / 依赖
达成何种具体证据即可关闭。`

export function getExecutionLabel(
  status: string,
  t: (key: TranslationKey) => string,
  zh: boolean
): string {
  const key = `tasks.exec.${status}` as TranslationKey
  try {
    const val = t(key)
    if (val && val !== key) return val
  } catch {
    // fallback
  }
  const fallbackZh: Record<string, string> = {
    unknown: '活动未知',
    starting: '正在连接',
    running: '执行中',
    completed: '本轮已结束',
    failed: '执行失败',
    interrupted: '执行已中断',
    blocked: '需要处理权限或输入',
  }
  const fallbackEn: Record<string, string> = {
    unknown: 'Unknown',
    starting: 'Connecting',
    running: 'Running',
    completed: 'Completed',
    failed: 'Failed',
    interrupted: 'Interrupted',
    blocked: 'Needs Input / Blocked',
  }
  return zh ? fallbackZh[status] || status : fallbackEn[status] || status
}

export function parseIssueLabels(raw: string): string[] {
  return raw
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

export type ClosedOrMergedItem =
  | (GitHubPullRequest & { _type: 'pr' })
  | (GitHubIssue & { _type: 'issue' })

export type GroupedGitHubBoard = {
  openIssues: GitHubIssue[]
  inProgressPRs: GitHubPullRequest[]
  recentActions: GitHubActionRun[]
  reviewPRs: GitHubPullRequest[]
  closedAndMerged: ClosedOrMergedItem[]
}

export function groupGitHubBoard(ghBoard: GitHubBoardResponse | null): GroupedGitHubBoard {
  const issues = ghBoard?.issues || []
  const pullRequests = ghBoard?.pull_requests || []
  const actions = ghBoard?.actions || []

  const openIssues = issues.filter(
    (i) => i.state === 'OPEN' && (!i.linked_prs || i.linked_prs.length === 0)
  )

  const inProgressPRs = pullRequests.filter(
    (p) =>
      p.state === 'OPEN' &&
      (!p.latest_action ||
        p.latest_action.status !== 'completed' ||
        p.latest_action.conclusion !== 'success')
  )

  const recentActions = actions.slice(0, 15)

  const reviewPRs = pullRequests.filter(
    (p) =>
      p.state === 'OPEN' &&
      Boolean(p.latest_action) &&
      p.latest_action?.status === 'completed' &&
      p.latest_action?.conclusion === 'success'
  )

  const closedAndMerged: ClosedOrMergedItem[] = [
    ...pullRequests
      .filter((p) => p.state === 'MERGED')
      .slice(0, 10)
      .map((p) => ({ ...p, _type: 'pr' as const })),
    ...issues
      .filter((i) => i.state === 'CLOSED')
      .slice(0, 10)
      .map((i) => ({ ...i, _type: 'issue' as const })),
  ]
    .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime())
    .slice(0, 15)

  return {
    openIssues,
    inProgressPRs,
    recentActions,
    reviewPRs,
    closedAndMerged,
  }
}

export type ResolvedTaskRecoveryState = {
  reasonCat: TaskRecoveryReasonCategory
  reasonLabel: string
  execPhase: string
  reasonMessage: string
  targetHost: string
  workingDir: string
  lastUpdated: string
  nativeSessionId: string | null | undefined
  hasNativeSession: boolean
  linkedSessionId: string | null | undefined
  herdrPane: Record<string, unknown> | null | undefined
  paseoLoc: Record<string, unknown> | null | undefined
  isProcessActive: boolean
  safeToRetry: boolean
  remoteStateUnknown: boolean
  canResume: boolean
  activeTaskId: string | null | undefined
  runtimeId: string | null | undefined
  agentId: string | null | undefined
}

export function getRecoveryReasonLabel(cat: string, zh: boolean): string {
  switch (cat) {
    case 'ssh_disconnected':
      return zh ? '🔌 SSH 连接中断' : '🔌 SSH Disconnected'
    case 'controller_restarted':
      return zh ? '🔄 控制器重启' : '🔄 Controller Restarted'
    case 'interactive_blocked':
      return zh ? '⏸️ 交互阻塞 / 等待用户' : '⏸️ Interactive Blocked'
    case 'process_failed':
      return zh ? '❌ 进程异常退出' : '❌ Process Failed'
    default:
      return zh ? '⚠️ 异常待恢复' : '⚠️ Interrupted'
  }
}

export function resolveTaskRecoveryState(
  selected: FleetTask | undefined,
  zh: boolean
): ResolvedTaskRecoveryState | null {
  if (!selected) return null
  const latestStage = selected.stages?.[selected.stages.length - 1]
  const recoveryInfo = selected.recovery_info
  const isRecoverable = Boolean(
    ['interrupted', 'blocked', 'failed', 'waiting'].includes(selected.status) ||
      ['interrupted', 'blocked', 'failed'].includes(latestStage?.status || '') ||
      recoveryInfo?.is_recovery_needed
  )
  if (!isRecoverable) return null

  const reasonCat: TaskRecoveryReasonCategory =
    recoveryInfo?.reason_category ||
    (latestStage?.status === 'blocked' || selected.status === 'waiting'
      ? 'interactive_blocked'
      : (latestStage?.error || '').toLowerCase().includes('fleet restarted')
        ? 'controller_restarted'
        : (latestStage?.error || '').toLowerCase().includes('connection')
          ? 'ssh_disconnected'
          : 'process_failed')

  const execPhase = recoveryInfo?.execution_phase || latestStage?.status || selected.status || 'unknown'
  const reasonMessage =
    recoveryInfo?.reason_message ||
    latestStage?.error ||
    latestStage?.output ||
    (zh ? '无详细错误原因' : 'No failure details available')

  const targetHost = recoveryInfo?.target_host || latestStage?.host_name || ''
  const workingDir =
    recoveryInfo?.working_directory ||
    latestStage?.project_path ||
    selected.project_path ||
    ''
  const lastUpdated =
    recoveryInfo?.last_updated_at || latestStage?.updated_at || selected.updated_at
  const nativeSessionId = recoveryInfo?.native_session_id ?? latestStage?.native_session_id
  const hasNativeSession = Boolean(
    nativeSessionId &&
      nativeSessionId.trim() &&
      nativeSessionId.toLowerCase() !== 'none' &&
      nativeSessionId.toLowerCase() !== 'null'
  )
  const linkedSessionId = recoveryInfo?.session_id ?? latestStage?.session_id
  const herdrPane = recoveryInfo?.herdr_pane
  const paseoLoc = recoveryInfo?.paseo_location
  const isProcessActive = Boolean(
    recoveryInfo?.is_process_active || latestStage?.active_task_id
  )
  const safeToRetry = Boolean(
    recoveryInfo ? recoveryInfo.safe_to_retry : !latestStage?.active_task_id
  )
  const remoteStateUnknown = Boolean(
    recoveryInfo?.safety_check?.remote_state_unknown ?? recoveryInfo?.remote_state_unknown
  )
  const canResume = Boolean(recoveryInfo?.can_resume)

  return {
    reasonCat,
    reasonLabel: getRecoveryReasonLabel(reasonCat, zh),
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
    activeTaskId: recoveryInfo?.safety_check?.active_task_id,
    runtimeId: recoveryInfo?.runtime_id || latestStage?.runtime_id,
    agentId: recoveryInfo?.agent_id || latestStage?.agent_id,
  }
}
