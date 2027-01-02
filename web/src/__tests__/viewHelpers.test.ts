import { describe, expect, it } from 'vitest'
import type { HostSummary, MachineDetail, MachineInstallation, Runtime } from '../api'
import type { HerdrObservation, PaseoObservation } from '../daemonApi'
import type { FleetTask, GitHubBoardResponse } from '../taskApi'
import type { TranslationFn } from '../i18n'
import {
  getExecutionLabel,
  groupGitHubBoard,
  parseIssueLabels,
  resolveTaskRecoveryState,
} from '../views/taskBoard/helpers'
import {
  buildMachineDaemonGroups,
  buildUnifiedDaemonRows,
  checkIsWin,
  computeDaemonStats,
  filterDaemonRows,
  filterMachineGroups,
  getDaemonStatusLabel,
} from '../views/daemons/helpers'
import {
  chooseDefaultHostId,
  countTotalBehindAgents,
  filterAndSortHosts,
  formatAgo,
  getCurrentInstallations,
  getHostAgentDetails,
  getHostOsSummary,
  isLocalHost,
} from '../views/machines/helpers'

const mockT: TranslationFn = (key, params) => {
  if (key === 'time.ago.s') return `${params?.n}s ago`
  if (key === 'time.ago.m') return `${params?.n}m ago`
  if (key === 'time.ago.h') return `${params?.n}h ago`
  if (key === 'time.ago.d') return `${params?.n}d ago`
  return key
}

