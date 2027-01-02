import type React from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  api,
  getErrorMessage,
  type SessionSummary,
  type SessionTranscriptResponse,
} from '../api'
import { useI18n } from '../i18n'
import {
  buildSessionExportFilename,
  buildSessionMarkdown,
  groupSessions,
  persistTimelineGroup,
  persistViewMode,
  readSavedTimelineGroup,
  readSavedViewMode,
  type SessionGroup,
  type TimelineGroupMode,
  type ViewMode,
} from './sessions/helpers'
import { SessionsTopBar, type SessionsFacets } from './sessions/SessionsTopBar'
import { SessionsSidebar } from './sessions/SessionsSidebar'
import { SessionDetailPanel } from './sessions/SessionDetailPanel'

export type { ViewMode, TimelineGroupMode, SessionGroup }

export default function SessionsView({
  focusSessionId,
  setToast,
}: {
  focusSessionId?: string
  setToast: (msg: string | null) => void
}) {
  const { t } = useI18n()

  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [total, setTotal] = useState(0)
  const [facets, setFacets] = useState<SessionsFacets>({
    agents: [],
    hosts: [],
    projects: [],
  })

  const [loading, setLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)

  // Filters
  const [searchQuery, setSearchQuery] = useState('')
  const [filterHost, setFilterHost] = useState('')
  const [filterAgent, setFilterAgent] = useState('')
  const [filterProject, setFilterProject] = useState('')
  const [filterPinned, setFilterPinned] = useState(false)

  // View mode & optional timeline grouping
  const [viewMode, setViewMode] = useState<ViewMode>(readSavedViewMode)
  const [timelineGroup, setTimelineGroup] = useState<TimelineGroupMode>(readSavedTimelineGroup)

  const handleSelectViewMode = (mode: ViewMode) => {
    setViewMode(mode)
    persistViewMode(mode)
  }

  const handleSelectTimelineGroup = (mode: TimelineGroupMode) => {
    setTimelineGroup(mode)
    persistTimelineGroup(mode)
  }

  // Collapsible groups state
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({})

  // Selected session & transcript
  const [selectedSession, setSelectedSession] = useState<SessionSummary | null>(null)
  const [transcript, setTranscript] = useState<SessionTranscriptResponse | null>(null)
  const [loadingTranscript, setLoadingTranscript] = useState(false)
  const [copied, setCopied] = useState(false)
  const focusSessionIdRef = useRef<string | undefined>(focusSessionId)
  focusSessionIdRef.current = focusSessionId
  const lastAppliedFocusSessionRef = useRef<string | null>(null)
  const expandedGroupForFocusRef = useRef<string | null>(null)
  const clearedFiltersForFocusRef = useRef<string | null>(null)

  // Fetch session list
  const loadSessions = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.listSessions({
        q: searchQuery || undefined,
        host_name: filterHost || undefined,
        agent_id: filterAgent || undefined,
        project: filterProject || undefined,
        pinned_only: filterPinned || undefined,
        limit: 5000,
      })
      setSessions(res.items)
      setTotal(res.total)
      setFacets(res.facets)

      if (res.items.length > 0) {
        const pendingFocus = focusSessionIdRef.current
        const focusedMatch =
          pendingFocus && lastAppliedFocusSessionRef.current !== pendingFocus
            ? res.items.find(
                (s) => s.id === pendingFocus || s.session_key === pendingFocus
              )
            : undefined

        if (focusedMatch && pendingFocus) {
          lastAppliedFocusSessionRef.current = pendingFocus
          setSelectedSession(focusedMatch)
        } else {
          setSelectedSession((curr) => {
            if (!curr) return res.items[0]
            const match = res.items.find((s) => s.id === curr.id)
            return match || res.items[0]
          })
        }
      } else {
        setSelectedSession(null)
      }
    } catch (e: unknown) {
      setToast(getErrorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [searchQuery, filterHost, filterAgent, filterProject, filterPinned, setToast])

  useEffect(() => {
    loadSessions()
  }, [loadSessions])

  // Load transcript when selected session changes
  useEffect(() => {
    if (!selectedSession) {
      setTranscript(null)
      return
    }
    let alive = true
    setLoadingTranscript(true)
    api
      .getSessionTranscript(selectedSession.id)
      .then((res) => {
        if (!alive) return
        setTranscript(res)
      })
      .catch((e: unknown) => {
        if (!alive) return
        setToast(getErrorMessage(e))
      })
      .finally(() => {
        if (alive) setLoadingTranscript(false)
      })
    return () => {
      alive = false
    }
  }, [selectedSession, setToast])

  // Multi-dimensional Grouping
  const groups = useMemo<SessionGroup[]>(
    () =>
      groupSessions(sessions, viewMode, timelineGroup, {
        noProjectName: t('sessions.noProjectName'),
        unknown: t('common.unknown'),
        timelineToday: t('sessions.timelineToday'),
        timelineYesterday: t('sessions.timelineYesterday'),
      }),
    [sessions, viewMode, timelineGroup, t]
  )

  // Default expand first few groups
  useEffect(() => {
    if (viewMode === 'timeline' && timelineGroup === 'none') return
    setExpandedGroups((prev) => {
      const next = { ...prev }
      groups.forEach((g, idx) => {
        if (next[g.id] === undefined) {
          next[g.id] = idx < 5
        }
      })
      return next
    })
  }, [groups, viewMode, timelineGroup])

  // Apply deep-linked focusSessionId when sessions are loaded or focusSessionId changes
  useEffect(() => {
    if (!focusSessionId) {
      lastAppliedFocusSessionRef.current = null
      expandedGroupForFocusRef.current = null
      clearedFiltersForFocusRef.current = null
      return
    }

    const matched = sessions.find(
      (s) => s.id === focusSessionId || s.session_key === focusSessionId
    )
    if (matched) {
      if (lastAppliedFocusSessionRef.current !== focusSessionId) {
        lastAppliedFocusSessionRef.current = focusSessionId
        setSelectedSession(matched)
      }
      if (expandedGroupForFocusRef.current !== focusSessionId) {
        const containingGroup = groups.find((g) =>
          g.items.some((item) => item.id === matched.id)
        )
        if (containingGroup) {
          expandedGroupForFocusRef.current = focusSessionId
          setExpandedGroups((prev) =>
            prev[containingGroup.id] ? prev : { ...prev, [containingGroup.id]: true }
          )
        }
      }
      return
    }

    // If filters might be hiding the focused session, clear filters once for this focus target
    const hasActiveFilter = Boolean(
      searchQuery || filterHost || filterAgent || filterProject || filterPinned
    )
    if (hasActiveFilter && clearedFiltersForFocusRef.current !== focusSessionId) {
      clearedFiltersForFocusRef.current = focusSessionId
      setSearchQuery('')
      setFilterHost('')
      setFilterAgent('')
      setFilterProject('')
      setFilterPinned(false)
    }
  }, [
    focusSessionId,
    sessions,
    groups,
    searchQuery,
    filterHost,
    filterAgent,
    filterProject,
    filterPinned,
  ])

  const toggleGroup = (groupId: string) => {
    setExpandedGroups((prev) => ({ ...prev, [groupId]: !prev[groupId] }))
  }

  const expandAll = () => {
    const next: Record<string, boolean> = {}
    groups.forEach((g) => {
      next[g.id] = true
    })
    setExpandedGroups(next)
  }

  const collapseAll = () => {
    const next: Record<string, boolean> = {}
    groups.forEach((g) => {
      next[g.id] = false
    })
    setExpandedGroups(next)
  }

  const handleSync = async () => {
    setSyncing(true)
    try {
      const res = await api.syncSessions()
      setToast(
        t('sessions.syncedToast', {
          total: res.total_sessions,
          runtimes: res.runtimes_scanned,
        })
      )
      await loadSessions()
    } catch (e: unknown) {
      setToast(getErrorMessage(e))
    } finally {
      setSyncing(false)
    }
  }

  const handleTogglePin = async (sid: string, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    try {
      const res = await api.toggleSessionPin(sid)
      setSessions((prev) =>
        prev.map((s) => (s.id === sid ? { ...s, is_pinned: res.is_pinned } : s))
      )
      if (selectedSession && selectedSession.id === sid) {
        setSelectedSession({ ...selectedSession, is_pinned: res.is_pinned })
      }
    } catch (e: unknown) {
      setToast(getErrorMessage(e))
    }
  }

  const handleCopyCommand = (cmd: string) => {
    navigator.clipboard.writeText(cmd)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
    setToast(t('sessions.copied'))
  }

  const handleExportMarkdown = () => {
    if (!selectedSession || !transcript) return
    const md = buildSessionMarkdown(selectedSession, transcript)
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = buildSessionExportFilename(selectedSession)
    a.click()
    URL.revokeObjectURL(url)
  }

  const switchViewAndFilter = (mode: ViewMode, filterVal?: string) => {
    handleSelectViewMode(mode)
    if (filterVal) {
      if (mode === 'machine') setFilterHost(filterVal)
      if (mode === 'project') setFilterProject(filterVal)
      if (mode === 'agent') setFilterAgent(filterVal)
    }
  }

  return (
    <div className="container" style={{ paddingBottom: 20 }}>
      <SessionsTopBar
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        filterHost={filterHost}
        onFilterHostChange={setFilterHost}
        filterAgent={filterAgent}
        onFilterAgentChange={setFilterAgent}
        filterProject={filterProject}
        onFilterProjectChange={setFilterProject}
        filterPinned={filterPinned}
        onTogglePinned={() => setFilterPinned(!filterPinned)}
        facets={facets}
        syncing={syncing}
        onSync={handleSync}
      />

      <div className="sessions-split-layout">
        <SessionsSidebar
          sessions={sessions}
          total={total}
          loading={loading}
          groups={groups}
          viewMode={viewMode}
          timelineGroup={timelineGroup}
          expandedGroups={expandedGroups}
          isSearching={searchQuery.trim().length > 0}
          selectedSessionId={selectedSession?.id ?? null}
          onSelectViewMode={handleSelectViewMode}
          onSelectTimelineGroup={handleSelectTimelineGroup}
          onToggleGroup={toggleGroup}
          onExpandAll={expandAll}
          onCollapseAll={collapseAll}
          onSelectSession={setSelectedSession}
          onTogglePin={handleTogglePin}
        />

        <SessionDetailPanel
          selectedSession={selectedSession}
          transcript={transcript}
          loadingTranscript={loadingTranscript}
          copied={copied}
          onSwitchViewAndFilter={switchViewAndFilter}
          onTogglePin={handleTogglePin}
          onExportMarkdown={handleExportMarkdown}
          onCopyCommand={handleCopyCommand}
        />
      </div>
    </div>
  )
}
