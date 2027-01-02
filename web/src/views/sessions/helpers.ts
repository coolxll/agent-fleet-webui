import type { SessionSummary, SessionTranscriptResponse } from '../../api'

export type ViewMode = 'timeline' | 'project' | 'machine' | 'agent'
export type TimelineGroupMode = 'none' | 'day' | 'month'

export interface SessionGroup {
  id: string
  title: string
  subtitle?: string
  icon?: string
  items: SessionSummary[]
  hosts: string[]
  projects: string[]
  agents: string[]
  hasPinned: boolean
  latestUpdatedAt: number
}

export interface SessionGroupLabels {
  noProjectName: string
  unknown: string
  timelineToday: string
  timelineYesterday: string
}

const VIEW_MODE_KEY = 'fleet_session_view_mode'
const TIMELINE_GROUP_KEY = 'fleet_session_timeline_group'

export function readSavedViewMode(): ViewMode {
  try {
    const saved = localStorage.getItem(VIEW_MODE_KEY)
    if (saved === 'timeline' || saved === 'project' || saved === 'machine' || saved === 'agent') {
      return saved
    }
  } catch {
    // ignore storage errors
  }
  return 'project'
}

export function persistViewMode(mode: ViewMode): void {
  try {
    localStorage.setItem(VIEW_MODE_KEY, mode)
  } catch {
    // ignore storage errors
  }
}

export function readSavedTimelineGroup(): TimelineGroupMode {
  try {
    const saved = localStorage.getItem(TIMELINE_GROUP_KEY)
    if (saved === 'none' || saved === 'day' || saved === 'month') {
      return saved
    }
  } catch {
    // ignore storage errors
  }
  return 'none'
}

export function persistTimelineGroup(mode: TimelineGroupMode): void {
  try {
    localStorage.setItem(TIMELINE_GROUP_KEY, mode)
  } catch {
    // ignore storage errors
  }
}

export function groupSessions(
  sessions: SessionSummary[],
  viewMode: ViewMode,
  timelineGroup: TimelineGroupMode,
  labels: SessionGroupLabels,
  now: Date = new Date()
): SessionGroup[] {
  if (viewMode === 'timeline' && timelineGroup === 'none') return []

  const map = new Map<string, SessionGroup>()
  const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
  const yesterdayDate = new Date(now)
  yesterdayDate.setDate(now.getDate() - 1)
  const yesterdayStr = `${yesterdayDate.getFullYear()}-${String(yesterdayDate.getMonth() + 1).padStart(2, '0')}-${String(yesterdayDate.getDate()).padStart(2, '0')}`

  for (const item of sessions) {
    let groupKey = ''
    let groupTitle = ''
    let groupSubtitle = ''
    let groupIcon = ''

    if (viewMode === 'project') {
      groupKey = item.project_name || 'workspace'
      groupTitle = item.project_name || labels.noProjectName
      groupSubtitle = item.project_path || ''
      groupIcon = '📁'
    } else if (viewMode === 'machine') {
      groupKey = item.host_name || 'unknown'
      groupTitle = item.host_name || 'unknown'
      groupSubtitle = ''
      groupIcon = '🖥️'
    } else if (viewMode === 'agent') {
      groupKey = item.agent_id || 'unknown'
      groupTitle = item.agent_id || 'unknown'
      groupSubtitle = ''
      groupIcon = '🤖'
    } else if (viewMode === 'timeline') {
      const itemDate = item.updated_at ? new Date(item.updated_at) : null
      if (!itemDate || isNaN(itemDate.getTime())) {
        groupKey = 'undated'
        groupTitle = labels.unknown
        groupIcon = '📅'
      } else {
        const y = itemDate.getFullYear()
        const m = String(itemDate.getMonth() + 1).padStart(2, '0')
        const d = String(itemDate.getDate()).padStart(2, '0')
        const ymd = `${y}-${m}-${d}`
        const ym = `${y}-${m}`

        if (timelineGroup === 'day') {
          groupKey = ymd
          groupIcon = '📅'
          if (ymd === todayStr) {
            groupTitle = `${labels.timelineToday} · ${ymd}`
          } else if (ymd === yesterdayStr) {
            groupTitle = `${labels.timelineYesterday} · ${ymd}`
          } else {
            groupTitle = ymd
          }
        } else {
          // month
          groupKey = ym
          groupIcon = '🗓️'
          groupTitle = ym
        }
      }
    }

    let grp = map.get(groupKey)
    if (!grp) {
      grp = {
        id: groupKey,
        title: groupTitle,
        subtitle: groupSubtitle,
        icon: groupIcon,
        items: [],
        hosts: [],
        projects: [],
        agents: [],
        hasPinned: false,
        latestUpdatedAt: 0,
      }
      map.set(groupKey, grp)
    }

    grp.items.push(item)
    if (item.host_name && !grp.hosts.includes(item.host_name)) {
      grp.hosts.push(item.host_name)
    }
    if (item.project_name && !grp.projects.includes(item.project_name)) {
      grp.projects.push(item.project_name)
    }
    if (item.agent_id && !grp.agents.includes(item.agent_id)) {
      grp.agents.push(item.agent_id)
    }
    if (item.is_pinned) {
      grp.hasPinned = true
    }
    const itemTs = item.updated_at ? new Date(item.updated_at).getTime() : 0
    if (itemTs > grp.latestUpdatedAt) {
      grp.latestUpdatedAt = itemTs
    }
  }

  // Sort groups: if not timeline, pinned first then latest updated desc. If timeline, strictly chronological by latestUpdatedAt desc!
  return Array.from(map.values()).sort((a, b) => {
    if (viewMode !== 'timeline') {
      if (a.hasPinned && !b.hasPinned) return -1
      if (!a.hasPinned && b.hasPinned) return 1
    }
    return b.latestUpdatedAt - a.latestUpdatedAt
  })
}

export function buildSessionMarkdown(
  session: SessionSummary,
  transcript: SessionTranscriptResponse
): string {
  const lines: string[] = []
  lines.push(`# ${session.title}`)
  lines.push(`- **Agent:** ${session.agent_id}`)
  lines.push(`- **Machine:** ${session.host_name}`)
  lines.push(`- **Project:** ${session.project_path || session.project_name}`)
  lines.push(`- **Updated:** ${session.updated_at || 'unknown'}`)
  lines.push('')
  lines.push('---')
  lines.push('')

  for (const turn of transcript.turns) {
    const roleName = turn.role === 'user' ? 'User' : 'Assistant'
    lines.push(`### 💬 ${roleName}`)
    if (turn.thinking) {
      lines.push('```thinking')
      lines.push(turn.thinking)
      lines.push('```')
    }
    if (turn.tool_calls && turn.tool_calls.length > 0) {
      lines.push('```tools')
      lines.push(JSON.stringify(turn.tool_calls, null, 2))
      lines.push('```')
    }
    lines.push(turn.content)
    lines.push('')
  }

  return lines.join('\n')
}

export function buildSessionExportFilename(session: Pick<SessionSummary, 'agent_id' | 'session_key'>): string {
  return `session-${session.agent_id}-${session.session_key.slice(0, 8)}.md`
}

export function formatSessionTime(iso: string | null): string {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    return d.toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}