describe('taskBoard helpers', () => {
  it('parses issue labels across ASCII commas, Chinese commas, and whitespace', () => {
    expect(parseIssueLabels('feat, bug，docs  chore')).toEqual(['feat', 'bug', 'docs', 'chore'])
    expect(parseIssueLabels('   ')).toEqual([])
  })

  it('groups GitHub issues, PRs, actions, and closed/merged items accurately', () => {
    const board: GitHubBoardResponse = {
      ok: true,
      repo: 'org/repo',
      issues: [
        {
          number: 1,
          title: 'Open standalone issue',
          state: 'OPEN',
          labels: [],
          createdAt: '2026-01-01T00:00:00Z',
          updatedAt: '2026-01-01T00:00:00Z',
          url: 'https://github.com/org/repo/issues/1',
          linked_prs: [],
        },
        {
          number: 2,
          title: 'Open issue with PR',
          state: 'OPEN',
          labels: [],
          createdAt: '2026-01-02T00:00:00Z',
          updatedAt: '2026-01-02T00:00:00Z',
          url: 'https://github.com/org/repo/issues/2',
          linked_prs: [
            {
              number: 10,
              title: 'PR for #2',
              state: 'OPEN',
              headRefName: 'feat/2',
              baseRefName: 'main',
              createdAt: '2026-01-02T00:00:00Z',
              updatedAt: '2026-01-02T00:00:00Z',
              url: 'https://github.com/org/repo/pull/10',
              linked_issue_numbers: [2],
            },
          ],
        },
        {
          number: 3,
          title: 'Closed issue',
          state: 'CLOSED',
          labels: [],
          createdAt: '2026-01-01T00:00:00Z',
          updatedAt: '2026-01-05T00:00:00Z',
          url: 'https://github.com/org/repo/issues/3',
          linked_prs: [],
        },
      ],
      pull_requests: [
        {
          number: 10,
          title: 'In progress PR',
          state: 'OPEN',
          headRefName: 'feat/2',
          baseRefName: 'main',
          createdAt: '2026-01-02T00:00:00Z',
          updatedAt: '2026-01-02T00:00:00Z',
          url: 'https://github.com/org/repo/pull/10',
          linked_issue_numbers: [2],
          latest_action: {
            databaseId: 100,
            name: 'CI',
            status: 'in_progress',
            conclusion: null,
            headBranch: 'feat/2',
            event: 'pull_request',
            updatedAt: '2026-01-02T00:00:00Z',
            url: 'https://github.com/org/repo/actions/runs/100',
          },
        },
        {
          number: 11,
          title: 'Ready for review PR',
          state: 'OPEN',
          headRefName: 'feat/ready',
          baseRefName: 'main',
          createdAt: '2026-01-03T00:00:00Z',
          updatedAt: '2026-01-03T00:00:00Z',
          url: 'https://github.com/org/repo/pull/11',
          linked_issue_numbers: [],
          latest_action: {
            databaseId: 101,
            name: 'CI',
            status: 'completed',
            conclusion: 'success',
            headBranch: 'feat/ready',
            event: 'pull_request',
            updatedAt: '2026-01-03T00:00:00Z',
            url: 'https://github.com/org/repo/actions/runs/101',
          },
        },
        {
          number: 12,
          title: 'Merged PR',
          state: 'MERGED',
          headRefName: 'feat/done',
          baseRefName: 'main',
          createdAt: '2026-01-01T00:00:00Z',
          updatedAt: '2026-01-06T00:00:00Z',
          url: 'https://github.com/org/repo/pull/12',
          linked_issue_numbers: [],
        },
      ],
      actions: [],
      counts: { total_issues: 3, open_issues: 2, open_prs: 2, actions_count: 0 },
    }

    const grouped = groupGitHubBoard(board)
    expect(grouped.openIssues.map((i) => i.number)).toEqual([1])
    expect(grouped.inProgressPRs.map((p) => p.number)).toEqual([10])
    expect(grouped.reviewPRs.map((p) => p.number)).toEqual([11])
    expect(grouped.closedAndMerged.map((x) => `${x._type}:${x.number}`)).toEqual(['pr:12', 'issue:3'])
  })

  it('resolves task recovery state and falls back cleanly for non-recoverable tasks', () => {
    const okTask: FleetTask = {
      id: 't1',
      title: 'Healthy task',
      goal: '',
      status: 'done',
      project_path: '/repo',
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
      stages: [],
    }
    expect(resolveTaskRecoveryState(okTask, false)).toBeNull()

    const interruptedTask: FleetTask = {
      ...okTask,
      id: 't2',
      status: 'in_progress',
      stages: [
        {
          id: 's1',
          task_id: 't2',
          runtime_id: 'rt-1',
          session_id: 'sess-1',
          source_session_id: null,
          host_name: 'dev-host',
          agent_id: 'codex',
          native_session_id: 'none',
          project_path: '/repo',
          kind: 'handoff',
          status: 'failed',
          output: '',
          error: 'SSH connection dropped unexpectedly',
          created_at: '2026-01-01T00:00:00Z',
          updated_at: '2026-01-01T01:00:00Z',
        },
      ],
    }

    const state = resolveTaskRecoveryState(interruptedTask, false)
    expect(state).not.toBeNull()
    expect(state?.reasonCat).toBe('ssh_disconnected')
    expect(state?.hasNativeSession).toBe(false)
    expect(state?.safeToRetry).toBe(true)
    expect(state?.targetHost).toBe('dev-host')
  })

  it('returns fallback execution labels in zh and en', () => {
    expect(getExecutionLabel('running', mockT, true)).toBe('执行中')
    expect(getExecutionLabel('blocked', mockT, false)).toBe('Needs Input / Blocked')
    expect(getExecutionLabel('custom_status', mockT, false)).toBe('custom_status')
  })
})

