import { describe, expect, it } from 'vitest'
import {
  ACTIVE_TABS,
  DEFAULT_TAB,
  normalizeTab,
  parseHashRoute,
  resolveInitialRoute,
  serializeHashRoute,
} from '../hooks/useHashRoute'

describe('useHashRoute helpers', () => {
  describe('normalizeTab', () => {
    it('accepts all active tabs case-insensitively', () => {
      for (const tab of ACTIVE_TABS) {
        expect(normalizeTab(tab)).toBe(tab)
        expect(normalizeTab(` ${tab.toUpperCase()} `)).toBe(tab)
      }
    })

    it('maps legacy paseo alias to daemons', () => {
      expect(normalizeTab('paseo')).toBe('daemons')
      expect(normalizeTab('PASEO')).toBe('daemons')
    })

    it('returns null for unknown, empty, or nullish tabs', () => {
      expect(normalizeTab(null)).toBeNull()
      expect(normalizeTab(undefined)).toBeNull()
      expect(normalizeTab('')).toBeNull()
      expect(normalizeTab('   ')).toBeNull()
      expect(normalizeTab('overview')).toBeNull()
      expect(normalizeTab('unknown-tab')).toBeNull()
    })
  })

  describe('parseHashRoute', () => {
    it('parses #machines?host=h1 deep-link', () => {
      expect(parseHashRoute('#machines?host=h1')).toEqual({
        tab: 'machines',
        params: { host: 'h1' },
      })
    })

    it('parses #tasks?task=t2 deep-link', () => {
      expect(parseHashRoute('#tasks?task=t2')).toEqual({
        tab: 'tasks',
        params: { task: 't2' },
      })
    })

    it('parses #sessions?id=s3 deep-link', () => {
      expect(parseHashRoute('#sessions?id=s3')).toEqual({
        tab: 'sessions',
        params: { id: 's3' },
      })
    })

    it('maps #paseo alias to daemons with or without query params', () => {
      expect(parseHashRoute('#paseo')).toEqual({
        tab: 'daemons',
        params: {},
      })
      expect(parseHashRoute('#paseo?runtime=rt-1')).toEqual({
        tab: 'daemons',
        params: { runtime: 'rt-1' },
      })
    })

    it('handles optional leading slash and multiple query params', () => {
      expect(parseHashRoute('#/machines?host=h1&view=workbench')).toEqual({
        tab: 'machines',
        params: { host: 'h1', view: 'workbench' },
      })
    })

    it('decodes URL-encoded target IDs and preserves literal plus signs', () => {
      expect(
        parseHashRoute('#machines?host=node%201%2Fdev%3Fa%3D1%26b%3D2%2B3')
      ).toEqual({
        tab: 'machines',
        params: { host: 'node 1/dev?a=1&b=2+3' },
      })
      expect(parseHashRoute('#tasks?task=task+alpha')).toEqual({
        tab: 'tasks',
        params: { task: 'task+alpha' },
      })
      expect(parseHashRoute('#sessions?id=%E4%BC%9A%E8%AF%9D-42')).toEqual({
        tab: 'sessions',
        params: { id: '会话-42' },
      })
    })

    it('returns null for empty, unknown, or malformed hashes', () => {
      expect(parseHashRoute('')).toBeNull()
      expect(parseHashRoute('#')).toBeNull()
      expect(parseHashRoute('#/')).toBeNull()
      expect(parseHashRoute('#???')).toBeNull()
      expect(parseHashRoute('#overview')).toBeNull()
      expect(parseHashRoute('#nonexistent?foo=bar')).toBeNull()
      expect(parseHashRoute(null)).toBeNull()
      expect(parseHashRoute(undefined)).toBeNull()
    })

    it('ignores malformed query pairs and survives invalid percent-encoding', () => {
      expect(parseHashRoute('#machines?host=h1&&=empty&noequals&blank=')).toEqual({
        tab: 'machines',
        params: { host: 'h1' },
      })
      expect(parseHashRoute('#machines?host=%E0%A4%A')).toEqual({
        tab: 'machines',
        params: { host: '%E0%A4%A' },
      })
    })
  })

  describe('serializeHashRoute & round-trip', () => {
    it('serializes bare tabs and omits empty/nullish params', () => {
      expect(serializeHashRoute('machines')).toBe('#machines')
      expect(serializeHashRoute('paseo')).toBe('#daemons')
      expect(
        serializeHashRoute('tasks', { task: '', empty: undefined, nothing: null })
      ).toBe('#tasks')
      expect(serializeHashRoute('invalid-tab')).toBe(`#${DEFAULT_TAB}`)
    })

    it('round-trips URL-encoded target IDs cleanly', () => {
      const specialIds = [
        'host-123',
        'host with spaces/and?special=chars&plus+sign#hash',
        '主机/测试:01',
      ]

      for (const id of specialIds) {
        const hash = serializeHashRoute('machines', { host: id })
        expect(hash.startsWith('#machines?host=')).toBe(true)
        const parsed = parseHashRoute(hash)
        expect(parsed).toEqual({
          tab: 'machines',
          params: { host: id },
        })
      }

      const taskHash = serializeHashRoute('tasks', { task: 'task/42?x=1' })
      expect(parseHashRoute(taskHash)).toEqual({
        tab: 'tasks',
        params: { task: 'task/42?x=1' },
      })

      const sessionHash = serializeHashRoute('sessions', { id: 'sess:abc+def/1' })
      expect(parseHashRoute(sessionHash)).toEqual({
        tab: 'sessions',
        params: { id: 'sess:abc+def/1' },
      })
    })
  })

  describe('resolveInitialRoute', () => {
    it('prefers valid URL hash over saved localStorage tab', () => {
      expect(resolveInitialRoute('#tasks?task=t2', 'quotas')).toEqual({
        tab: 'tasks',
        params: { task: 't2' },
      })
      expect(resolveInitialRoute('#paseo', 'machines')).toEqual({
        tab: 'daemons',
        params: {},
      })
    })

    it('falls back to saved localStorage tab when hash is empty or invalid', () => {
      expect(resolveInitialRoute('', 'usage')).toEqual({
        tab: 'usage',
        params: {},
      })
      expect(resolveInitialRoute('#invalid', 'paseo')).toEqual({
        tab: 'daemons',
        params: {},
      })
    })

    it('falls back to default machines tab when both hash and storage are empty/invalid', () => {
      expect(resolveInitialRoute('', null)).toEqual({
        tab: 'machines',
        params: {},
      })
      expect(resolveInitialRoute('#bogus', 'also-bogus')).toEqual({
        tab: 'machines',
        params: {},
      })
    })
  })
})
