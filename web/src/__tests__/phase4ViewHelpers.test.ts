import { describe, expect, it } from 'vitest'
import type {
  AgentViewInstallation,
  AgentViewResponse,
  Runtime,
  SessionSummary,
  SessionTranscriptResponse,
} from '../api'
import {
  classifyTool,
  extractFilePath,
  extractToolCommand,
  extractWebTarget,
  formatCwdDisplay,
  parseToolOutputStatus,
  safeHttpUrl,
  splitFilePath,
  tokenizeCommand,
} from '../components/toolCall/helpers'
import {
  computeSharePercent,
  computeSyncDays,
  fmtMs,
  fmtPct,
  fmtRelTime,
  fmtTokens,
  shortDay,
  syncBadgeStyle,
} from '../views/usage/helpers'
import {
  buildSessionExportFilename,
  buildSessionMarkdown,
  formatSessionTime,
  groupSessions,
} from '../views/sessions/helpers'
import {
  buildFleetExportFilename,
  buildWebhookTestPayload,
  buildWebhookUpdatePayload,
  formatRunStarted,
  getRunStatusTagClass,
  isUnauthorizedError,
  MASKED_SECRET_SENTINEL,
} from '../components/settings/helpers'
import {
  buildInitialAgentSummaries,
  buildUpgradeTarget,
  findBaselineComparisonIds,
  formatDiffSideLabel,
  formatDiffValue,
  mergeAgentViewSummaries,
  parseVariantSignature,
  sortInstallationsByHost,
  toggleInstallationSelection,
} from '../views/agents/helpers'

describe('toolCall helpers', () => {
  it('extracts commands from strings, Bash wrappers, and structured inputs', () => {
    expect(extractToolCommand(null)).toBeNull()
    expect(extractToolCommand('ls -la')).toBe('ls -la')
    expect(extractToolCommand(`Bash({ command: "git status --short" })`)).toBe('git status --short')
    expect(extractToolCommand({ CommandLine: '"npm run test"' })).toBe('npm run test')
    expect(extractToolCommand({ command: 'pytest -q' })).toBe('pytest -q')
    expect(extractToolCommand({ cmd: 'echo hi' })).toBe('echo hi')
    expect(extractToolCommand({ code: `Bash({ command: "pwd" })` })).toBe('pwd')
  })

  it('extracts file paths from strings and nested payload shapes', () => {
    expect(extractFilePath(null)).toBeNull()
    expect(extractFilePath('plain-text-no-slash')).toBeNull()
    expect(extractFilePath('./src/app.ts')).toBe('./src/app.ts')
    expect(extractFilePath({ AbsolutePath: '/tmp/a.txt' })).toBe('/tmp/a.txt')
    expect(extractFilePath({ TargetFile: '/tmp/b.txt' })).toBe('/tmp/b.txt')
    expect(extractFilePath({ file_path: 'web/src/App.tsx' })).toBe('web/src/App.tsx')
    expect(extractFilePath({ changes: [{ path: 'README.md' }] })).toBe('README.md')
  })

  it('validates safe http/https URLs and rejects unsafe schemes', () => {
    expect(safeHttpUrl('https://example.com/path?a=1')).toBe('https://example.com/path?a=1')
    expect(safeHttpUrl('http://localhost:8000')).toBe('http://localhost:8000/')
    expect(safeHttpUrl('javascript:alert(1)')).toBeNull()
    expect(safeHttpUrl('data:text/html,hi')).toBeNull()
    expect(safeHttpUrl('file:///etc/passwd')).toBeNull()
    expect(safeHttpUrl('not a url')).toBeNull()
    expect(safeHttpUrl(123)).toBeNull()
  })

  it('extracts web targets safely', () => {
    expect(extractWebTarget('https://docs.example.com')).toEqual({
      url: 'https://docs.example.com/',
    })
    expect(extractWebTarget('javascript:void(0)')).toBeNull()
    expect(
      extractWebTarget({
        url: 'https://example.org',
        query: 'vitest guide',
        domain: 'vitest.dev',
      })
    ).toEqual({
      url: 'https://example.org/',
      query: 'vitest guide',
      domain: 'vitest.dev',
    })
  })

  it('classifies tools across all categories with payload fallbacks', () => {
    expect(classifyTool('run_command', { CommandLine: 'ls' })).toBe('command')
    expect(classifyTool('sql_runner', { command: 'SELECT 1' })).toBe('generic')
    expect(classifyTool('edit_file', { old_string: 'a', new_string: 'b' })).toBe('file_edit')
    expect(classifyTool('custom_tool', { patch: '@@ -1 +1 @@' })).toBe('file_edit')
    expect(classifyTool('read_file', { AbsolutePath: '/a/b.ts' })).toBe('file_read')
    expect(classifyTool('search_web', { query: 'react' })).toBe('web_search')
    expect(classifyTool('call_mcp_tool', { ServerName: 'fs', ToolName: 'list' })).toBe('mcp')
    expect(classifyTool('unknown_action', { foo: 'bar' })).toBe('generic')
  })

  it('parses tool output status from explicit codes, exit patterns, and error signatures', () => {
    expect(parseToolOutputStatus('anything', 0)).toEqual({
      isSuccess: true,
      isError: false,
      code: 0,
      label: 'Exit code 0 (Success)',
    })
    expect(parseToolOutputStatus('anything', 2)).toEqual({
      isSuccess: false,
      isError: true,
      code: 2,
      label: 'Exit code 2 (Error)',
    })
    expect(parseToolOutputStatus('Process exited with code 127')).toMatchObject({
      isError: true,
      code: 127,
    })
    expect(parseToolOutputStatus('Traceback (most recent call last):\nValueError: bad')).toMatchObject({
      isError: true,
      code: null,
      label: 'Error',
    })
    expect(parseToolOutputStatus('All tests passed')).toEqual({
      isSuccess: true,
      isError: false,
      code: null,
      label: 'Success',
    })
  })

  it('splits file paths, formats cwd, and tokenizes shell commands', () => {
    expect(splitFilePath('/a/b/file.ts')).toEqual({ dirPart: '/a/b/', baseName: 'file.ts' })
    expect(splitFilePath('file.ts')).toEqual({ dirPart: '', baseName: 'file.ts' })
    expect(formatCwdDisplay('/Users/alice/workspace/app')).toBe('~/workspace/app')

    const tokens = tokenizeCommand('git commit -m "feat: ok" && npm run build')
    expect(tokens.some((t) => t.type === 'bin' && t.value === 'git')).toBe(true)
    expect(tokens.some((t) => t.type === 'flag' && t.value === '-m')).toBe(true)
    expect(tokens.some((t) => t.type === 'str' && t.value === '"feat: ok"')).toBe(true)
    expect(tokens.some((t) => t.type === 'op' && t.value === '&&')).toBe(true)
  })
})

