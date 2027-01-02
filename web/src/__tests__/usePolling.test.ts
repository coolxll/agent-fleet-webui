import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPollingController, type VisibilityTarget } from '../hooks/usePolling'

class MockVisibilityTarget implements VisibilityTarget {
  visibilityState: 'visible' | 'hidden'
  private listeners = new Set<() => void>()

  constructor(initial: 'visible' | 'hidden' = 'visible') {
    this.visibilityState = initial
  }

  addEventListener(_type: 'visibilitychange', listener: () => void): void {
    this.listeners.add(listener)
  }

  removeEventListener(_type: 'visibilitychange', listener: () => void): void {
    this.listeners.delete(listener)
  }

  setState(next: 'visible' | 'hidden'): void {
    this.visibilityState = next
    for (const listener of this.listeners) {
      listener()
    }
  }

  get listenerCount(): number {
    return this.listeners.size
  }
}

describe('createPollingController', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('polls on interval and stops cleanly on teardown', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('visible')
    const controller = createPollingController(cb, 1000, { visibilityTarget: vis })

    controller.start()
    expect(controller.isRunning()).toBe(true)
    expect(cb).toHaveBeenCalledTimes(0)

    vi.advanceTimersByTime(3500)
    expect(cb).toHaveBeenCalledTimes(3)

    controller.stop()
    expect(controller.isRunning()).toBe(false)
    expect(vis.listenerCount).toBe(0)

    vi.advanceTimersByTime(5000)
    expect(cb).toHaveBeenCalledTimes(3)
  })

  it('respects enabled=false and non-positive intervals', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('visible')

    const disabled = createPollingController(cb, 1000, {
      enabled: false,
      visibilityTarget: vis,
    })
    disabled.start()
    vi.advanceTimersByTime(3000)
    expect(cb).not.toHaveBeenCalled()
    expect(disabled.isRunning()).toBe(false)

    const zero = createPollingController(cb, 0, { visibilityTarget: vis })
    zero.start()
    vi.advanceTimersByTime(3000)
    expect(cb).not.toHaveBeenCalled()
  })

  it('supports immediate=true on start', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('visible')
    const controller = createPollingController(cb, 2000, {
      immediate: true,
      visibilityTarget: vis,
    })

    controller.start()
    expect(cb).toHaveBeenCalledTimes(1)

    vi.advanceTimersByTime(2000)
    expect(cb).toHaveBeenCalledTimes(2)
    controller.stop()
  })

  it('skips overlapping ticks while an async callback is in flight', async () => {
    let resolveFirst!: () => void
    const cb = vi.fn(() => {
      return new Promise<void>((resolve) => {
        resolveFirst = resolve
      })
    })
    const vis = new MockVisibilityTarget('visible')
    const controller = createPollingController(cb, 1000, { visibilityTarget: vis })

    controller.start()
    vi.advanceTimersByTime(1000)
    expect(cb).toHaveBeenCalledTimes(1)
    expect(controller.isInFlight()).toBe(true)

    // Two more ticks pass while first promise is still pending -> skipped
    vi.advanceTimersByTime(2500)
    expect(cb).toHaveBeenCalledTimes(1)

    // Resolve first call -> inFlight clears and next tick fires
    resolveFirst()
    await Promise.resolve()
    await Promise.resolve()
    expect(controller.isInFlight()).toBe(false)

    vi.advanceTimersByTime(500)
    expect(cb).toHaveBeenCalledTimes(2)
    controller.stop()
  })

  it('recovers inFlight guard and forwards errors on sync throws and async rejections', async () => {
    const onError = vi.fn()
    const vis = new MockVisibilityTarget('visible')
    let call = 0
    const cb = vi.fn(() => {
      call++
      if (call === 1) throw new Error('sync boom')
      if (call === 2) return Promise.reject(new Error('async boom'))
      return 'ok'
    })

    const controller = createPollingController(cb, 1000, {
      visibilityTarget: vis,
      onError,
    })

    controller.start()
    vi.advanceTimersByTime(1000)
    expect(onError).toHaveBeenCalledTimes(1)
    expect(controller.isInFlight()).toBe(false)

    vi.advanceTimersByTime(1000)
    await Promise.resolve()
    await Promise.resolve()
    expect(onError).toHaveBeenCalledTimes(2)
    expect(controller.isInFlight()).toBe(false)

    vi.advanceTimersByTime(1000)
    expect(cb).toHaveBeenCalledTimes(3)
    controller.stop()
  })

  it('pauses when document is hidden and optionally refreshes on visible', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('visible')
    const controller = createPollingController(cb, 1000, {
      pauseWhenHidden: true,
      refreshOnVisible: true,
      visibilityTarget: vis,
    })

    controller.start()
    vi.advanceTimersByTime(1000)
    expect(cb).toHaveBeenCalledTimes(1)

    // Hide document: no ticks should run
    vis.setState('hidden')
    vi.advanceTimersByTime(5000)
    expect(cb).toHaveBeenCalledTimes(1)

    // Show document again: refreshOnVisible triggers immediately, then resumes interval
    vis.setState('visible')
    expect(cb).toHaveBeenCalledTimes(2)

    vi.advanceTimersByTime(1000)
    expect(cb).toHaveBeenCalledTimes(3)
    controller.stop()
  })

  it('does not trigger immediate refresh on visible when refreshOnVisible=false', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('hidden')
    const controller = createPollingController(cb, 1000, {
      pauseWhenHidden: true,
      refreshOnVisible: false,
      visibilityTarget: vis,
    })

    controller.start()
    vi.advanceTimersByTime(3000)
    expect(cb).toHaveBeenCalledTimes(0)

    vis.setState('visible')
    expect(cb).toHaveBeenCalledTimes(0)

    vi.advanceTimersByTime(1000)
    expect(cb).toHaveBeenCalledTimes(1)
    controller.stop()
  })

  it('continues polling while hidden when pauseWhenHidden=false', () => {
    const cb = vi.fn()
    const vis = new MockVisibilityTarget('hidden')
    const controller = createPollingController(cb, 1000, {
      pauseWhenHidden: false,
      visibilityTarget: vis,
    })

    controller.start()
    expect(vis.listenerCount).toBe(0)
    vi.advanceTimersByTime(2500)
    expect(cb).toHaveBeenCalledTimes(2)
    controller.stop()
  })
})
