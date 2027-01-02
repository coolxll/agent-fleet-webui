export interface ToolCallPayload {
  id?: string
  name?: string
  input?: unknown
}

export type ToolCategory =
  | 'command'
  | 'file_edit'
  | 'file_read'
  | 'web_search'
  | 'mcp'
  | 'generic'

export interface ToolOutputStatus {
  isError: boolean
  isSuccess: boolean
  code?: number | null
  label: string
}

export interface WebTarget {
  url?: string
  query?: string
  domain?: string
}

export interface SplitFilePath {
  dirPart: string
  baseName: string
}

export interface CommandToken {
  type: 'text' | 'str' | 'flag' | 'op' | 'bin'
  value: string
  index: number
}

export function asRecord(val: unknown): Record<string, unknown> | null {
  return val !== null && typeof val === 'object' && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null
}

export function asNonEmptyString(val: unknown): string | undefined {
  return typeof val === 'string' && val.length > 0 ? val : undefined
}

export function asNumber(val: unknown): number | undefined {
  return typeof val === 'number' ? val : undefined
}

export function toTextOrNull(val: unknown): string | null {
  if (val === null || val === undefined) return null
  if (typeof val === 'string') return val
  try {
    return JSON.stringify(val, null, 2)
  } catch {
    return String(val)
  }
}

export function splitFilePath(filePath: string): SplitFilePath {
  const slashIdx = filePath.lastIndexOf('/')
  return {
    dirPart: slashIdx !== -1 ? filePath.slice(0, slashIdx + 1) : '',
    baseName: slashIdx !== -1 ? filePath.slice(slashIdx + 1) : filePath,
  }
}

export function formatCwdDisplay(cwd: string): string {
  return cwd.replace(/^\/Users\/[^/]+/, '~')
}

export function tokenizeCommand(cmd: string): CommandToken[] {
  const tokens: CommandToken[] = []
  const tokenRegex =
    /(["'][^"']*["']|--[a-zA-Z0-9_-]+|-[a-zA-Z0-9]+|\|\||&&|\||;|>|>>|\b(?:git|npm|pnpm|yarn|cargo|docker|python|python3|pytest|node|cat|ls|grep|find|curl|chmod|cp|mv|rm|mkdir|echo|export|cd|sed|awk)\b)/g
  let lastIdx = 0
  let match: RegExpExecArray | null

  while ((match = tokenRegex.exec(cmd)) !== null) {
    if (match.index > lastIdx) {
      tokens.push({
        type: 'text',
        value: cmd.slice(lastIdx, match.index),
        index: lastIdx,
      })
    }
    const val = match[0]
    let type: CommandToken['type'] = 'bin'
    if (val.startsWith('"') || val.startsWith("'")) {
      type = 'str'
    } else if (val.startsWith('-')) {
      type = 'flag'
    } else if (['&&', '||', '|', ';', '>', '>>'].includes(val)) {
      type = 'op'
    }
    tokens.push({ type, value: val, index: match.index })
    lastIdx = match.index + val.length
  }

  if (lastIdx < cmd.length) {
    tokens.push({
      type: 'text',
      value: cmd.slice(lastIdx),
      index: lastIdx,
    })
  }

  return tokens
}

