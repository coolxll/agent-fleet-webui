import type { NotificationConfigUpdate } from '../../api'

export type SettingsTabKey = 'inventory' | 'schedule' | 'data'

export interface StatusBanner {
  type: 'ok' | 'err'
  text: string
}

export const MASKED_SECRET_SENTINEL = '******'
export const DEFAULT_WEBHOOK_BASE_URL = 'http://localhost:8000'

export function isUnauthorizedError(errMsg: string): boolean {
  return errMsg.includes('401') || errMsg.toLowerCase().includes('unauthorized')
}

export function buildFleetExportFilename(now: Date = new Date()): string {
  return 'agent-fleet-' + now.toISOString().slice(0, 19).replace(/[:T]/g, '-') + '.json'
}

export function buildWebhookUpdatePayload(input: {
  webhookEnabled: boolean
  webhookUrl: string
  webhookSecret: string
  webhookBaseUrl: string
}): NotificationConfigUpdate {
  return {
    webhook_enabled: input.webhookEnabled,
    webhook_url: input.webhookUrl.trim() || null,
    webhook_secret: input.webhookSecret,
    base_url: input.webhookBaseUrl.trim() || null,
  }
}

export function buildWebhookTestPayload(input: {
  webhookUrl: string
  webhookSecret: string
  webhookBaseUrl: string
}): {
  webhook_url?: string
  webhook_secret?: string
  base_url?: string
} {
  return {
    webhook_url: input.webhookUrl.trim() || undefined,
    webhook_secret:
      input.webhookSecret && input.webhookSecret !== MASKED_SECRET_SENTINEL
        ? input.webhookSecret.trim()
        : undefined,
    base_url: input.webhookBaseUrl.trim() || undefined,
  }
}

export function formatRunStarted(started?: string | null): string {
  if (!started) return '—'
  return started.slice(5, 19).replace('T', ' ')
}

export function getRunStatusTagClass(status: string): 'ok' | 'bad' | 'warn' {
  if (status === 'completed') return 'ok'
  if (status === 'failed') return 'bad'
  return 'warn'
}
