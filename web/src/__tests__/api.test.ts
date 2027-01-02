import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  AUTH_REQUIRED_EVENT,
  TOKEN_STORAGE_KEY,
  api,
  authFetch,
  clearApiToken,
  getApiToken,
  getErrorMessage,
  setApiToken,
  verifyApiToken,
} from '../api'

function createMemoryStorage(): Storage {
  const store = new Map<string, string>()
  return {
    get length() {
      return store.size
    },
    clear: () => store.clear(),
    getItem: (key: string) => store.get(key) ?? null,
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    removeItem: (key: string) => {
      store.delete(key)
    },
    setItem: (key: string, value: string) => {
      store.set(key, value)
    },
  }
}

describe('api client', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  let storage: Storage

  beforeEach(() => {
    storage = createMemoryStorage()
    vi.stubGlobal('localStorage', storage)
    clearApiToken()

    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    clearApiToken()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  describe('token storage', () => {
    it('stores, trims, retrieves, and clears API token', () => {
      expect(getApiToken()).toBe('')

      setApiToken('  secret-token-123  ')
      expect(getApiToken()).toBe('secret-token-123')
      expect(storage.getItem(TOKEN_STORAGE_KEY)).toBe('secret-token-123')

      clearApiToken()
      expect(getApiToken()).toBe('')
      expect(storage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
    })
  })

  describe('authFetch', () => {
    it('attaches Bearer Authorization header when token is configured', async () => {
      setApiToken('my-token')
      fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }))

      await authFetch('/api/overview')

      expect(fetchMock).toHaveBeenCalledTimes(1)
      const [url, init] = fetchMock.mock.calls[0]
      expect(url).toBe('/api/overview')
      const headers = new Headers(init?.headers)
      expect(headers.get('Authorization')).toBe('Bearer my-token')
    })

    it('preserves explicit Authorization header without overwriting', async () => {
      setApiToken('default-token')
      fetchMock.mockResolvedValueOnce(new Response('{}', { status: 200 }))

      await authFetch('/api/overview', {
        headers: { Authorization: 'Bearer custom-token' },
      })

      const [, init] = fetchMock.mock.calls[0]
      const headers = new Headers(init?.headers)
      expect(headers.get('Authorization')).toBe('Bearer custom-token')
    })

    it('omits Authorization header when no token is set', async () => {
      fetchMock.mockResolvedValueOnce(new Response('{}', { status: 200 }))

      await authFetch('/api/overview')

      const [, init] = fetchMock.mock.calls[0]
      const headers = new Headers(init?.headers)
      expect(headers.has('Authorization')).toBe(false)
    })

    it('dispatches AUTH_REQUIRED_EVENT on 401 responses when window is present', async () => {
      const dispatchEvent = vi.fn()
      vi.stubGlobal('window', { dispatchEvent })

      fetchMock.mockResolvedValueOnce(new Response('Unauthorized', { status: 401 }))

      const res = await authFetch('/api/runtimes')
      expect(res.status).toBe(401)
      expect(dispatchEvent).toHaveBeenCalledTimes(1)
      const evt = dispatchEvent.mock.calls[0][0] as CustomEvent
      expect(evt.type).toBe(AUTH_REQUIRED_EVENT)
      expect(evt.detail).toMatchObject({ status: 401, url: '/api/runtimes' })
    })
  })

  describe('api methods & error handling', () => {
    it('parses JSON response on GET success', async () => {
      const payload = { agents: [{ id: 'claude', name: 'Claude', config_supported: true }] }
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify(payload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      )

      const result = await api.agents()
      expect(result).toEqual(payload)
      expect(fetchMock).toHaveBeenCalledWith('/api/agents', expect.any(Object))
    })

    it('sends JSON body on POST and returns parsed response', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ run_id: 'run-1', total: 3 }), { status: 200 })
      )

      const result = await api.startScan(['rt-1', 'rt-2'])
      expect(result).toEqual({ run_id: 'run-1', total: 3 })

      const [url, init] = fetchMock.mock.calls[0]
      expect(url).toBe('/api/scan')
      expect(init.method).toBe('POST')
      expect(JSON.parse(init.body)).toEqual({ runtime_ids: ['rt-1', 'rt-2'], all: false })
    })

    it('throws error containing server message on non-OK HTTP status', async () => {
      fetchMock.mockResolvedValueOnce(new Response('Backend failure', { status: 500 }))

      await expect(api.overview()).rejects.toThrow('Backend failure')
    })

    it('falls back to status message when error body is empty', async () => {
      fetchMock.mockResolvedValueOnce(new Response('', { status: 503 }))

      await expect(api.deleteRuntime('rt-9')).rejects.toThrow('DELETE /runtimes/rt-9 failed: 503')
    })
  })

  describe('verifyApiToken', () => {
    it('returns valid=true, authRequired=false in open mode', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ auth_required: false }), { status: 200 })
      )

      const res = await verifyApiToken('')
      expect(res.valid).toBe(true)
      expect(res.authRequired).toBe(false)
    })

    it('returns valid=false, authRequired=true on strict 401', async () => {
      fetchMock.mockResolvedValueOnce(new Response('Unauthorized', { status: 401 }))

      const res = await verifyApiToken('bad-token')
      expect(res.valid).toBe(false)
      expect(res.authRequired).toBe(true)
    })

    it('verifies token via /api/inventory/validate when auth_required is true', async () => {
      fetchMock
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ auth_required: true }), { status: 200 })
        )
        .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }))

      const res = await verifyApiToken('good-token')
      expect(res.valid).toBe(true)
      expect(res.authRequired).toBe(true)
      expect(fetchMock).toHaveBeenCalledTimes(2)
    })

    it('returns valid=false on network error', async () => {
      fetchMock.mockRejectedValueOnce(new Error('Network down'))

      const res = await verifyApiToken('tok')
      expect(res.valid).toBe(false)
      expect(res.message).toBe('Network down')
    })
  })

  describe('getErrorMessage', () => {
    it('extracts message from Error, plain object, and primitive values', () => {
      expect(getErrorMessage(new Error('boom'))).toBe('boom')
      expect(getErrorMessage({ message: 'obj error' })).toBe('obj error')
      expect(getErrorMessage('raw text')).toBe('raw text')
      expect(getErrorMessage(42)).toBe('42')
    })
  })
})