describe('usage helpers', () => {
  it('formats tokens, percentages, latencies, and short days', () => {
    expect(fmtTokens(0)).toBe('0')
    expect(fmtTokens(-5)).toBe('0')
    expect(fmtTokens(Number.NaN)).toBe('0')
    expect(fmtTokens(420)).toBe('420')
    expect(fmtTokens(15_400)).toBe('15.4K')
    expect(fmtTokens(2_500_000)).toBe('2.50M')
    expect(fmtTokens(1_250_000_000)).toBe('1.25B')

    expect(fmtPct(undefined)).toBe('0.0%')
    expect(fmtPct(0.4567)).toBe('45.7%')

    expect(fmtMs(null)).toBe('—')
    expect(fmtMs(320.4)).toBe('320ms')
    expect(fmtMs(1450)).toBe('1.45s')

    expect(shortDay('2026-04-12')).toBe('04-12')
    expect(shortDay('04-12')).toBe('04-12')
  })

  it('formats relative sync times deterministically across zh and en', () => {
    const now = Date.parse('2026-05-10T12:00:00Z')
    expect(fmtRelTime(null, true, now)).toBe('从未同步')
    expect(fmtRelTime(null, false, now)).toBe('Never')
    expect(fmtRelTime('not-a-date', false, now)).toBe('not-a-date')
    expect(fmtRelTime('2026-05-10T11:59:30Z', false, now)).toBe('30s ago')
    expect(fmtRelTime('2026-05-10T11:55:00Z', true, now)).toBe('5 分钟前')
    expect(fmtRelTime('2026-05-10T09:00:00Z', false, now)).toBe('3h ago')
    expect(fmtRelTime('2026-05-08T12:00:00Z', true, now)).toBe('2 天前')
  })

  it('computes sync badge styles, sync window days, and bounded share percentages', () => {
    expect(syncBadgeStyle('ok').color).toBe('#3fb950')
    expect(syncBadgeStyle('missing').color).toBe('#8b95a6')
    expect(syncBadgeStyle('error').color).toBe('#f85149')
    expect(syncBadgeStyle('never').color).toBe('#d29922')

    expect(computeSyncDays(7)).toBe(30)
    expect(computeSyncDays(30)).toBe(30)
    expect(computeSyncDays(0)).toBe(90)
    expect(computeSyncDays(60)).toBe(90)

    expect(computeSharePercent(undefined)).toBe(0)
    expect(computeSharePercent(-0.2)).toBe(0)
    expect(computeSharePercent(0.3456)).toBe(34.6)
    expect(computeSharePercent(1.8)).toBe(100)
  })
})