// Extract shell command string
export function extractToolCommand(input: unknown): string | null {
  if (!input) return null
  if (typeof input === 'string') {
    const mBash = input.match(/Bash\(\{\s*command:\s*(["'])([\s\S]*?)\1\s*\}\)/)
    if (mBash) {
      try {
        return JSON.parse(`"${mBash[2]}"`)
      } catch {
        return mBash[2]
      }
    }
    return input
  }
  const obj = asRecord(input)
  if (obj) {
    if (obj.CommandLine) {
      const c = obj.CommandLine
      return typeof c === 'string' && c.startsWith('"') && c.endsWith('"')
        ? c.slice(1, -1)
        : typeof c === 'string'
          ? c
          : String(c)
    }
    if (typeof obj.command === 'string' && obj.command) return obj.command
    if (typeof obj.cmd === 'string' && obj.cmd) return obj.cmd
    if (obj.code) {
      const mBash = String(obj.code).match(/Bash\(\{\s*command:\s*(["'])([\s\S]*?)\1\s*\}\)/)
      if (mBash) {
        try {
          return JSON.parse(`"${mBash[2]}"`)
        } catch {
          return mBash[2]
        }
      }
      return typeof obj.code === 'string' ? obj.code : JSON.stringify(obj.code)
    }
  }
  return null
}

// Extract file path info
export function extractFilePath(input: unknown): string | null {
  if (!input) return null
  if (typeof input === 'string') {
    return input.startsWith('/') || input.startsWith('./') || input.includes('/') ? input : null
  }
  const obj = asRecord(input)
  if (obj) {
    const firstChange = Array.isArray(obj.changes) ? asRecord(obj.changes[0]) : null
    const raw =
      obj.AbsolutePath ||
      obj.TargetFile ||
      obj.file_path ||
      obj.filePath ||
      obj.path ||
      firstChange?.path ||
      null
    return typeof raw === 'string' ? raw : raw != null ? String(raw) : null
  }
  return null
}

// Validate that a URL uses an explicit http: or https: scheme
export function safeHttpUrl(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  const trimmed = raw.trim()
  if (!trimmed) return null
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href
    }
    return null
  } catch {
    return null
  }
}

// Extract web URL or search query
export function extractWebTarget(input: unknown): WebTarget | null {
  if (!input) return null
  if (typeof input === 'string') {
    const safeUrl = safeHttpUrl(input)
    if (safeUrl) {
      return { url: safeUrl }
    }
    return null
  }
  const obj = asRecord(input)
  if (obj) {
    const url = safeHttpUrl(obj.url || obj.Url || obj.uri || obj.link) ?? undefined
    const query =
      asNonEmptyString(obj.query) ||
      asNonEmptyString(obj.search_query) ||
      asNonEmptyString(obj.q)
    const domain = asNonEmptyString(obj.domain) || asNonEmptyString(obj.site)
    if (url || query) {
      return { url, query, domain }
    }
  }
  return null
}

// Classify tool by name and payload
export function classifyTool(toolName: string, input: unknown): ToolCategory {
  const name = (toolName || '').toLowerCase()
  const obj = asRecord(input)

  // 1. Command Execution
  if (
    [
      'bash',
      'run_command',
      'exec_command',
      'execute_command',
      'shell',
      'terminal',
      'commandexecution',
      'repl',
      'exec',
      'cmd',
      'powershell',
      'zsh',
      'sh',
    ].some((c) => name.includes(c)) ||
    (obj && (obj.CommandLine || (obj.command && !name.includes('sql'))))
  ) {
    return 'command'
  }

  // 2. File Modifications & Diffs
  if (
    [
      'replace_file_content',
      'write_to_file',
      'edit_file',
      'file_edit',
      'edit',
      'patch',
      'filechange',
      'apply_diff',
      'create_file',
      'overwrite_file',
      'str_replace_editor',
      'insert_code',
    ].some((f) => name.includes(f)) ||
    (obj &&
      ((obj.TargetContent !== undefined && obj.ReplacementContent !== undefined) ||
        (obj.old_string !== undefined && obj.new_string !== undefined) ||
        (obj.TargetFile && obj.CodeContent !== undefined) ||
        obj.patch !== undefined ||
        obj.diff !== undefined))
  ) {
    return 'file_edit'
  }

  // 3. File Reading
  if (
    [
      'view_file',
      'read_file',
      'cat',
      'filereadtool',
      'read',
      'open_file',
      'readfile',
      'head',
      'tail',
    ].some((r) => name.includes(r)) ||
    (obj && obj.AbsolutePath && !obj.TargetContent && !obj.CodeContent)
  ) {
    return 'file_read'
  }

  // 4. Web & Search
  if (
    [
      'search_web',
      'web_search',
      'read_url_content',
      'read_url',
      'fetch',
      'browser',
      'web',
      'google_search',
      'browse',
      'curl',
      'http_request',
    ].some((w) => name.includes(w)) ||
    (obj && (obj.query !== undefined || obj.url !== undefined || obj.Url !== undefined))
  ) {
    return 'web_search'
  }

  // 5. MCP Tools
  if (
    name.includes('mcp') ||
    name.startsWith('call_mcp') ||
    (obj && obj.ServerName && obj.ToolName)
  ) {
    return 'mcp'
  }

  // 6. Generic tools
  return 'generic'
}

// Parse exit code and success/error status from tool output string
export function parseToolOutputStatus(
  output?: string | null,
  explicitCode?: number | null
): ToolOutputStatus {
  if (explicitCode !== undefined && explicitCode !== null) {
    if (explicitCode === 0) {
      return { isSuccess: true, isError: false, code: 0, label: 'Exit code 0 (Success)' }
    }
    return {
      isSuccess: false,
      isError: true,
      code: explicitCode,
      label: `Exit code ${explicitCode} (Error)`,
    }
  }

  if (!output || typeof output !== 'string') {
    return { isSuccess: true, isError: false, code: null, label: 'Success' }
  }

  // Check exit code patterns
  const mExit = output.match(/(?:exited with code|exit code:?|returncode:?|code:?)\s*(\d+)/i)
  if (mExit) {
    const code = parseInt(mExit[1], 10)
    if (code === 0) {
      return { isSuccess: true, isError: false, code: 0, label: 'Exit code 0 (Success)' }
    }
    return {
      isSuccess: false,
      isError: true,
      code,
      label: `Exit code ${code} (Error)`,
    }
  }

  // Check common error keywords
  const isErr =
    output.includes('Traceback (most recent call last):') ||
    output.includes('npm ERR!') ||
    output.includes('Command failed:') ||
    output.includes('command not found') ||
    output.includes('Permission denied') ||
    output.includes('FAILED') ||
    /\b(SyntaxError|TypeError|ValueError|AssertionError|ReferenceError)\b/.test(output)

  if (isErr) {
    return { isSuccess: false, isError: true, code: null, label: 'Error' }
  }

  return { isSuccess: true, isError: false, code: null, label: 'Success' }
}
