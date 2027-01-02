import { apiDelete, apiGet, apiJson, apiPost } from './client'
import type {
  AntigravitySettingsResponse,
  ImportedQuotaAccount,
  MagpieQuotaSource,
  QuotaCollectionSettings,
  QuotaProviderInfo,
  QuotasResponse,
} from './types'

export const quotasApi = {
  quotas: (includeDisabledHosts = false) => {
    const qs = includeDisabledHosts ? '?include_disabled_hosts=true' : ''
    return apiGet<QuotasResponse>('/quotas' + qs)
  },
  quotaProviders: () => apiGet<{ providers: QuotaProviderInfo[] }>('/quota-providers'),
  quotaAccounts: () => apiGet<{ accounts: ImportedQuotaAccount[] }>('/quota-accounts'),
  magpieQuotaAccounts: () => apiGet<MagpieQuotaSource>('/quota-sources/magpie'),
  linkMagpieQuotaAccount: (source_account_id: string) =>
    apiPost<ImportedQuotaAccount>('/quota-sources/magpie/link', { source_account_id }),
  quotaCollection: () => apiGet<QuotaCollectionSettings>('/quota-collection'),
  setQuotaCollection: (settings: QuotaCollectionSettings) =>
    apiPost<QuotaCollectionSettings>('/quota-collection', settings, 'PUT'),
  addQuotaAccount: (payload: { provider: string; credential: string; label?: string }) =>
    apiPost<ImportedQuotaAccount>('/quota-accounts', payload),
  refreshQuotaAccount: (id: string) =>
    apiPost<ImportedQuotaAccount>('/quota-accounts/' + id + '/refresh'),
  deleteQuotaAccount: (id: string) => apiDelete<{ ok: boolean }>('/quota-accounts/' + id),
}

export async function getAntigravityQuotaSettings(): Promise<AntigravitySettingsResponse> {
  return apiJson<AntigravitySettingsResponse>('/quota-settings/antigravity')
}

export async function updateAntigravityQuotaSettings(
  secrets: Record<string, string>
): Promise<AntigravitySettingsResponse> {
  return apiJson<AntigravitySettingsResponse>(
    '/quota-settings/antigravity',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ secrets }),
    },
    { parseDetail: true }
  )
}
