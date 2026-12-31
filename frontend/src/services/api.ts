import { API_PATHS, apiUrl } from '../config/api'

export interface User {
  id: string
  email: string
  display_name: string
  role: 'admin' | 'user'
  avatar_url?: string | null
}

export type LoginResult =
  | { status: 'authenticated'; user: User }
  | { status: 'mfa_required'; challenge: string }
  | { status: 'mfa_enrollment_required'; challenge: string; secret: string; provisioning_uri: string }

interface SessionResponse { access_token: string; user: User }
type LoginResponse = SessionResponse | Exclude<LoginResult, { status: 'authenticated' }>

export interface ThreadSummary {
  id: string
  title: string
  revision: number
  created_at: string
  updated_at: string
}

export interface Message {
  id: string
  position: number
  role: 'user' | 'model'
  text: string
  truncated: boolean
}

export interface Thread extends ThreadSummary { messages: Message[] }
export interface Model {
  available: boolean
  provider: string
  model: string | null
  fallback_model?: string | null
  allowed_models?: string[]
  streaming?: boolean
  accepts_image_input?: boolean
}
export interface ExpectedModel {
  provider: string
  model: string
  fallback_model: string | null
}

let accessToken: string | null = null
let refreshInFlight: Promise<void> | null = null

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message)
  }
}

async function send(path: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  if (accessToken && path !== API_PATHS.auth.login && path !== API_PATHS.auth.refresh) {
    headers.set('Authorization', `Bearer ${accessToken}`)
  }
  return fetch(apiUrl(path), { ...options, headers, credentials: 'same-origin' })
}

async function refresh(): Promise<void> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const perform = async (): Promise<void> => {
        const response = await send(API_PATHS.auth.refresh, { method: 'POST' })
        if (!response.ok) {
          accessToken = null
          throw new ApiError(response.status, 'unauthorized', 'Your session has expired. Please log in again.')
        }
        const data = await response.json() as { access_token: string }
        accessToken = data.access_token
      }
      if (navigator.locks) await navigator.locks.request('moa-auth-refresh', perform)
      else await perform()
    })().finally(() => { refreshInFlight = null })
  }
  return refreshInFlight
}

export async function requestResponse(path: string, options: RequestInit = {}): Promise<Response> {
  const previousToken = accessToken
  let response = await send(path, options)
  if (response.status === 401 && previousToken && path !== API_PATHS.auth.login && path !== API_PATHS.auth.refresh) {
    if (accessToken === previousToken) await refresh()
    response = await send(path, options)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(response.status, body?.error?.code ?? 'error', body?.error?.message ?? `HTTP ${response.status}`)
  }
  return response
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await requestResponse(path, options)
  return response.status === 204 ? undefined as T : await response.json() as T
}

const json = (body: unknown): string => JSON.stringify(body)

export const auth = {
  async login(email: string, password: string): Promise<LoginResult> {
    accessToken = null
    const data = await request<LoginResponse>(API_PATHS.auth.login, {
      method: 'POST', body: json({ email, password }),
    })
    if ('access_token' in data && typeof data.access_token === 'string' && data.user) {
      accessToken = data.access_token
      return { status: 'authenticated', user: data.user }
    }
    if ('status' in data && (data.status === 'mfa_required' || data.status === 'mfa_enrollment_required') && typeof data.challenge === 'string') return data
    throw new Error('Invalid login response.')
  },
  async verifyMfa(challenge: string, code: string, enrollment: boolean): Promise<User> {
    const data = await request<SessionResponse>(enrollment ? API_PATHS.auth.mfaEnroll : API_PATHS.auth.mfaVerify, {
      method: 'POST', body: json({ challenge, code }),
    })
    if (typeof data.access_token !== 'string' || !data.user) throw new Error('Invalid verification response.')
    accessToken = data.access_token
    return data.user
  },
  register(email: string, password: string, display_name: string): Promise<{ message: string }> {
    return request(API_PATHS.auth.register, { method: 'POST', body: json({ email, password, display_name }) })
  },
  verifyEmail(token: string): Promise<{ message: string }> {
    return request(API_PATHS.auth.verifyEmail, { method: 'POST', body: json({ token }) })
  },
  resendVerification(email: string): Promise<{ message: string }> {
    return request(API_PATHS.auth.resendVerification, { method: 'POST', body: json({ email }) })
  },
  resetPassword(token: string, new_password: string, code?: string): Promise<{ message: string }> {
    return request(API_PATHS.auth.resetPassword, { method: 'POST', body: json({ token, new_password, ...(code ? { code } : {}) }) })
  },
  forgotPassword(email: string): Promise<unknown> {
    return request(API_PATHS.auth.forgotPassword, { method: 'POST', body: json({ email }) })
  },
  async changePassword(current_password: string, new_password: string, code?: string): Promise<void> {
    await request(API_PATHS.auth.changePassword, {
      method: 'POST', body: json({ current_password, new_password, ...(code ? { code } : {}) }),
    })
    accessToken = null
  },
  async restore(): Promise<User | null> {
    try {
      await refresh()
      return (await request<{ user: User }>(API_PATHS.auth.me)).user
    } catch {
      accessToken = null
      return null
    }
  },
  async logout(): Promise<void> {
    await request(API_PATHS.auth.logout, { method: 'POST' })
    accessToken = null
  },
}

