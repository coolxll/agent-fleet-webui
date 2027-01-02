import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  API_BASE,
  ApiError,
  api,
  apiFetch,
  apiJson,
  apiRequest,
  clearApiToken,
  deleteInventoryHost,
  fleetApi,
  getSystemVersion,
  getUpdateCommand,
  listOperations,
  machinesApi,
  quotasApi,
  saveInventoryRaw,
  sessionsApi,
  settingsApi,
  usageApi,
} from '../api'

describe('modular api domains', () => {
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(() => {
    clearApiToken()
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    clearApiToken()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('re-exports all domain APIs on the unified api object', () => {
    expect(API_BASE).toBe('/api')
    for (const domain of [fleetApi, machinesApi, sessionsApi, quotasApi, usageApi, settingsApi]) {
      for (const key of Object.keys(domain)) {
        expect(api).toHaveProperty(key)
        expect(typeof api[key as keyof typeof api]).toBe('function')
      }
    }
  })

  it('throws typed ApiError with status and path from apiRequest and apiJson', async () => {
    fetchMock.mockResolvedValueOnce(new Response('Not found', { status: 404 }))
    await expect(apiRequest('/machines/missing')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      path: '/machines/missing',
      message: 'Not found',
    })

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Invalid YAML' }), { status: 422 })
    )
    await expect(saveInventoryRaw('bad: [')).rejects.toBeInstanceOf(ApiError)

    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Invalid YAML' }), { status: 422 })
    )
    await expect(
      apiJson('/inventory/raw', { method: 'POST' }, { parseDetail: true })
    ).rejects.toThrow('Invalid YAML')
  })

  it('apiFetch avoids double-prefixing API_BASE', async () => {
    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 200 }))
    await apiFetch('/api/overview')
    expect(fetchMock).toHaveBeenCalledWith('/api/overview', expect.any(Object))

    fetchMock.mockResolvedValueOnce(new Response('{}', { status: 200 }))
    await apiFetch('/overview')
    expect(fetchMock).toHaveBeenLastCalledWith('/api/overview', expect.any(Object))
  })

  it('serializes query parameters across domain modules', async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ items: [], total: 0, facets: { agents: [], hosts: [], projects: [] } }), { status: 200 }))
    await sessionsApi.listSessions({ q: 'fix', pinned_only: true, limit: 20 })
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions?q=fix&pinned_only=true&limit=20')

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({}), { status: 200 }))
    await usageApi.usage({ days: 7, provider: 'anthropic', include_disabled: true })
    expect(fetchMock.mock.calls[1][0]).toBe('/api/usage?days=7&provider=anthropic&include_disabled=true')

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ operations: [], total: 0 }), { status: 200 }))
    await listOperations({ limit: 10, status: 'failed' })
    expect(fetchMock.mock.calls[2][0]).toBe('/api/operations?limit=10&status=failed')
  })

  it('handles 204 empty response in deleteInventoryHost and version alias', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))
    await expect(deleteInventoryHost('box 1')).resolves.toBe(true)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/inventory/hosts/box%201')

    const ver = { version: '1.0.0', commit: 'abc', commit_short: 'abc', build_time: null, is_release: true }
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(ver), { status: 200 }))
    await expect(getSystemVersion()).resolves.toEqual(ver)
  })

  it('builds local and remote update commands', () => {
    expect(getUpdateCommand('claude', '@anthropic-ai/claude-code', 'macbook-air')).toEqual({
      local: 'claude update || npm install -g @anthropic-ai/claude-code@latest',
      remote: 'claude update || npm install -g @anthropic-ai/claude-code@latest',
    })
    expect(getUpdateCommand('agy', null, 'wujie')).toEqual({
      local: 'agy update',
      remote: 'ssh wujie "agy update"',
    })
  })
})
