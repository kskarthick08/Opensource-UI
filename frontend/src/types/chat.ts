export const ROOT = '__root__' as const
export type ParentKey = string | typeof ROOT

export interface McpToolCall {
  id: string
  server: string
  tool: string
  agent: string
  args?: Record<string, unknown>
  status: 'running' | 'ok' | 'error'
  summary?: string
  duration_ms?: number
}

export interface AgentStep {
  id: string
  agent: string
  kind: string
  label: string
  status: 'running' | 'done' | 'error'
  detail?: unknown
}

export interface Citation {
  n: number
  kind: 'web' | 'rag'
  title: string
  url?: string | null
  doc_id?: string | null
  chunk_id?: string | null
  page?: number | null
  snippet?: string
}

export interface ArtifactRef {
  id: string
  type: string
  title: string
  mime?: string
  version?: number
  language?: string
  content?: string
  url?: string
  op?: 'create' | 'update'
}

export interface Usage {
  prompt_tokens?: number
  completion_tokens?: number
  reasoning_tokens?: number
  ttft_ms?: number
}

/** A message row as returned by GET /api/threads/{id}. */
export interface ServerMessage {
  id: string
  thread_id: string
  parent_id: string | null
  sibling_index: number
  role: 'user' | 'assistant' | 'system' | 'tool'
  status: 'streaming' | 'complete' | 'aborted' | 'error'
  content: string
  thinking_content?: string | null
  mcp_tool_calls?: McpToolCall[]
  agent_steps?: AgentStep[]
  citations?: Citation[]
  artifacts?: ArtifactRef[]
  attachments?: unknown[]
  model?: string | null
  usage?: Usage | null
  feedback?: -1 | 1 | null
  created_at: string
}

export interface MsgNode {
  id: string
  threadId: string
  parentId: string | null
  siblingIndex: number
  role: ServerMessage['role']
  status: ServerMessage['status']
  content: string
  thinking?: string
  mcpToolCalls: McpToolCall[]
  agentSteps: AgentStep[]
  citations: Citation[]
  artifacts: ArtifactRef[]
  model?: string
  usage?: Usage
  feedback?: -1 | 1 | null
  createdAt: string
  optimistic?: boolean
}

export interface ThreadTree {
  threadId: string
  nodes: Record<string, MsgNode>
  children: Record<ParentKey, string[]>
  selected: Record<ParentKey, string>
  activeLeafId: string | null
}

export interface ThreadSummary {
  id: string
  title: string
  is_pinned: boolean
  is_temporary: boolean
  model: string | null
  active_leaf_id: string | null
  updated_at: string
}

export interface ModelInfo {
  alias: string
  display_name: string
  supports_vision: boolean
  supports_reasoning: boolean
  supports_tools: boolean
  context_window: number | null
}

export type StreamPhase = 'connecting' | 'streaming' | 'interrupted' | 'done' | 'error' | 'aborted'

export interface StreamState {
  messageId: string
  threadId: string
  phase: StreamPhase
  content: string
  thinking: string
  mcpCalls: Record<string, McpToolCall>
  agentSteps: Record<string, AgentStep>
  citations: Citation[]
  artifacts: ArtifactRef[]
  usage?: Usage
  lastSeq: number
  error?: { code: string; message: string; retryable: boolean }
  interrupt?: { id: string; kind: string; prompt: string; options?: string[] }
}
