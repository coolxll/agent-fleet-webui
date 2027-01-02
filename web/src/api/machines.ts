import { ApiError, apiDelete, apiFetch, apiGet, apiJson, apiPost } from './client'
import type {
  HostSummary,
  Installation,
  InstallationDetail,
  InventoryHost,
  InventoryHostPayload,
  InventoryRawResponse,
  InventorySaveResponse,
  InventoryValidateResponse,
  MachineDetail,
  OperationLog,
  OperationsResponse,
  Runtime,
  SSHTestResult,
  UpgradeTask,
} from './types'

const HERMES_INSTALL_URL =
  'https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh'

function withFallback(primary: string, fallback: string): string {
  return fallback ? `${primary} || ${fallback}` : primary
}

export function getUpdateCommand(
  agent: string,
  pkg?: string | null,
  targetHost?: string | null
): { local: string; remote: string } {
  const npmFallback = pkg ? `npm install -g ${pkg}@latest` : ''
  let cmd = ''
  if (agent === 'claude') cmd = withFallback('claude update', npmFallback)
  else if (agent === 'qoder') cmd = withFallback('qodercli update', npmFallback)
  else if (agent === 'opencode') cmd = withFallback('opencode upgrade', npmFallback)
  else if (agent === 'pi') cmd = withFallback('pi update', npmFallback)
  else if (agent === 'agy') cmd = 'agy update'
  else if (agent === 'hermes')
    cmd = `hermes update || bash -c 'tmp=$(mktemp) && curl -fsSL ${HERMES_INSTALL_URL} -o $tmp && bash $tmp; status=$?; rm -f $tmp; exit $status'`
  else if (agent === 'herdr') cmd = 'herdr update'
  else if (agent === 'paseo') cmd = withFallback('npm install -g @getpaseo/cli@latest', npmFallback)
  else if (pkg) cmd = npmFallback
  else cmd = `npm install -g ${agent}@latest`

  const remote =
    targetHost && targetHost !== 'macbook-air' && targetHost !== 'local-controller'
      ? `ssh ${targetHost} "${cmd}"`
      : cmd
  return { local: cmd, remote }
}

export const machinesApi = {
  runtimes: (enabledOnly = false, includeDisabledHosts = false) => {
    const q = new URLSearchParams()
    if (enabledOnly) q.set('enabled_only', 'true')
    if (includeDisabledHosts) q.set('include_disabled_hosts', 'true')
    const qs = q.toString() ? '?' + q.toString() : ''
    return apiGet<{ runtimes: Runtime[]; stale_after_s: number }>('/runtimes' + qs)
  },
  installations: (params: { runtime_id?: string; agent_id?: string; detected_only?: boolean }) => {
    const q = new URLSearchParams()
    if (params.runtime_id) q.set('runtime_id', params.runtime_id)
    if (params.agent_id) q.set('agent_id', params.agent_id)
    if (params.detected_only) q.set('detected_only', 'true')
    const suffix = q.toString() ? '?' + q.toString() : ''
    return apiGet<{ installations: Installation[] }>('/installations' + suffix)
  },
  installation: (id: string) => apiGet<InstallationDetail>('/installations/' + id),
  setRuntimeEnabled: (id: string, enabled: boolean) =>
    apiPost<{ ok: boolean }>('/runtimes/' + id + '/enabled', { enabled }),
  machine: (hostId: string) => apiGet<MachineDetail>('/machines/' + hostId),
  hosts: (includeDisabled = false) =>
    apiGet<{
      hosts: HostSummary[]
      include_disabled: boolean
    }>('/hosts?include_disabled=' + (includeDisabled ? 'true' : 'false')),
  syncInventory: () => apiPost<{ ok: boolean; hosts_seen?: number }>('/inventory/sync'),
  setHostEnabled: (id: string, enabled: boolean) =>
    apiPost<{ ok: boolean; host?: string }>('/hosts/' + id + '/enabled', { enabled }),
  deleteRuntime: (id: string) => apiDelete<{ ok: boolean; deleted: string }>('/runtimes/' + id),
  upgradeInstallation: (instId: string) =>
    apiPost<UpgradeTask>('/installations/' + instId + '/upgrade'),
  upgradeRuntimeAgent: (runtimeId: string, agentId: string) =>
    apiPost<UpgradeTask>('/runtimes/' + runtimeId + '/agents/' + agentId + '/upgrade'),
  getUpgradeTask: (taskId: string) => apiGet<UpgradeTask>('/upgrades/' + taskId),
  getActiveUpgradeForInstallation: (instId: string) =>
    apiGet<{ active_task: UpgradeTask | null }>('/installations/' + instId + '/upgrade/active'),
  listUpgradeTasks: () => apiGet<{ tasks: UpgradeTask[] }>('/upgrades'),
  upgradeBatch: (installationIds: string[]) =>
    apiPost<{ tasks: UpgradeTask[]; queued: number }>('/upgrades/batch', {
      installation_ids: installationIds,
    }),
  upgradeMachineAll: (hostId: string) =>
    apiPost<{ tasks: UpgradeTask[]; queued: number; host_id: string }>(
      '/machines/' + hostId + '/upgrade-all'
    ),
  upgradeAgentAll: (agentId: string) =>
    apiPost<{ tasks: UpgradeTask[]; queued: number; agent_id: string }>(
      '/agents/' + agentId + '/upgrade-all'
    ),
  upgradeFleetAll: () => apiPost<{ tasks: UpgradeTask[]; queued: number }>('/fleet/upgrade-all'),
  getControllerSSHKey: () =>
    apiGet<{ found: boolean; public_key?: string }>('/inventory/controller-ssh-key'),
  listOperations: (params?: {
    limit?: number
    target_type?: string
    target_id?: string
    status?: string
    operation_type?: string
  }) => {
    const q = new URLSearchParams()
    if (params?.limit) q.set('limit', String(params.limit))
    if (params?.target_type) q.set('target_type', params.target_type)
    if (params?.target_id) q.set('target_id', params.target_id)
    if (params?.status) q.set('status', params.status)
    if (params?.operation_type) q.set('operation_type', params.operation_type)
    const qs = q.toString() ? '?' + q.toString() : ''
    return apiGet<OperationsResponse>('/operations' + qs)
  },
  getOperation: (opId: string) =>
    apiGet<{ operation: OperationLog }>('/operations/' + encodeURIComponent(opId)),
}

