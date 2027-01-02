import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearApiToken, setApiToken } from '../api'
import { taskApi } from '../taskApi'
import { getDaemons, getHerdr, getPaseo, refreshDaemons, refreshHerdr, refreshPaseo } from '../daemonApi'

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

describe('taskApi & daemonApi', () => {
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.stubGlobal('localStorage', createMemoryStorage())
    clearApiToken()
    setApiToken('test-bearer')
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    clearApiToken()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  describe('taskApi', () => {
    it('lists local tasks and encodes GitHub board repo parameter', async () => {
      fetchMock
        .mockResolvedValueOnce(new Response(JSON.stringify({ tasks: [] }), { status: 200 }))
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({
              ok: true,
              repo: 'org/my-repo',
              issues: [],
              pull_requests: [],
              actions: [],
              counts: { total_issues: 0, open_issues: 0, open_prs: 0, actions_count: 0 },
            }),
            { status: 200 }
          )
        )

      const listRes = await taskApi.list()
      expect(listRes.tasks).toEqual([])
      expect(fetchMock.mock.calls[0][0]).toBe('/api/tasks')

      const ghRes = await taskApi.getGitHubBoard('org/my-repo')
      expect(ghRes.repo).toBe('org/my-repo')
      expect(fetchMock.mock.calls[1][0]).toBe('/api/tasks/github/board?repo=org%2Fmy-repo')
    })

    it('falls back to GET /:id when /:id/recovery fails', async () => {
      const recoveryInfo = {
        task_id: 't-1',
        task_title: 'T1',
        task_status: 'waiting',
        stage_id: 's-1',
        stage_status: 'blocked',
        target_host: 'h1',
        runtime_id: 'rt-1',
        agent_id: 'codex',
        project_path: '/p',
        working_directory: '/p',
        last_updated_at: '2026-01-01T00:00:00Z',
        execution_phase: 'blocked',
        reason_category: 'interactive_blocked',
        reason_message: 'Waiting for approval',
        native_session_id: null,
        session_id: null,
        herdr_pane: null,
        paseo_location: null,
        session_locator: {
          native_session_id: null,
          has_native_session: false,
          session_id: null,
          herdr_pane: null,
          paseo_location: null,
        },
        safety_check: {
          is_active: false,
          safe_to_retry: true,
          active_task_id: null,
          active_stage_id: null,
          message: 'clear',
        },
        is_process_active: false,
        safe_to_retry: true,
        can_resume: false,
        can_retry: true,
      }

      fetchMock
        .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ id: 't-1', recovery_info: recoveryInfo }), { status: 200 })
        )

      const info = await taskApi.getRecoveryInfo('t-1')
      expect(info?.reason_category).toBe('interactive_blocked')
      expect(fetchMock).toHaveBeenCalledTimes(2)
    })

    it('surfaces structured error detail strings on non-OK responses', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Duplicate title' }), { status: 400 })
      )

      await expect(
        taskApi.create({ title: 'Dup', goal: '', project_path: '', status: 'todo' })
      ).rejects.toThrow('Duplicate title')
    })

    it('posts rerun action to the expected endpoint', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true, message: 'queued' }), { status: 200 })
      )

      const res = await taskApi.rerunGitHubAction(42, 'org/repo')
      expect(res.ok).toBe(true)
      const [url, init] = fetchMock.mock.calls[0]
      expect(url).toBe('/api/tasks/github/actions/42/rerun?repo=org%2Frepo')
      expect(init.method).toBe('POST')
    })
  })

  describe('daemonApi', () => {
    it('fetches and refreshes daemons, paseo, and herdr endpoints', async () => {
      fetchMock
        .mockResolvedValueOnce(new Response(JSON.stringify({ paseo: [], herdr: [] }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ paseo: [], herdr: [] }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ items: [] }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ items: [] }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ items: [] }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ items: [] }), { status: 200 }))

      await getDaemons('rt/1')
      expect(fetchMock.mock.calls[0][0]).toBe('/api/daemons?runtime_id=rt%2F1')

      await refreshDaemons(['rt-1'], ['herdr'])
      expect(fetchMock.mock.calls[1][0]).toBe('/api/daemons/refresh')
      expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
        runtime_ids: ['rt-1'],
        services: ['herdr'],
      })

      await getPaseo()
      expect(fetchMock.mock.calls[2][0]).toBe('/api/paseo')

      await refreshPaseo(['rt-1'])
      expect(fetchMock.mock.calls[3][0]).toBe('/api/paseo/refresh')

      await getHerdr('rt-2')
      expect(fetchMock.mock.calls[4][0]).toBe('/api/herdr?runtime_id=rt-2')

      await refreshHerdr(['rt-2'])
      expect(fetchMock.mock.calls[5][0]).toBe('/api/herdr/refresh')
    })

    it('throws HTTP status error on failed daemon requests', async () => {
      fetchMock.mockResolvedValueOnce(new Response('Server Error', { status: 502 }))
      await expect(getDaemons()).rejects.toThrow('Daemon request failed (502)')
    })
  })
})
