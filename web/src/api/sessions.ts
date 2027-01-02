import { apiGet, apiPost } from './client'
import type {
  SessionSummary,
  SessionTranscriptResponse,
  SessionsResponse,
} from './types'

export const sessionsApi = {
  listSessions: (params?: {
    q?: string
    host_name?: string
    agent_id?: string
    project?: string
    pinned_only?: boolean
    limit?: number
    offset?: number
  }) => {
    const sp = new URLSearchParams()
    if (params?.q) sp.set('q', params.q)
    if (params?.host_name) sp.set('host_name', params.host_name)
    if (params?.agent_id) sp.set('agent_id', params.agent_id)
    if (params?.project) sp.set('project', params.project)
    if (params?.pinned_only) sp.set('pinned_only', 'true')
    if (params?.limit) sp.set('limit', String(params.limit))
    if (params?.offset) sp.set('offset', String(params.offset))
    const qs = sp.toString()
    return apiGet<SessionsResponse>('/sessions' + (qs ? '?' + qs : ''))
  },
  syncSessions: () =>
    apiPost<{ ok: boolean; total_sessions: number; runtimes_scanned: number; errors: string[] }>(
      '/sessions/sync'
    ),
  getSession: (sessionId: string) => apiGet<SessionSummary>('/sessions/' + sessionId),
  getSessionTranscript: (sessionId: string) =>
    apiGet<SessionTranscriptResponse>('/sessions/' + sessionId + '/transcript'),
  toggleSessionPin: (sessionId: string) =>
    apiPost<{ ok: boolean; session_id: string; is_pinned: boolean }>(
      '/sessions/' + sessionId + '/pin'
    ),
  getSessionResumeCommand: (sessionId: string) =>
    apiGet<{ session_id: string; resume_command: string }>(
      '/sessions/' + sessionId + '/resume-command'
    ),
}
