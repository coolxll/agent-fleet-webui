import { API_BASE, apiGet, apiPost, getApiToken, getErrorMessage } from './client'
import type {
  AttentionSummary,
  NotificationConfig,
  NotificationConfigUpdate,
  SystemVersion,
  TokenCheckResult,
} from './types'

export async function verifyApiToken(tokenToTest?: string): Promise<TokenCheckResult> {
  const token = (tokenToTest !== undefined ? tokenToTest : getApiToken()).trim()
  const headers = new Headers({ 'Content-Type': 'application/json' })
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  try {
    // 1. Probe /api/settings to inspect backend auth requirement
    const settingsRes = await fetch(`${API_BASE}/settings`, { headers })
    if (settingsRes.status === 401) {
      // In strict mode (allow_anonymous_readonly=False), 401 means auth is required and secret is invalid
      return {
        valid: false,
        authRequired: true,
        message: 'Unauthorized: invalid or missing API secret (Strict mode)',
      }
    }

    if (settingsRes.ok) {
      const data = (await settingsRes.json().catch(() => ({}))) as { auth_required?: unknown }
      const authRequired = Boolean(data.auth_required)

      if (!authRequired) {
        return {
          valid: true,
          authRequired: false,
          message: 'Backend does not require authentication (open mode)',
        }
      }

      // Backend auth is enabled; test against lightweight route to check token validity
      const testRes = await fetch(`${API_BASE}/inventory/validate`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ content: '' }),
      })

      if (testRes.status === 401) {
        return {
          valid: false,
          authRequired: true,
          message: 'Unauthorized: invalid API secret',
        }
      }

      if (testRes.ok) {
        return {
          valid: true,
          authRequired: true,
          message: 'API secret verified successfully',
        }
      }
    }
  } catch (err: unknown) {
    return {
      valid: false,
      authRequired: true,
      message: getErrorMessage(err) || 'Connection failed',
    }
  }

  return {
    valid: false,
    authRequired: true,
    message: 'Verification failed',
  }
}

export const settingsApi = {
  verifyToken: (token?: string) => verifyApiToken(token),
  getAttention: (limit = 50) => apiGet<AttentionSummary>('/attention?limit=' + limit),
  getNotificationConfig: () => apiGet<NotificationConfig>('/notifications/config'),
  updateNotificationConfig: (patch: NotificationConfigUpdate) =>
    apiPost<NotificationConfig>('/notifications/config', patch, 'PUT'),
  sendTestWebhook: (payload?: {
    webhook_url?: string
    webhook_secret?: string
    base_url?: string
  }) => apiPost<{ ok: boolean; message: string; event_id?: string }>('/notifications/test-webhook', payload),
  getVersion: () => apiGet<SystemVersion>('/system/version'),
  version: () => apiGet<SystemVersion>('/system/version'),
}

export async function getSystemVersion(): Promise<SystemVersion> {
  return settingsApi.getVersion()
}

export async function getVersion(): Promise<SystemVersion> {
  return settingsApi.getVersion()
}
