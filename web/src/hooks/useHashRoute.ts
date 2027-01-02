import { useCallback, useEffect, useRef, useState } from 'react'

export const ACTIVE_TABS = [
  'machines',
  'agents',
  'daemons',
  'sessions',
  'tasks',
  'quotas',
  'usage',
  'matrix',
] as const

export type ActiveTab = (typeof ACTIVE_TABS)[number]

export type HashRouteParams = Record<string, string>

export interface HashRoute {
  tab: ActiveTab
  params: HashRouteParams
}

export const ACTIVE_TAB_STORAGE_KEY = 'agent_fleet_active_tab'
export const DEFAULT_TAB: ActiveTab = 'machines'

const TAB_ALIASES: Record<string, ActiveTab> = {
  paseo: 'daemons',
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value)
  } catch {
    return value
  }
}

function safeGetStorage(key: string): string | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage.getItem(key) : null
  } catch {
    return null
  }
}

function safeSetStorage(key: string, value: string): void {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(key, value)
    }
  } catch {
    // ignore storage errors (e.g. private browsing / quota exceeded)
  }
}

export function normalizeTab(raw: string | null | undefined): ActiveTab | null {
  if (!raw) return null
  const cleaned = raw.trim().toLowerCase()
  if (!cleaned) return null
  if (cleaned in TAB_ALIASES) {
    return TAB_ALIASES[cleaned]
  }
  if ((ACTIVE_TABS as readonly string[]).includes(cleaned)) {
    return cleaned as ActiveTab
  }
  return null
}

export function sanitizeRouteParams(
  params?: Record<string, string | null | undefined>
): HashRouteParams {
  const clean: HashRouteParams = {}
  if (!params) return clean
  for (const [key, value] of Object.entries(params)) {
    const trimmedKey = key.trim()
    if (!trimmedKey || typeof value !== 'string' || value.length === 0) continue
    clean[trimmedKey] = value
  }
  return clean
}

/**
 * Parse a URL hash string such as `#machines?host=h1`, `#tasks?task=t2`,
 * `#sessions?id=s3`, or `#paseo` into a normalized HashRoute.
 * Returns `null` when the hash is empty, unknown, or malformed.
 */
export function parseHashRoute(hash: string | null | undefined): HashRoute | null {
  if (!hash) return null
  let stripped = hash.trim()
  if (stripped.startsWith('#')) {
    stripped = stripped.slice(1)
  }
  if (stripped.startsWith('/')) {
    stripped = stripped.slice(1)
  }
  if (!stripped) return null

  const queryIndex = stripped.indexOf('?')
  const tabSegment = queryIndex >= 0 ? stripped.slice(0, queryIndex) : stripped
  const querySegment = queryIndex >= 0 ? stripped.slice(queryIndex + 1) : ''

  const tab = normalizeTab(tabSegment)
  if (!tab) return null

  const params: HashRouteParams = {}
  if (querySegment) {
    for (const pair of querySegment.split('&')) {
      if (!pair) continue
      const eqIndex = pair.indexOf('=')
      if (eqIndex <= 0) continue
      const rawKey = pair.slice(0, eqIndex)
      const rawValue = pair.slice(eqIndex + 1)
      const decodedKey = safeDecode(rawKey).trim()
      const decodedValue = safeDecode(rawValue)
      if (decodedKey && decodedValue.length > 0) {
        params[decodedKey] = decodedValue
      }
    }
  }

  return { tab, params }
}

/**
 * Serialize a tab and optional query params into a canonical hash string
 * (e.g. `#machines?host=h1` or `#daemons`).
 */
export function serializeHashRoute(
  tab: ActiveTab | string,
  params?: Record<string, string | null | undefined>
): string {
  const normalizedTab = normalizeTab(tab) ?? DEFAULT_TAB
  const cleanParams = sanitizeRouteParams(params)
  const entries = Object.entries(cleanParams)
  if (entries.length === 0) {
    return `#${normalizedTab}`
  }
  const query = entries
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
    .join('&')
  return `#${normalizedTab}?${query}`
}

