import {
  asNonEmptyString,
  asRecord,
  extractWebTarget,
  safeHttpUrl,
  type ToolCallPayload,
} from './helpers'
import { CopyButton, ToolOutputBox } from './ToolPrimitives'

// 4. Web & Search Card
export function WebSearchCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const input = asRecord(call?.input) || {}
  const webTarget = extractWebTarget(call?.input)
  const safeUrl = safeHttpUrl(webTarget?.url)
  const toolName = call?.name || 'web_search'
  const summary = asNonEmptyString(input.toolAction) || asNonEmptyString(input.toolSummary)

  return (
    <div className="tool-unified-card tool-web-card">
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">🌐</span>
          <span className="tool-name-badge">{toolName}</span>
          {summary && <span className="tool-summary-tag">{summary}</span>}
        </div>
        <div className="tool-header-right">
          {safeUrl && <CopyButton text={safeUrl} label="Copy URL" />}
          {webTarget?.query && !safeUrl && (
            <CopyButton text={webTarget.query} label="Copy Query" />
          )}
        </div>
      </div>

      {webTarget?.query && (
        <div className="tool-search-box">
          <span className="tool-search-icon">🔍</span>
          <span className="tool-search-query">{webTarget.query}</span>
          {webTarget.domain && (
            <span className="tool-search-domain">site:{webTarget.domain}</span>
          )}
        </div>
      )}

      {safeUrl && (
        <div className="tool-url-box">
          <span className="tool-url-icon">🔗</span>
          <a
            href={safeUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="tool-url-link"
          >
            {safeUrl}
          </a>
        </div>
      )}

      {output && <ToolOutputBox output={output} />}
    </div>
  )
}

// Key-Value Pill renderer for parameters
export function GenericParamPills({ input }: { input: unknown }) {
  if (!input || (typeof input === 'object' && Object.keys(input).length === 0)) {
    return null
  }

  if (typeof input !== 'object') {
    return (
      <div className="tool-params-grid">
        <div className="tool-param-pill">
          <span className="tool-param-key">input:</span>
          <span className="tool-param-val">{String(input)}</span>
        </div>
      </div>
    )
  }

  const entries = Object.entries(input as Record<string, unknown>).filter(([k]) => {
    // Hide large duplicated metadata fields if rendered elsewhere
    return !['toolAction', 'toolSummary'].includes(k)
  })

  if (entries.length === 0) return null

  return (
    <div className="tool-params-grid">
      {entries.map(([key, value]) => {
        const valType = typeof value
        if (value === null || value === undefined) {
          return (
            <div key={key} className="tool-param-pill">
              <span className="tool-param-key">{key}:</span>
              <span className="tool-param-val null">null</span>
            </div>
          )
        }
        if (valType === 'boolean') {
          return (
            <div key={key} className="tool-param-pill">
              <span className="tool-param-key">{key}:</span>
              <span className={`tool-param-val boolean ${value ? 'true' : 'false'}`}>
                {value ? 'true' : 'false'}
              </span>
            </div>
          )
        }
        if (valType === 'number') {
          return (
            <div key={key} className="tool-param-pill">
              <span className="tool-param-key">{key}:</span>
              <span className="tool-param-val number">{String(value)}</span>
            </div>
          )
        }
        if (valType === 'string') {
          const str = String(value)
          if (str.length <= 80 && !str.includes('\n')) {
            return (
              <div key={key} className="tool-param-pill">
                <span className="tool-param-key">{key}:</span>
                <span className="tool-param-val string">{str}</span>
              </div>
            )
          }
          return (
            <div key={key} className="tool-param-pill long">
              <span className="tool-param-key">{key}:</span>
              <div className="tool-param-long-box">
                <pre className="tool-param-pre">{str}</pre>
              </div>
            </div>
          )
        }
        if (Array.isArray(value)) {
          if (value.length === 0) {
            return (
              <div key={key} className="tool-param-pill">
                <span className="tool-param-key">{key}:</span>
                <span className="tool-param-val">[]</span>
              </div>
            )
          }
          if (value.every((v) => typeof v === 'string' || typeof v === 'number')) {
            return (
              <div key={key} className="tool-param-pill">
                <span className="tool-param-key">{key}:</span>
                <span className="tool-param-val">[{value.join(', ')}]</span>
              </div>
            )
          }
        }
        // Complex object fallback
        return (
          <div key={key} className="tool-param-pill long">
            <span className="tool-param-key">{key}:</span>
            <div className="tool-param-long-box">
              <pre className="tool-param-pre">{JSON.stringify(value, null, 2)}</pre>
            </div>
          </div>
        )
      })}
    </div>
  )
}

// 5. MCP Tool Card
export function McpToolCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const input = asRecord(call?.input) || {}
  const serverName =
    asNonEmptyString(input.ServerName) ||
    asNonEmptyString(input.server_name) ||
    asNonEmptyString(input.server) ||
    'mcp'
  const toolName =
    asNonEmptyString(input.ToolName) ||
    asNonEmptyString(input.tool_name) ||
    asNonEmptyString(input.tool) ||
    call?.name ||
    'tool'
  const args = input.Arguments || input.arguments || input.args || {}

  return (
    <div className="tool-unified-card tool-mcp-card">
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">🔌</span>
          <span className="tool-name-badge">MCP</span>
          <span className="tool-mcp-server-badge">{serverName}</span>
          <span className="tool-mcp-tool-badge">→ {toolName}</span>
        </div>
      </div>

      {/* Render parameters as key-value pill cards */}
      <GenericParamPills input={args} />

      {output && <ToolOutputBox output={output} />}
    </div>
  )
}

// 6. Generic Tool Card
export function GenericToolCard({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  const name = call?.name || 'tool'
  const input = asRecord(call?.input)
  const summary =
    asNonEmptyString(input?.toolSummary) ||
    asNonEmptyString(input?.toolAction) ||
    asNonEmptyString(input?.description)

  return (
    <div className="tool-unified-card tool-generic-card">
      <div className="tool-card-header">
        <div className="tool-header-left">
          <span className="tool-type-icon">🛠️</span>
          <span className="tool-name-badge">{name}</span>
          {summary && <span className="tool-summary-tag">{summary}</span>}
        </div>
      </div>

      <GenericParamPills input={call?.input} />

      {output && <ToolOutputBox output={output} />}
    </div>
  )
}