describe('sessions helpers', () => {
  const labels = {
    noProjectName: 'Untitled',
    unknown: 'Unknown',
    timelineToday: 'Today',
    timelineYesterday: 'Yesterday',
  }

  const makeSession = (overrides: Partial<SessionSummary>): SessionSummary => ({
    id: 's1',
    runtime_id: 'rt1',
    host_name: 'mac',
    agent_id: 'claude',
    session_key: 'abcdef1234567890',
    title: 'Fix bug',
    project_path: '/work/app',
    project_name: 'app',
    file_path: null,
    started_at: '2026-05-10T08:00:00Z',
    updated_at: '2026-05-10T10:00:00Z',
    message_count: 10,
    token_count: 1000,
    is_pinned: false,
    summary: null,
    resume_command: 'claude --resume abcdef',
    has_cached_transcript: true,
    ...overrides,
  })

  it('groups sessions by project with pinned groups prioritized and facets deduplicated', () => {
    const items = [
      makeSession({ id: 's1', project_name: 'alpha', host_name: 'mac', agent_id: 'claude', updated_at: '2026-05-10T11:00:00Z', is_pinned: false }),
      makeSession({ id: 's2', project_name: 'beta', host_name: 'linux', agent_id: 'codex', updated_at: '2026-05-09T11:00:00Z', is_pinned: true }),
      makeSession({ id: 's3', project_name: 'alpha', host_name: 'linux', agent_id: 'claude', updated_at: '2026-05-10T09:00:00Z', is_pinned: false }),
    ]

    const groups = groupSessions(items, 'project', 'none', labels, new Date('2026-05-10T12:00:00Z'))
    expect(groups.map((g) => g.id)).toEqual(['beta', 'alpha'])
    expect(groups[0].hasPinned).toBe(true)
    expect(groups[1].hosts).toEqual(['mac', 'linux'])
    expect(groups[1].agents).toEqual(['claude'])
    expect(groups[1].items).toHaveLength(2)
  })

  it('handles timeline none, day (with Today/Yesterday/undated), and month strictly chronologically', () => {
    const now = new Date(2026, 4, 10, 15, 0, 0)
    const todayIso = new Date(2026, 4, 10, 10, 0, 0).toISOString()
    const yesterdayIso = new Date(2026, 4, 9, 10, 0, 0).toISOString()
    const olderIso = new Date(2026, 3, 2, 10, 0, 0).toISOString()

    const items = [
      makeSession({ id: 'old-pin', updated_at: olderIso, is_pinned: true }),
      makeSession({ id: 'today', updated_at: todayIso, is_pinned: false }),
      makeSession({ id: 'yday', updated_at: yesterdayIso, is_pinned: false }),
      makeSession({ id: 'undated', updated_at: null, is_pinned: false }),
    ]

    expect(groupSessions(items, 'timeline', 'none', labels, now)).toEqual([])

    const byDay = groupSessions(items, 'timeline', 'day', labels, now)
    expect(byDay.map((g) => g.id)).toEqual(['2026-05-10', '2026-05-09', '2026-04-02', 'undated'])
    expect(byDay[0].title).toBe('Today · 2026-05-10')
    expect(byDay[1].title).toBe('Yesterday · 2026-05-09')
    expect(byDay[3].title).toBe('Unknown')

    const byMonth = groupSessions(items, 'timeline', 'month', labels, now)
    expect(byMonth.map((g) => g.id)).toEqual(['2026-05', '2026-04', 'undated'])
  })

  it('builds Markdown export, filename, and formats session timestamps', () => {
    const session = makeSession({ agent_id: 'codex', session_key: '1234567890abcdef', title: 'Audit' })
    const transcript: SessionTranscriptResponse = {
      session_id: session.id,
      turns: [
        { role: 'user', content: 'Check logs' },
        {
          role: 'assistant',
          content: 'Done',
          thinking: 'Inspecting...',
          tool_calls: [{ name: 'run_command', input: { command: 'ls' } }],
        },
      ],
      has_secrets_masked: false,
      masked_count: 0,
      cached: true,
      cached_at: null,
    }

    const md = buildSessionMarkdown(session, transcript)
    expect(md).toContain('# Audit')
    expect(md).toContain('- **Agent:** codex')
    expect(md).toContain('### 💬 User')
    expect(md).toContain('```thinking\nInspecting...\n```')
    expect(md).toContain('```tools')
    expect(buildSessionExportFilename(session)).toBe('session-codex-12345678.md')
    expect(formatSessionTime(null)).toBe('')
    expect(formatSessionTime('2026-05-10T10:00:00Z').length).toBeGreaterThan(0)
  })
})

