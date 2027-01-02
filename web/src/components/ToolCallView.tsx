import { classifyTool, type ToolCallPayload } from './toolCall/helpers'
import { ToolOutputBox } from './toolCall/ToolPrimitives'
import { CommandExecutionCard } from './toolCall/CommandCard'
import { FileEditCard, FileReadCard } from './toolCall/FileCards'
import { GenericToolCard, McpToolCard, WebSearchCard } from './toolCall/MiscCards'

export type {
  ToolCallPayload,
  ToolCategory,
  ToolOutputStatus,
  WebTarget,
} from './toolCall/helpers'

export {
  extractToolCommand,
  extractFilePath,
  safeHttpUrl,
  extractWebTarget,
  classifyTool,
  parseToolOutputStatus,
} from './toolCall/helpers'

export { CopyButton, ToolStatusBadge, ToolOutputBox } from './toolCall/ToolPrimitives'
export { CommandExecutionCard } from './toolCall/CommandCard'
export { FileEditCard, FileReadCard } from './toolCall/FileCards'
export {
  WebSearchCard,
  McpToolCard,
  GenericParamPills,
  GenericToolCard,
} from './toolCall/MiscCards'

// Master Unified Tool Call & Output View
export function ToolCallView({
  call,
  output,
}: {
  call: ToolCallPayload | null | undefined
  output?: string | null
}) {
  // If call is missing and only output is provided (orphan output)
  if (!call && output) {
    return (
      <div className="tool-unified-card tool-standalone-output">
        <ToolOutputBox output={output} />
      </div>
    )
  }

  const category = classifyTool(call?.name || '', call?.input)

  switch (category) {
    case 'command':
      return <CommandExecutionCard call={call} output={output} />
    case 'file_edit':
      return <FileEditCard call={call} output={output} />
    case 'file_read':
      return <FileReadCard call={call} output={output} />
    case 'web_search':
      return <WebSearchCard call={call} output={output} />
    case 'mcp':
      return <McpToolCard call={call} output={output} />
    case 'generic':
    default:
      return <GenericToolCard call={call} output={output} />
  }
}

// Backward-compatible alias
export function ToolCallItemView({ call }: { call: ToolCallPayload }) {
  return <ToolCallView call={call} output={null} />
}

// Backward-compatible alias
export function ToolResultView({ content }: { content: string }) {
  return <ToolOutputBox output={content} />
}

export default ToolCallView