/**
 * Resolve the initial route: valid URL hash takes priority, falling back to
 * persisted localStorage tab, and finally DEFAULT_TAB ('machines').
 */
export function resolveInitialRoute(
  hash?: string | null,
  savedTab?: string | null
): HashRoute {
  const fromHash = parseHashRoute(hash)
  if (fromHash) return fromHash

  const fromStorage = normalizeTab(savedTab)
  if (fromStorage) {
    return { tab: fromStorage, params: {} }
  }

  return { tab: DEFAULT_TAB, params: {} }
}

function isSameRoute(a: HashRoute, b: HashRoute): boolean {
  if (a.tab !== b.tab) return false
  const aKeys = Object.keys(a.params)
  const bKeys = Object.keys(b.params)
  if (aKeys.length !== bKeys.length) return false
  return aKeys.every((key) => a.params[key] === b.params[key])
}

export interface UseHashRouteResult {
  route: HashRoute
  tab: ActiveTab
  params: HashRouteParams
  navigate: (
    nextTab: ActiveTab | string,
    nextParams?: Record<string, string | null | undefined>
  ) => void
  setParams: (nextParams: Record<string, string | null | undefined>) => void
}

export function useHashRoute(): UseHashRouteResult {
  const [route, setRoute] = useState<HashRoute>(() => {
    const initialHash = typeof window !== 'undefined' ? window.location.hash : ''
    const savedTab = safeGetStorage(ACTIVE_TAB_STORAGE_KEY)
    return resolveInitialRoute(initialHash, savedTab)
  })

  // Capture initial fallback tab so navigating Back to an empty hash restores it
  const initialFallbackTabRef = useRef<ActiveTab>(route.tab)

  // Keep localStorage aligned with current active tab
  useEffect(() => {
    safeSetStorage(ACTIVE_TAB_STORAGE_KEY, route.tab)
  }, [route.tab])

  // Sync route state with browser Back/Forward and pasted hash deep-links
  useEffect(() => {
    if (typeof window === 'undefined') return

    const handleHashChange = () => {
      const currentHash = window.location.hash
      const trimmed = currentHash.replace(/^#\/?/, '').trim()
      if (!trimmed) {
        const fallbackRoute: HashRoute = { tab: initialFallbackTabRef.current, params: {} }
        safeSetStorage(ACTIVE_TAB_STORAGE_KEY, fallbackRoute.tab)
        setRoute((prev) => (isSameRoute(prev, fallbackRoute) ? prev : fallbackRoute))
        return
      }

      const parsed = parseHashRoute(currentHash)
      if (parsed) {
        safeSetStorage(ACTIVE_TAB_STORAGE_KEY, parsed.tab)
        setRoute((prev) => (isSameRoute(prev, parsed) ? prev : parsed))
      }
    }

    window.addEventListener('hashchange', handleHashChange)
    return () => {
      window.removeEventListener('hashchange', handleHashChange)
    }
  }, [])

  const navigate = useCallback(
    (
      nextTab: ActiveTab | string,
      nextParams?: Record<string, string | null | undefined>
    ) => {
      const normalizedTab = normalizeTab(nextTab) ?? DEFAULT_TAB
      const cleanParams = sanitizeRouteParams(nextParams)
      const nextRoute: HashRoute = { tab: normalizedTab, params: cleanParams }
      const nextHash = serializeHashRoute(normalizedTab, cleanParams)

      safeSetStorage(ACTIVE_TAB_STORAGE_KEY, normalizedTab)
      setRoute((prev) => (isSameRoute(prev, nextRoute) ? prev : nextRoute))

      if (typeof window !== 'undefined' && window.location.hash !== nextHash) {
        window.location.hash = nextHash
      }
    },
    []
  )

  const setParams = useCallback(
    (nextParams: Record<string, string | null | undefined>) => {
      navigate(route.tab, nextParams)
    },
    [navigate, route.tab]
  )

  return {
    route,
    tab: route.tab,
    params: route.params,
    navigate,
    setParams,
  }
}
