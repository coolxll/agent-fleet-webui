import { apiGet, apiPost } from './client'
import type { UsageSummary, UsageSyncResponse } from './types'

export const usageApi = {
  usage: (params?: {
    days?: number
    runtime_id?: string
    host?: string
    provider?: string
    model?: string
    agent?: string
    include_disabled?: boolean
  }) => {
    const q = new URLSearchParams()
    if (params?.days !== undefined) q.set('days', String(params.days))
    if (params?.runtime_id) q.set('runtime_id', params.runtime_id)
    if (params?.host) q.set('host', params.host)
    if (params?.provider) q.set('provider', params.provider)
    if (params?.model) q.set('model', params.model)
    if (params?.agent) q.set('agent', params.agent)
    if (params?.include_disabled) q.set('include_disabled', 'true')
    const qs = q.toString()
    return apiGet<UsageSummary>('/usage' + (qs ? '?' + qs : ''))
  },
  syncUsage: (payload?: { days?: number; runtime_ids?: string[]; include_disabled?: boolean }) =>
    apiPost<UsageSyncResponse>('/usage/sync', payload || {}),
}