describe('daemons helpers', () => {
  const herdrItems: HerdrObservation[] = [
    {
      runtime_id: 'rt-1',
      host_id: 'h-1',
      host: 'alpha',
      runtime_key: 'native',
      enabled: true,
      status: 'running',
      installed: true,
      version: '1.0.0',
      cli_version: '1.0.0',
      latest_version: '1.1.0',
      upgrade_available: true,
      checked_at: '2026-01-01T00:00:00Z',
      last_success_at: '2026-01-01T00:00:00Z',
      stale: false,
      error_code: null,
      error: null,
      connection: { transport: 'ssh', socket: '/tmp/herdr.sock', protocol: 'unix', channel: null },
      workspaces: [],
      sessions: [],
      sessions_status: 'ok',
      sessions_stale: false,
      sessions_checked_at: null,
      sessions_success_at: null,
    },
    {
      runtime_id: 'rt-win',
      host_id: 'h-win',
      host: 'box-win',
      runtime_key: 'native',
      enabled: true,
      status: 'not_installed',
      installed: false,
      version: null,
      cli_version: null,
      checked_at: null,
      last_success_at: null,
      stale: false,
      error_code: null,
      error: null,
      connection: { transport: 'windows', socket: null, protocol: null, channel: null },
      workspaces: [],
      sessions: [],
      sessions_status: 'unavailable',
      sessions_stale: false,
      sessions_checked_at: null,
      sessions_success_at: null,
    },
  ]

  const paseoItems: PaseoObservation[] = [
    {
      runtime_id: 'rt-1',
      host_id: 'h-1',
      host: 'alpha',
      runtime_key: 'native',
      enabled: true,
      status: 'timeout',
      installed: true,
      version: '0.5.0',
      cli_version: '0.5.0',
      checked_at: '2026-01-01T00:00:00Z',
      last_success_at: null,
      stale: true,
      error_code: 'timeout',
      error: 'Connection timed out',
      connection: { transport: 'ssh', endpoint: 'http://127.0.0.1:4444', server_id: 'srv-1' },
      sessions: [],
      sessions_status: 'unavailable',
      sessions_stale: true,
      sessions_checked_at: null,
      sessions_success_at: null,
    },
  ]

  it('detects Windows hosts and filters rows, machine groups, and stats', () => {
    expect(checkIsWin('desk-win', 'ssh')).toBe(true)
    expect(checkIsWin('desk', 'windows')).toBe(true)
    expect(checkIsWin('linux-box', 'ssh')).toBe(false)

    const rows = buildUnifiedDaemonRows({
      herdrItems,
      paseoItems,
      filter: 'all',
      excludeWin: true,
      search: '',
    })
    expect(rows).toHaveLength(2)
    expect(rows.map((r) => r.key)).toEqual(['herdr:rt-1', 'paseo:rt-1'])

    const groups = buildMachineDaemonGroups({
      herdrItems,
      paseoItems,
      excludeWin: true,
      search: '',
    })
    expect(groups).toHaveLength(1)
    expect(groups[0].herdr?.status).toBe('running')
    expect(groups[0].paseo?.status).toBe('timeout')

    const stats = computeDaemonStats(rows, groups.length)
    expect(stats).toEqual({
      running: 1,
      stopped: 0,
      notInstalled: 0,
      error: 1,
      upgrades: 1,
      total: 2,
      machinesCount: 1,
    })

    expect(filterDaemonRows(rows, 'upgrades').map((r) => r.key)).toEqual(['herdr:rt-1'])
    expect(filterDaemonRows(rows, 'error').map((r) => r.key)).toEqual(['paseo:rt-1'])
    expect(filterMachineGroups(groups, 'running')).toHaveLength(1)
    expect(filterMachineGroups(groups, 'stopped')).toHaveLength(0)
    expect(getDaemonStatusLabel('running', true)).toBe('运行中')
    expect(getDaemonStatusLabel('timeout', false)).toBe('Timed out')
  })
})

