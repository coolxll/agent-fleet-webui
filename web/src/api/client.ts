export const API_BASE = '/api'
export const TOKEN_STORAGE_KEY = 'agent_fleet_api_token'
export const AUTH_REQUIRED_EVENT = 'agent_fleet_auth_required'

export class ApiError extends Error {
  readonly status: number
  readonly path?: string
  readonly body?: string

  constructor(message: string, status: number, path?: string, body?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.path = path
    this.body = body
  }
}

export function getErrorMessage(err: unknown): string {
  if (err instanceof Error) return err.message || String(err)
  if (typeof err === 'object' && err !== null && 'message' in err) {
    const msg = (err as { message?: unknown }).message
    if (typeof msg === 'string' && msg) return msg
  }
  return String(err)
}

let inMemoryToken = ''
try {
  inMemoryToken =
    (typeof localStorage !== 'undefined' ? localStorage.getItem(TOKEN_STORAGE_KEY) : '') || ''
} catch {
  // LocalStorage might be disabled in certain restricted environments
}

export function getApiToken(): string {
  if (inMemoryToken) return inMemoryToken
  try {
    if (typeof localStorage !== 'undefined') {
      const stored = localStorage.getItem(TOKEN_STORAGE_KEY)
      if (stored) {
        inMemoryToken = stored
        return stored
      }
    }
  } catch {
    // ignore
  }
  return ''
}

export function setApiToken(token: string): void {
  inMemoryToken = token.trim()
  try {
    if (typeof localStorage !== 'undefined') {
      if (inMemoryToken) {
        localStorage.setItem(TOKEN_STORAGE_KEY, inMemoryToken)
      } else {
        localStorage.removeItem(TOKEN_STORAGE_KEY)
      }
    }
  } catch {
    // ignore
  }
}

export function clearApiToken(): void {
  setApiToken('')
}

export async function authFetch(
  input: RequestInfo | URL,
  init?: RequestInit
): Promise<Response> {
  const token = getApiToken()
  const headers = new Headers(init?.headers)

  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const response = await fetch(input, {
    ...init,
    headers,
  })

  if (response.status === 401) {
    if (typeof window !== 'undefined' && window.dispatchEvent) {
      window.dispatchEvent(
        new CustomEvent(AUTH_REQUIRED_EVENT, {
          detail: {
            status: 401,
            url:
              typeof input === 'string'
                ? input
                : input instanceof URL
                  ? input.toString()
                  : input.url,
            message: 'Unauthorized: invalid or missing API secret',
          },
        })
      )
    }
  }

  return response
}

export const fetchWithAuth = authFetch

function resolveApiUrl(path: string): string {
  if (path.startsWith('http://') || path.startsWith('https://') || path.startsWith(API_BASE + '/') || path === API_BASE) {
    return path
  }
  return API_BASE + (path.startsWith('/') ? path : '/' + path)
}

export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  return authFetch(resolveApiUrl(path), init)
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase()
  const res = await apiFetch(path, init)
  if (!res.ok) {
    const text = await res.text()
    throw new ApiError(text || `${method} ${path} failed: ${res.status}`, res.status, path, text)
  }
  return (await res.json()) as T
}

export async function apiJson<T>(
  path: string,
  init?: RequestInit,
  options?: { parseDetail?: boolean }
): Promise<T> {
  const res = await apiFetch(path, init)
  if (!res.ok) {
    if (options?.parseDetail) {
      const data = (await res.json().catch(() => ({}))) as { detail?: unknown }
      const detail = typeof data.detail === 'string' && data.detail ? data.detail : `HTTP ${res.status}`
      throw new ApiError(detail, res.status, path)
    }
    throw new ApiError(`HTTP ${res.status}`, res.status, path)
  }
  return (await res.json()) as T
}

export async function apiGet<T>(path: string): Promise<T> {
  return apiRequest<T>(path)
}

export async function apiPost<T>(path: string, body?: unknown, method = 'POST'): Promise<T> {
  return apiRequest<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  })
}

export async function apiDelete<T>(path: string): Promise<T> {
  return apiRequest<T>(path, { method: 'DELETE' })
}
