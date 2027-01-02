import type { ReactNode } from 'react'
import {
  asRecord,
  extractToolCommand,
  formatCwdDisplay,
  parseToolOutputStatus,
  tokenizeCommand,
  type ToolCallPayload,
} from './helpers'
import { CopyButton, ToolOutputBox } from './ToolPrimitives'

function renderHighlightedCommand(cmd: string): ReactNode {
  const tokens = tokenizeCommand(cmd)
  if (tokens.length === 0) return cmd

  return tokens.map((tok) => {
    if (tok.type === 'text') return tok.value
    const cls =
      tok.type === 'str'
        ? 'cmd-token-str'
        : tok.type === 'flag'
          ? 'cmd-token-flag'
          : tok.type === 'op'
            ? 'cmd-token-op'
            : 'cmd-token-bin'
    return (
      <span key={tok.index} className={cls}>
        {tok.value}
      </span>
    )
  })
}

// 1. Command Execution Card
export function CommandExecutionCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const inputObj = asRecord(call?.input)
  const cmd = extractToolCommand(call?.input) || ''
  const cwd = inputObj ? inputObj.Cwd || inputObj.cwd || inputObj.dir || null : null
  const persistent = Boolean(inputObj?.RunPersistent)
  const toolName = call?.name || 'run_command'
  const status = output ? parseToolOutputStatus(output) : undefined

  return (
    <div className="tool-unified-card tool-cmd-card">
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">💻</span>
          <span className="tool-name-badge">{toolName}</span>
          {Boolean(cwd) && (
            <span className="tool-cwd-badge" title={`Working directory: ${String(cwd)}`}>
              📁 {formatCwdDisplay(String(cwd))}
            </span>
          )}
          {persistent && <span className="tool-badge-pill">persistent</span>}
        </div>
        <div className="tool-header-right">
          <CopyButton text={cmd} label="Copy command" />
        </div>
      </div>

      <div className="tool-cmd-body">
        <span className="tool-cmd-prompt">$</span>
        <code className="tool-cmd-code">{renderHighlightedCommand(cmd)}</code>
      </div>

      {output && <ToolOutputBox output={output} status={status} />}
    </div>
  )
}