describe('machines helpers', () => {
  const makeRuntime = (overrides: Partial<Runtime> = {}): Runtime => ({
    id: 'rt-1',
    host_id: 'h-1',
    host: 'server-b',
    key: 'native',
    kind: 'linux',
    label: 'server-b',
    transport: 'ssh',
    ssh_target: 'server-b',
    wsl_distro: null,
    home_dir: '/home/dev',
    collect_user: 'dev',
    enabled: true,
    reachable: true,
    os_name: 'Ubuntu',
    arch: 'x86_64',
    last_seen_at: '2026-01-01T00:00:00Z',
    last_success_at: '2026-01-01T00:00:00Z',
    last_scan_at: '2026-01-01T00:00:00Z',
    last_error: null,
    snapshot_age_s: 10,
    stale: false,
    agents_installed: 2,
    agents: ['claude', 'codex'],
    agent_details: [
      {
        id: 'inst-1',
        agent: 'claude',
        status: 'detected',
        version: '1.0.0',
        version_state: 'behind',
        latest_available: '1.2.0',
        channel: 'stable',
      },
    ],
    ...overrides,
  })

  const makeHost = (overrides: Partial<HostSummary>): HostSummary => ({
    id: 'h-1',
    name: 'server-b',
    hostname: '10.0.0.2',
    source: 'inventory',
    group: null,
    enabled: true,
    tags: null,
    runtimes: [makeRuntime()],
    ...overrides,
  })

  const makeInstallation = (overrides: Partial<MachineInstallation>): MachineInstallation => ({
    id: 'inst-a',
    agent: 'claude',
    status: 'detected',
    detected: true,
    version: '1.0',
    latest_available: '1.0',
    version_state: 'latest',
    exec_path: '/usr/local/bin/claude',
    install_method: 'npm',
    config_dir: '~/.claude',
    config_status: 'ok',
    error: null,
    config_summary: null,
    ...overrides,
  })

  it('formats relative time accurately', () => {
    const now = Date.parse('2026-01-02T12:00:00Z')
    expect(formatAgo(null, mockT, now)).toBe('')
    expect(formatAgo('2026-01-02T11:59:30Z', mockT, now)).toBe('30s ago')
    expect(formatAgo('2026-01-02T11:50:00Z', mockT, now)).toBe('10m ago')
    expect(formatAgo('2026-01-02T09:00:00Z', mockT, now)).toBe('3h ago')
    expect(formatAgo('2026-01-01T00:00:00Z', mockT, now)).toBe('1d ago')
  })

  it('pins local host first, filters by search/mode, and chooses default host ID', () => {
    const remote = makeHost({ id: 'h-remote', name: 'beta' })
    const local = makeHost({
      id: 'h-local',
      name: 'mac-local',
      hostname: 'localhost',
      runtimes: [
        makeRuntime({
          id: 'rt-local',
          host_id: 'h-local',
          host: 'mac-local',
          kind: 'macos',
          transport: 'local',
          ssh_target: null,
          collect_user: 'lynn',
          os_name: 'macOS',
          arch: 'arm64',
          last_success_at: '2026-01-02T00:00:00Z',
          agents: ['claude'],
          agent_details: [],
        }),
      ],
    })
    const offline = makeHost({
      id: 'h-off',
      name: 'alpha-off',
      runtimes: [
        makeRuntime({
          id: 'rt-off',
          host_id: 'h-off',
          host: 'alpha-off',
          reachable: false,
          agent_details: [],
        }),
      ],
    })

    const hosts = [remote, offline, local]
    expect(isLocalHost(local)).toBe(true)
    expect(isLocalHost(remote)).toBe(false)

    expect(filterAndSortHosts(hosts, '', 'all').map((h) => h.id)).toEqual([
      'h-local',
      'h-off',
      'h-remote',
    ])
    expect(filterAndSortHosts(hosts, '', 'online').map((h) => h.id)).toEqual([
      'h-local',
      'h-remote',
    ])
    expect(filterAndSortHosts(hosts, '', 'behind').map((h) => h.id)).toEqual(['h-remote'])
    expect(filterAndSortHosts(hosts, '10.0.0.2', 'all').map((h) => h.id)).toEqual([
      'h-off',
      'h-remote',
    ])

    expect(chooseDefaultHostId(hosts, 'h-off', 'h-remote')).toBe('h-off')
    expect(chooseDefaultHostId(hosts, 'missing', 'h-remote')).toBe('h-remote')
    expect(chooseDefaultHostId(hosts, null, null)).toBe('h-local')
    expect(chooseDefaultHostId([], null, null)).toBeNull()

    expect(countTotalBehindAgents(hosts)).toBe(1)
    expect(getHostAgentDetails(remote)).toHaveLength(1)
    expect(getHostOsSummary(remote)).toBe('Ubuntu x86_64')
  })

  it('flattens installations filtered by activeRuntimeKey', () => {
    const detail: MachineDetail = {
      id: 'h-1',
      name: 'box',
      hostname: 'box.local',
      enabled: true,
      agents_detected: 2,
      runtimes: [
        {
          id: 'rt-native',
          key: 'native',
          kind: 'linux',
          os_name: 'Ubuntu',
          collect_user: 'dev',
          reachable: true,
          stale: false,
          agents_installed: 1,
          last_error: null,
          installations: [makeInstallation({ id: 'inst-a', agent: 'claude' })],
        },
        {
          id: 'rt-wsl',
          key: 'Ubuntu-24.04',
          kind: 'wsl',
          os_name: 'Ubuntu',
          collect_user: 'dev',
          reachable: true,
          stale: false,
          agents_installed: 1,
          last_error: null,
          installations: [
            makeInstallation({
              id: 'inst-b',
              agent: 'codex',
              version: '0.9',
              latest_available: '1.0',
              version_state: 'behind',
            }),
          ],
        },
      ],
    }

    expect(getCurrentInstallations(detail, 'all').map((i) => i.id)).toEqual(['inst-a', 'inst-b'])
    expect(getCurrentInstallations(detail, 'Ubuntu-24.04').map((i) => i.id)).toEqual(['inst-b'])
    expect(getCurrentInstallations(null, 'all')).toEqual([])
  })
})