describe('settings helpers', () => {
  it('detects unauthorized errors and formats export filenames and run metadata', () => {
    expect(isUnauthorizedError('HTTP 401 Forbidden')).toBe(true)
    expect(isUnauthorizedError('Request unauthorized by server')).toBe(true)
    expect(isUnauthorizedError('HTTP 500 Internal Server Error')).toBe(false)

    expect(buildFleetExportFilename(new Date('2026-05-10T09:30:45.123Z'))).toBe(
      'agent-fleet-2026-05-10-09-30-45.json'
    )
    expect(formatRunStarted(null)).toBe('—')
    expect(formatRunStarted('2026-05-10T09:30:45Z')).toBe('05-10 09:30:45')
    expect(getRunStatusTagClass('completed')).toBe('ok')
    expect(getRunStatusTagClass('failed')).toBe('bad')
    expect(getRunStatusTagClass('running')).toBe('warn')
  })

  it('builds webhook update and test payloads while guarding masked secret sentinel', () => {
    expect(
      buildWebhookUpdatePayload({
        webhookEnabled: true,
        webhookUrl: '  https://hooks.example.com/fleet  ',
        webhookSecret: MASKED_SECRET_SENTINEL,
        webhookBaseUrl: '   ',
      })
    ).toEqual({
      webhook_enabled: true,
      webhook_url: 'https://hooks.example.com/fleet',
      webhook_secret: MASKED_SECRET_SENTINEL,
      base_url: null,
    })

    expect(
      buildWebhookTestPayload({
        webhookUrl: ' https://hooks.example.com ',
        webhookSecret: MASKED_SECRET_SENTINEL,
        webhookBaseUrl: ' http://fleet.local ',
      })
    ).toEqual({
      webhook_url: 'https://hooks.example.com',
      webhook_secret: undefined,
      base_url: 'http://fleet.local',
    })

    expect(
      buildWebhookTestPayload({
        webhookUrl: ' ',
        webhookSecret: ' my-secret ',
        webhookBaseUrl: '',
      })
    ).toEqual({
      webhook_url: undefined,
      webhook_secret: 'my-secret',
      base_url: undefined,
    })
  })
})

