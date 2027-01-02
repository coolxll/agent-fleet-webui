import React, { useMemo, useState } from 'react'
import { parseToolOutputStatus, type ToolOutputStatus } from './helpers'

// Copy Button Component
export function CopyButton({
  text,
  label = 'Copy',
  copiedLabel = 'Copied!',
  title,
  className = '',
}: {
  text: string
  label?: string
  copiedLabel?: string
  title?: string
  className?: string
}) {
  const [copied, setCopied] = useState(false)

  const handleCopy = (e: React.MouseEvent) => {
    e.stopPropagation()
    navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <button
      className={`tool-copy-btn ${copied ? 'copied' : ''} ${className}`}
      onClick={handleCopy}
      title={title || label}
      type="button"
    >
      {copied ? `✓ ${copiedLabel}` : `📋 ${label}`}
    </button>
  )
}

// Status Badge Component
export function ToolStatusBadge({ status }: { status: ToolOutputStatus }) {
  if (status.isError) {
    return <span className="tool-status-badge error">✕ {status.label}</span>
  }
  if (status.isSuccess) {
    return <span className="tool-status-badge success">✓ {status.label}</span>
  }
  return <span className="tool-status-badge info">⚡ {status.label}</span>
}

// Tool Output Box with collapsible line preview & copy
export function ToolOutputBox({
  output,
  status,
  defaultExpanded = false,
}: {
  output: string
  status?: ToolOutputStatus
  defaultExpanded?: boolean
}) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const lines = useMemo(() => (output || '').split('\n'), [output])
  const totalLines = lines.length
  const PREVIEW_LIMIT = 8
  const isLong = totalLines > PREVIEW_LIMIT

  const detectedStatus = useMemo(
    () => status || parseToolOutputStatus(output),
    [status, output]
  )

  const displayContent = useMemo(() => {
    if (!isLong || expanded) return output
    return lines.slice(0, PREVIEW_LIMIT).join('\n')
  }, [isLong, expanded, output, lines])

  return (
    <div className="tool-output-box">
      <div className="tool-output-header">
        <div className="tool-output-header-left">
          <ToolStatusBadge status={detectedStatus} />
          <span className="tool-output-lines-count">
            {totalLines} {totalLines === 1 ? 'line' : 'lines'}
            {isLong && !expanded && ` (showing ${PREVIEW_LIMIT})`}
          </span>
        </div>
        <div className="tool-output-header-right">
          {isLong && (
            <button
              className="tool-expand-btn"
              onClick={() => setExpanded(!expanded)}
              type="button"
            >
              {expanded ? '▲ Collapse' : `▼ Show all ${totalLines} lines`}
            </button>
          )}
          <CopyButton text={output} label="Copy Output" />
        </div>
      </div>

      <div className="tool-output-pre-wrapper">
        <pre className="tool-output-pre">{displayContent}</pre>
        {isLong && !expanded && <div className="tool-output-fade" />}
      </div>
    </div>
  )
}