export type Provider = 'openai' | 'anthropic' | 'gemini'
export type GenerationProvider = Provider | 'vertex_dev'
export interface ProviderConfig { provider: GenerationProvider; models: string[]; configured: boolean }
export interface LlmMessage { role: 'user' | 'assistant'; content: string }

export const llm = {
  providers: () => request<{ providers: ProviderConfig[] }>(API_PATHS.llm.providers),
  save: (provider: Provider, models: string[], apiKey?: string) =>
    request<ProviderConfig>(API_PATHS.llm.provider(provider), {
      method: 'PUT', body: json({ models, ...(apiKey ? { api_key: apiKey } : {}) }),
    }),
  remove: (provider: Provider) => request<void>(API_PATHS.llm.provider(provider), { method: 'DELETE' }),
  generate: (provider: GenerationProvider, model: string, messages: LlmMessage[]) =>
    request<{ text: string }>(API_PATHS.llm.generate, {
      method: 'POST', body: json({ provider, model, messages }),
    }),
}

export const chat = {
  model: () => request<Model>(API_PATHS.chat.model),
  list: () => request<{ threads: ThreadSummary[] }>(API_PATHS.chat.threads),
  create: () => request<ThreadSummary>(API_PATHS.chat.threads, { method: 'POST' }),
  get: (id: string) => request<Thread>(API_PATHS.chat.thread(id)),
  rename: (id: string, title: string, revision: number) =>
    request<ThreadSummary>(API_PATHS.chat.thread(id), { method: 'PATCH', body: json({ title, revision }) }),
  turn: (id: string, text: string, revision: number, expected_model: ExpectedModel, message_id: string | null = null) =>
    request<Thread>(API_PATHS.chat.turns(id), { method: 'POST', body: json({ text, revision, expected_model, message_id }) }),
  async stream(id: string, text: string, revision: number, expected_model: ExpectedModel, onToken: (token: string) => void, signal: AbortSignal, image?: { data: string; type: string }): Promise<Thread> {
    const response = await requestResponse(API_PATHS.chat.stream(id), {
      method: 'POST', signal,
      body: json({ text, revision, expected_model, ...(image ? { image_base64: image.data, image_media_type: image.type } : {}) }),
    })
    if (!response.body) throw new Error('Streaming is unavailable.')
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let exhausted = false
    try {
      while (true) {
        const { value, done } = await reader.read()
        buffer = (buffer + decoder.decode(value, { stream: !done })).replace(/\r\n/g, '\n')
        let boundary: number
        while ((boundary = buffer.indexOf('\n\n')) !== -1) {
          const frame = buffer.slice(0, boundary)
          buffer = buffer.slice(boundary + 2)
          const lines = frame.split('\n')
          const kind = lines.find((line) => line.startsWith('event:'))?.slice(6).trim()
          const data = lines.filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trimStart()).join('\n')
          if (!data) continue
          const payload: unknown = JSON.parse(data)
          if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new Error('Invalid stream event.')
          const event = payload as { text?: unknown; code?: unknown; thread?: unknown }
          if (kind === 'token' && typeof event.text === 'string') onToken(event.text)
          if (kind === 'error') throw new ApiError(502, typeof event.code === 'string' ? event.code : 'stream_error', 'Chat stream failed.')
          if (kind === 'done') {
            if (!event.thread || typeof event.thread !== 'object' || Array.isArray(event.thread)) throw new Error('Invalid saved-turn confirmation.')
            const result = event.thread as Partial<Thread>
            if (result.id !== id || typeof result.title !== 'string' || typeof result.created_at !== 'string' ||
                typeof result.updated_at !== 'string' || !Number.isSafeInteger(result.revision) || result.revision! <= revision ||
                !Array.isArray(result.messages) || !result.messages.every((message) =>
                  message !== null && typeof message === 'object' && typeof message.id === 'string' &&
                  Number.isSafeInteger(message.position) && message.position >= 0 &&
                  (message.role === 'user' || message.role === 'model') && typeof message.text === 'string' && typeof message.truncated === 'boolean')) {
              throw new Error('Invalid saved-turn confirmation.')
            }
            return result as Thread
          }
        }
        if (done) { exhausted = true; break }
      }
    } finally {
      if (!exhausted) void reader.cancel().catch(() => {})
      reader.releaseLock()
    }
    throw new Error('Stream ended without confirming the saved turn.')
  },
}
