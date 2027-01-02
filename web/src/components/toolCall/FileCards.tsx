import { useMemo, useState } from 'react'
import {
  asNonEmptyString,
  asNumber,
  asRecord,
  extractFilePath,
  splitFilePath,
  toTextOrNull,
  type ToolCallPayload,
} from './helpers'
import { CopyButton, ToolOutputBox } from './ToolPrimitives'

// 2. File Modifications & Diffs Card
export function FileEditCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const [viewMode, setViewMode] = useState<'unified' | 'split'>('unified')
  const input = asRecord(call?.input) || {}
  const rawFilePath = extractFilePath(call?.input)
  const filePath = typeof rawFilePath === 'string' && rawFilePath ? rawFilePath : 'unknown file'
  const toolName = call?.name || 'edit_file'

  // Extract Diff inputs
  const targetContent = toTextOrNull(input.TargetContent ?? input.old_string ?? input.old_content)
  const replacementContent = toTextOrNull(
    input.ReplacementContent ?? input.new_string ?? input.new_content
  )
  const codeContent = toTextOrNull(input.CodeContent ?? input.content)
  const patchContent = toTextOrNull(input.patch ?? input.diff)

  const startLine = asNumber(input.StartLine ?? input.start_line)
  const endLine = asNumber(input.EndLine ?? input.end_line)
  const isOverwrite = input.Overwrite === true
  const isAppend = input.Append === true
  const instruction =
    asNonEmptyString(input.Instruction) ||
    asNonEmptyString(input.Description) ||
    asNonEmptyString(input.description) ||
    asNonEmptyString(input.toolSummary)

  const { dirPart, baseName } = splitFilePath(filePath)

  // Calculate lines for stats
  const targetLines = useMemo(
    () => (targetContent ? targetContent.split('\n') : []),
    [targetContent]
  )
  const replacementLines = useMemo(
    () => (replacementContent ? replacementContent.split('\n') : []),
    [replacementContent]
  )

  const hasBeforeAfter = targetContent !== null && replacementContent !== null

  return (
    <div className="tool-unified-card tool-file-card">
      {/* File Header */}
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">📝</span>
          <span className="tool-name-badge">{toolName}</span>
          <span
            className={`tool-action-badge ${
              hasBeforeAfter
                ? 'edit'
                : isOverwrite
                  ? 'overwrite'
                  : isAppend
                    ? 'append'
                    : 'create'
            }`}
          >
            {hasBeforeAfter ? 'Edit' : isOverwrite ? 'Overwrite' : isAppend ? 'Append' : 'Write'}
          </span>
          {startLine && endLine && (
            <span className="tool-range-badge">
              L{startLine}-L{endLine}
            </span>
          )}
          {hasBeforeAfter && (
            <div className="diff-stat-badge">
              <span className="diff-stat-del">-{targetLines.length}</span>
              <span className="diff-stat-add">+{replacementLines.length}</span>
            </div>
          )}
        </div>
        <div className="tool-header-right">
          {hasBeforeAfter && (
            <div className="diff-toggle-group">
              <button
                className={`diff-toggle-btn ${viewMode === 'unified' ? 'active' : ''}`}
                onClick={() => setViewMode('unified')}
                type="button"
              >
                Unified
              </button>
              <button
                className={`diff-toggle-btn ${viewMode === 'split' ? 'active' : ''}`}
                onClick={() => setViewMode('split')}
                type="button"
              >
                Split
              </button>
            </div>
          )}
          <CopyButton text={filePath} label="Copy Path" />
        </div>
      </div>

      {/* Prominent File Path Bar */}
      <div className="tool-file-path-bar">
        <span className="tool-file-icon">📄</span>
        <span className="tool-file-path-text" title={filePath}>
          <span className="tool-file-dir">{dirPart}</span>
          <strong className="tool-file-base">{baseName}</strong>
        </span>
      </div>

      {/* Instruction Pill */}
      {instruction && (
        <div className="tool-card-instruction">
          <span className="tool-instruction-icon">💬</span>
          <span className="tool-instruction-text">{instruction}</span>
        </div>
      )}

      {/* Diff / Code Body */}
      {hasBeforeAfter ? (
        viewMode === 'unified' ? (
          <div className="tool-diff-container">
            {targetLines.map((line: string, idx: number) => (
              <div key={`del-${idx}`} className="diff-line diff-del">
                <span className="diff-lineno">{startLine ? startLine + idx : ''}</span>
                <span className="diff-gutter">-</span>
                <span className="diff-text">{line}</span>
              </div>
            ))}
            {replacementLines.map((line: string, idx: number) => (
              <div key={`add-${idx}`} className="diff-line diff-add">
                <span className="diff-lineno">{startLine ? startLine + idx : ''}</span>
                <span className="diff-gutter">+</span>
                <span className="diff-text">{line}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="split-diff-grid">
            <div className="split-diff-col">
              <div className="split-diff-col-header del">
                Original (-{targetLines.length} lines)
              </div>
              <div className="tool-diff-container">
                {targetLines.map((line: string, idx: number) => (
                  <div key={idx} className="diff-line diff-del">
                    <span className="diff-gutter">-</span>
                    <span className="diff-text">{line}</span>
                  </div>
                ))}
              </div>
            </div>
            <div className="split-diff-col">
              <div className="split-diff-col-header add">
                Replacement (+{replacementLines.length} lines)
              </div>
              <div className="tool-diff-container">
                {replacementLines.map((line: string, idx: number) => (
                  <div key={idx} className="diff-line diff-add">
                    <span className="diff-gutter">+</span>
                    <span className="diff-text">{line}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )
      ) : patchContent ? (
        <div className="tool-diff-container">
          {patchContent.split('\n').map((line: string, idx: number) => {
            const isAdd = line.startsWith('+') && !line.startsWith('+++')
            const isDel = line.startsWith('-') && !line.startsWith('---')
            const isHunk = line.startsWith('@@')
            return (
              <div
                key={idx}
                className={`diff-line ${
                  isAdd ? 'diff-add' : isDel ? 'diff-del' : isHunk ? 'diff-hunk' : 'diff-ctx'
                }`}
              >
                <span className="diff-gutter">{isAdd ? '+' : isDel ? '-' : ' '}</span>
                <span className="diff-text">{line}</span>
              </div>
            )
          })}
        </div>
      ) : codeContent ? (
        <div className="tool-code-preview-block">
          <div className="tool-code-preview-header">
            <span>+{codeContent.split('\n').length} lines content</span>
            <CopyButton text={codeContent} label="Copy Code" />
          </div>
          <pre className="tool-code-pre">{codeContent}</pre>
        </div>
      ) : null}

      {/* Paired Output */}
      {output && <ToolOutputBox output={output} />}
    </div>
  )
}

// 3. File Reading Card
export function FileReadCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const input = asRecord(call?.input) || {}
  const rawFilePath = extractFilePath(call?.input)
  const filePath = typeof rawFilePath === 'string' && rawFilePath ? rawFilePath : 'unknown file'
  const toolName = call?.name || 'view_file'
  const startLine = asNumber(input.StartLine ?? input.start_line ?? input.offset)
  const endLine = asNumber(input.EndLine ?? input.end_line ?? input.limit)
  const summary =
    asNonEmptyString(input.toolAction) ||
    asNonEmptyString(input.toolSummary) ||
    asNonEmptyString(input.description)

  const { dirPart, baseName } = splitFilePath(filePath)

  return (
    <div className="tool-unified-card tool-read-card">
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">📖</span>
          <span className="tool-name-badge">{toolName}</span>
          {startLine !== undefined && endLine !== undefined ? (
            <span className="tool-range-badge">
              L{startLine}-L{endLine}
            </span>
          ) : startLine !== undefined ? (
            <span className="tool-range-badge">From L{startLine}</span>
          ) : null}
          {summary && <span className="tool-summary-tag">{summary}</span>}
        </div>
        <div className="tool-header-right">
          <CopyButton text={filePath} label="Copy Path" />
        </div>
      </div>

      <div className="tool-file-path-bar">
        <span className="tool-file-icon">📄</span>
        <span className="tool-file-path-text" title={filePath}>
          <span className="tool-file-dir">{dirPart}</span>
          <strong className="tool-file-base">{baseName}</strong>
        </span>
      </div>

      {output && <ToolOutputBox output={output} defaultExpanded={false} />}
    </div>
  )
}
