import { refreshOpenArtifact } from '../stores/artifactStore'
import { pushDelta, flushNow, useStreamStore } from '../stores/streamStore'
import type { AgentStep, ArtifactRef, Citation, McpToolCall, Usage } from '../types/chat'

export interface SseData {
  seq?: number
  [k: string]: unknown
}

/** Apply one SSE event to the stream store. Low-frequency events go straight in, text is rAF-buffered. */
export function dispatchEvent(id: string, event: string, data: SseData): void {
  const st = useStreamStore.getState()
  switch (event) {
    case 'token':
      pushDelta(id, 'token', String(data.t ?? ''))
      break
    case 'thinking':
      pushDelta(id, 'thinking', String(data.t ?? ''))
      break
    case 'agent_step': {
      const step = data as unknown as AgentStep
      st.patch(id, (s) => {
        s.agentSteps[step.id] = { ...s.agentSteps[step.id], ...step }
      })
      break
    }
    case 'mcp_tool_start': {
      const call = data as unknown as McpToolCall
      st.patch(id, (s) => {
        s.mcpCalls[call.id] = { ...call, status: 'running' }
      })
      break
    }
    case 'mcp_tool_end': {
      const end = data as unknown as McpToolCall
      st.patch(id, (s) => {
        s.mcpCalls[end.id] = { ...s.mcpCalls[end.id], ...end }
      })
      break
    }
    case 'citation': {
      const c = data as unknown as Citation
      st.patch(id, (s) => {
        if (!s.citations.some((x) => x.n === c.n)) s.citations.push(c)
      })
      break
    }
    case 'artifact': {
      const art = data as unknown as ArtifactRef
      st.patch(id, (s) => {
        const i = s.artifacts.findIndex((a) => a.id === art.id)
        if (i >= 0) s.artifacts[i] = { ...s.artifacts[i], ...art } // an update replaces the earlier record
        else s.artifacts.push(art)
      })
      refreshOpenArtifact(art) // keeps an open drawer in step with a model-driven update
      break
    }
    case 'interrupt':
      st.patch(id, (s) => {
        s.phase = 'interrupted'
        s.interrupt = data as unknown as NonNullable<typeof s.interrupt>
      })
      break
    case 'done':
      flushNow(id)
      st.patch(id, (s) => {
        s.phase = 'done'
        s.usage = data.usage as Usage | undefined
      })
      break
    case 'error':
      flushNow(id)
      st.patch(id, (s) => {
        s.phase = 'error'
        s.error = {
          code: String(data.code ?? 'internal'),
          message: String(data.message ?? 'Something went wrong'),
          retryable: Boolean(data.retryable),
        }
      })
      break
    default:
      break // title, memory_saved: handled by the caller through TanStack Query
  }
}

export function isTerminal(id: string): boolean {
  const p = useStreamStore.getState().streams[id]?.phase
  return p === 'done' || p === 'error' || p === 'aborted' || p === 'interrupted'
}
