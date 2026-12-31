import { API_PATHS } from '../config/api'
import { request, requestResponse, type GenerationProvider, type ThreadSummary } from './api'
import { consumeRunEvents, type RunEvent } from './run-events'

export interface StoredMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  position: number
  created_at: string
}

export interface ChatRun {
  id: string
  input_message_id: string
  output_message_id: string | null
  provider: GenerationProvider
  model: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  error_code: string | null
  created_at: string
  updated_at: string
}

export interface TurnInput {
  run_id: string
  message_id: string
  revision: number
  provider: GenerationProvider
  model: string
  content: string
}

export const threadApi = {
  list: (limit = 50, offset = 0) =>
    request<{ threads: ThreadSummary[] }>(`${API_PATHS.chat.threads}?limit=${limit}&offset=${offset}`),
  create: (title = 'New chat') =>
    request<ThreadSummary>(API_PATHS.chat.threads, {
      method: 'POST',
      body: JSON.stringify({ title }),
    }),
  get: (id: string) => request<ThreadSummary>(API_PATHS.chat.thread(id)),
  rename: (id: string, title: string, revision: number) =>
    request<ThreadSummary>(API_PATHS.chat.thread(id), {
      method: 'PATCH',
      body: JSON.stringify({ title, revision }),
    }),
  remove: (id: string) =>
    request<void>(API_PATHS.chat.thread(id), { method: 'DELETE' }),
  messages: (id: string, after = -1, limit = 100) =>
    request<{ messages: StoredMessage[]; revision: number }>(
      `${API_PATHS.chat.messages(id)}?after=${after}&limit=${limit}`,
    ),
  turn: (id: string, input: TurnInput) =>
    request<{ run: ChatRun; revision: number }>(API_PATHS.chat.turns(id), {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  agentTurn: (id: string, input: TurnInput) =>
    request<{ run: ChatRun; revision: number }>(API_PATHS.chat.agentTurn(id), {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  startStream: (id: string, input: TurnInput) =>
    request<{ run: Pick<ChatRun, 'id' | 'status'>; revision: number }>(
      API_PATHS.chat.streamTurn(id), {
        method: 'POST',
        body: JSON.stringify(input),
      },
    ),
  cancelRun: (id: string, runId: string) =>
    request<{ run: ChatRun }>(API_PATHS.chat.cancelRun(id, runId), { method: 'POST' }),
  run: (id: string, runId: string) =>
    request<{ run: ChatRun }>(API_PATHS.chat.run(id, runId)),
  async streamEvents(
    id: string,
    runId: string,
    onEvent: (event: RunEvent) => void,
    after = -1,
    signal?: AbortSignal,
  ): Promise<number> {
    if (!Number.isSafeInteger(after) || after < -1) throw new Error('Invalid event cursor.')
    const response = await requestResponse(`${API_PATHS.chat.runEventsStream(id, runId)}?after=${after}`, {
      headers: { Accept: 'text/event-stream' },
      signal,
    })
    if (!response.headers.get('content-type')?.toLowerCase().startsWith('text/event-stream') || !response.body) {
      throw new Error('Run event stream is unavailable.')
    }
    return consumeRunEvents(response.body, onEvent, after)
  },
}