describe('agents helpers', () => {
  const makeInst = (overrides: Partial<AgentViewInstallation>): AgentViewInstallation => ({
    id: 'inst-1',
    runtime_id: 'rt-1',
    host: 'mac',
    runtime_key: 'native',
    kind: 'macos',
    os_name: 'macOS',
    arch: 'arm64',
    collect_user: 'alice',
    status: 'ok',
    detected: true,
    version: '1.0.0',
    install_method: 'npm',
    config_status: 'ok',
    config_summary: null,
    version_state: 'behind',
    ...overrides,
  })

  it('builds and merges agent summaries across runtimes and views', () => {
    const runtimes = [
      {
        id: 'rt1',
        host: 'mac',
        key: 'native',
        kind: 'macos',
        transport: 'local',
        enabled: true,
        agent_details: [
          { agent: 'claude', version_state: 'behind' },
          { agent: 'codex', version_state: 'latest' },
          { agent: 'unknown_agent', version_state: 'behind' },
        ],
      },
    ] as unknown as Runtime[]

    const initial = buildInitialAgentSummaries(runtimes)
    expect(initial.claude).toEqual({ count: 1, behind: 1, variants: 1 })
    expect(initial.codex).toEqual({ count: 1, behind: 0, variants: 1 })
    expect(initial.pi).toEqual({ count: 0, behind: 0, variants: 1 })

    const merged = mergeAgentViewSummaries(initial, [
      null,
      {
        agent: 'claude',
        name: 'Claude Code',
        detected_count: 3,
        consistent_configs: false,
        config_groups: [
          { signature: 'a / b / c', machines: ['mac/native'], count: 1 },
          { signature: 'x / y / z', machines: ['linux/native'], count: 2 },
        ],
        installations: [],
        version: {
          package: '@anthropic-ai/claude-code',
          latest_available: '2.0.0',
          source: 'npm',
          latest_installed: '2.0.0',
          distinct_versions: ['1.0.0', '2.0.0'],
          up_to_date: 1,
          behind: 2,
          unknown_source: false,
        },
      },
    ])
    expect(merged.claude).toEqual({ count: 3, behind: 2, variants: 2 })
  })

  it('toggles up to 2 installations using FIFO replacement and finds baseline diff pairs', () => {
    expect(toggleInstallationSelection([], 'a')).toEqual(['a'])
    expect(toggleInstallationSelection(['a'], 'b')).toEqual(['a', 'b'])
    expect(toggleInstallationSelection(['a', 'b'], 'c')).toEqual(['b', 'c'])
    expect(toggleInstallationSelection(['b', 'c'], 'b')).toEqual(['c'])

    const viewData: AgentViewResponse = {
      agent: 'claude',
      name: 'Claude Code',
      release_url: 'https://example.com/release',
      detected_count: 2,
      consistent_configs: false,
      config_groups: [
        { signature: 'sonnet / anthropic / https://api.anthropic.com', machines: ['mac/native'], count: 1 },
        { signature: 'opus / magpie / http://127.0.0.1:3425', machines: ['linux/wsl'], count: 1 },
      ],
      installations: [
        makeInst({ id: 'i-mac', host: 'mac', runtime_key: 'native' }),
        makeInst({ id: 'i-linux', host: 'linux', runtime_key: 'wsl' }),
      ],
      version: {
        package: '@anthropic-ai/claude-code',
        latest_available: '2.0.0',
        source: 'npm',
        latest_installed: '1.0.0',
        distinct_versions: ['1.0.0'],
        up_to_date: 0,
        behind: 2,
        unknown_source: false,
      },
    }

    expect(findBaselineComparisonIds(viewData, ['linux/wsl'], 0)).toEqual(['i-mac', 'i-linux'])
    expect(findBaselineComparisonIds(viewData, ['missing/native'], 0)).toBeNull()
    expect(findBaselineComparisonIds(null, ['linux/wsl'], 0)).toBeNull()

    const sorted = sortInstallationsByHost(viewData.installations)
    expect(sorted.map((i) => i.id)).toEqual(['i-linux', 'i-mac'])
    expect(viewData.installations.map((i) => i.id)).toEqual(['i-mac', 'i-linux'])

    const target = buildUpgradeTarget(viewData, viewData.installations[0])
    expect(target).toMatchObject({
      agent: 'claude',
      host: 'mac',
      currentVersion: '1.0.0',
      latestVersion: '2.0.0',
      installationId: 'i-mac',
    })
  })

  it('parses variant signatures and formats diff side labels and values', () => {
    expect(parseVariantSignature('claude-3.7 / magpie / http://127.0.0.1:3425')).toEqual({
      model: 'claude-3.7',
      provider: 'magpie',
      endpoint: 'http://127.0.0.1:3425',
    })
    expect(parseVariantSignature('only-model')).toEqual({
      model: 'only-model',
      provider: '—',
      endpoint: '—',
    })

    expect(
      formatDiffSideLabel({
        id: 'a1',
        agent: 'claude',
        runtime_id: 'r1',
        runtime: { id: 'r1', host: 'mac', key: 'native', kind: 'macos', collect_user: null },
      })
    ).toBe('mac')
    expect(
      formatDiffSideLabel({
        id: 'a2',
        agent: 'claude',
        runtime_id: 'r2',
        runtime: { id: 'r2', host: 'r9kp', key: 'wsl', kind: 'linux', collect_user: 'lynns' },
      })
    ).toBe('r9kp [wsl]')
    expect(
      formatDiffSideLabel({ id: 'a3', agent: 'claude', runtime_id: 'r3', runtime: null })
    ).toBe('a3')

    expect(formatDiffValue(null)).toBeNull()
    expect(formatDiffValue(undefined)).toBeNull()
    expect(formatDiffValue(42)).toBe('42')
    expect(formatDiffValue({ a: 1 })).toBe('{"a":1}')
  })
})