export async function getInventoryRaw(): Promise<InventoryRawResponse> {
  return apiJson<InventoryRawResponse>('/inventory/raw')
}

export async function validateInventory(content: string): Promise<InventoryValidateResponse> {
  return apiJson<InventoryValidateResponse>('/inventory/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content }),
  })
}

export async function saveInventoryRaw(content: string): Promise<InventorySaveResponse> {
  return apiJson<InventorySaveResponse>(
    '/inventory/raw',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    },
    { parseDetail: true }
  )
}

export async function listInventoryHosts(): Promise<InventoryHost[]> {
  const data = await apiJson<{ hosts?: InventoryHost[] }>('/inventory/hosts')
  return data.hosts || []
}

export async function getInventoryHost(idOrName: string): Promise<InventoryHost> {
  const data = await apiJson<{ host: InventoryHost }>(
    `/inventory/hosts/${encodeURIComponent(idOrName)}`
  )
  return data.host
}

export async function createInventoryHost(payload: InventoryHostPayload): Promise<InventoryHost> {
  const data = await apiJson<{ host: InventoryHost }>(
    '/inventory/hosts',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    { parseDetail: true }
  )
  return data.host
}

export async function updateInventoryHost(
  idOrName: string,
  payload: InventoryHostPayload
): Promise<InventoryHost> {
  const data = await apiJson<{ host: InventoryHost }>(
    `/inventory/hosts/${encodeURIComponent(idOrName)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    { parseDetail: true }
  )
  return data.host
}

export async function deleteInventoryHost(idOrName: string): Promise<boolean> {
  const path = `/inventory/hosts/${encodeURIComponent(idOrName)}`
  const res = await apiFetch(path, { method: 'DELETE' })
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { detail?: unknown }
    const detail = typeof data.detail === 'string' && data.detail ? data.detail : `HTTP ${res.status}`
    throw new ApiError(detail, res.status, path)
  }
  return true
}

export async function testHostSSH(idOrName: string): Promise<SSHTestResult> {
  return apiJson<SSHTestResult>(
    `/inventory/hosts/${encodeURIComponent(idOrName)}/test-ssh`,
    { method: 'POST' },
    { parseDetail: true }
  )
}

export async function exportInventoryYaml(): Promise<string> {
  const data = await apiJson<{ content?: string }>('/inventory/export-yaml')
  return data.content || ''
}

export async function seedInventoryFromLegacy(): Promise<{ created: number; updated: number }> {
  const data = await apiJson<{ migration?: { created: number; updated: number } }>(
    '/inventory/seed',
    { method: 'POST' }
  )
  return data.migration || { created: 0, updated: 0 }
}

export async function listOperations(params?: {
  limit?: number
  target_type?: string
  target_id?: string
  status?: string
  operation_type?: string
}): Promise<OperationsResponse> {
  return machinesApi.listOperations(params)
}

export async function getOperation(opId: string): Promise<{ operation: OperationLog }> {
  return machinesApi.getOperation(opId)
}
