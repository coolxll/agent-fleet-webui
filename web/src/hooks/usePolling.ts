import { useEffect, useRef } from 'react'

export type VisibilityTarget = {
  readonly visibilityState: string
  addEventListener: (type: 'visibilitychange', listener: () => void) => void
  removeEventListener: (type: 'visibilitychange', listener: () => void) => void
}

export type UsePollingOptions = {
  /** Whether polling is active. Defaults to `true`. */
  enabled?: boolean
  /** Invoke callback immediately when polling starts (if visible). Defaults to `false`. */
  immediate?: boolean
  /** Pause polling ticks while the document is hidden. Defaults to `true`. */
  pauseWhenHidden?: boolean
  /** Trigger an immediate refresh when the document transitions from hidden to visible. Defaults to `false`. */
  refreshOnVisible?: boolean
  /** Optional error callback when the polling callback throws or rejects. */
  onError?: (error: unknown) => void
  /** Optional visibility event source (defaults to global `document`). */
  visibilityTarget?: VisibilityTarget | null
}

export type PollingController = {
  start: () => void
  stop: () => void
  trigger: () => boolean
  isRunning: () => boolean
  isInFlight: () => boolean
}

function isPromiseLike(value: unknown): value is PromiseLike<unknown> {
  return (
    value !== null &&
    (typeof value === 'object' || typeof value === 'function') &&
    'then' in value &&
    typeof (value as { then?: unknown }).then === 'function'
  )
}

/**
 * Pure, DOM-safe polling scheduler with overlap guard, visibility pause,
 * optional refresh-on-visible, and clean teardown.
 */
export function createPollingController(
  callback: () => unknown | Promise<unknown>,
  intervalMs: number,
  options: UsePollingOptions = {}
): PollingController {
  const {
    enabled = true,
    immediate = false,
    pauseWhenHidden = true,
    refreshOnVisible = false,
    onError,
    visibilityTarget,
  } = options

  const target: VisibilityTarget | null =
    visibilityTarget !== undefined
      ? visibilityTarget
      : typeof document !== 'undefined'
        ? document
        : null

  let timer: ReturnType<typeof setInterval> | null = null
  let running = false
  let disposed = false
  let inFlight = false
  let wasHidden = false
  let listeningVisibility = false

  const isHidden = (): boolean => Boolean(pauseWhenHidden && target && target.visibilityState === 'hidden')

  const clearTimer = (): void => {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  const trigger = (): boolean => {
    if (!running || disposed || inFlight || isHidden()) {
      return false
    }
    inFlight = true
    try {
      const result = callback()
      if (isPromiseLike(result)) {
        void Promise.resolve(result)
          .catch((err: unknown) => {
            onError?.(err)
          })
          .finally(() => {
            inFlight = false
          })
      } else {
        inFlight = false
      }
    } catch (err: unknown) {
      inFlight = false
      onError?.(err)
    }
    return true
  }

  const scheduleTimer = (): void => {
    if (!running || disposed || timer !== null || isHidden()) return
    if (!Number.isFinite(intervalMs) || intervalMs <= 0) return
    timer = setInterval(() => {
      trigger()
    }, intervalMs)
  }

  const handleVisibilityChange = (): void => {
    if (!running || disposed) return
    if (isHidden()) {
      wasHidden = true
      clearTimer()
    } else {
      const shouldRefresh = wasHidden && refreshOnVisible
      wasHidden = false
      clearTimer()
      if (shouldRefresh) {
        trigger()
      }
      scheduleTimer()
    }
  }

  const start = (): void => {
    if (disposed || running || !enabled) return
    if (!Number.isFinite(intervalMs) || intervalMs <= 0) return
    running = true

    if (pauseWhenHidden && target) {
      target.addEventListener('visibilitychange', handleVisibilityChange)
      listeningVisibility = true
    }

    if (isHidden()) {
      wasHidden = true
      return
    }

    if (immediate) {
      trigger()
    }
    scheduleTimer()
  }

  const stop = (): void => {
    running = false
    disposed = true
    clearTimer()
    if (listeningVisibility && target) {
      target.removeEventListener('visibilitychange', handleVisibilityChange)
      listeningVisibility = false
    }
  }

  return {
    start,
    stop,
    trigger,
    isRunning: () => running,
    isInFlight: () => inFlight,
  }
}

/**
 * Zero-dependency React polling hook with overlap guard, visibility pause,
 * optional refresh-on-visible, and clean unmount teardown.
 */
export function usePolling(
  callback: () => unknown | Promise<unknown>,
  intervalMs: number,
  options: UsePollingOptions = {}
): void {
  const {
    enabled = true,
    immediate = false,
    pauseWhenHidden = true,
    refreshOnVisible = false,
    onError,
  } = options

  const callbackRef = useRef(callback)
  const onErrorRef = useRef(onError)

  callbackRef.current = callback
  onErrorRef.current = onError

  useEffect(() => {
    if (!enabled || !Number.isFinite(intervalMs) || intervalMs <= 0) {
      return
    }
    const controller = createPollingController(
      () => callbackRef.current(),
      intervalMs,
      {
        enabled,
        immediate,
        pauseWhenHidden,
        refreshOnVisible,
        onError: (err) => onErrorRef.current?.(err),
      }
    )
    controller.start()
    return () => {
      controller.stop()
    }
  }, [intervalMs, enabled, immediate, pauseWhenHidden, refreshOnVisible])
}
