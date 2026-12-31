import type { ModelInfo, ServerMessage, ThreadSummary } from '../types/chat'
import { authHeaders } from './queryClient'
import { refreshAccessToken, setAccessToken } from './token'

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message)
  }
}

export interface User {
  id: string
  email: string
  display_name: string
  role: 'admin' | 'user'
  avatar_url?: string | null
  settings: Record<string, unknown>
}

export interface Persona {
  id: string
  name: string
  description: string
  icon: string | null
  system_prompt: string
  default_model: string | null
  temperature: number | null
  top_p: number | null
  max_tokens: number | null
  enabled_tools: string[]
  conversation_starters: string[]
  visibility: 'private' | 'shared' | 'public'
  is_owner: boolean
}

export interface Memory {
  id: string
  content: string
  category: string
  is_enabled: boolean
  created_at: string
}

export interface AdminUser {
  id: string
  email: string
  display_name: string
  role: 'admin' | 'user'
  is_active: boolean
  last_login_at: string | null
}

export interface AdminModel extends ModelInfo {
  id: string
  upstream_name: string
  visibility: 'all' | 'admin' | 'restricted'
  is_enabled: boolean
}

export interface McpServer {
  id: string
  scope: 'builtin' | 'global' | 'user'
  name: string
  display_name: string
  description: string
  transport: string
  url: string | null
  status: 'healthy' | 'unreachable' | 'auth_failed' | 'unknown'
  last_error: string | null
  is_enabled: boolean
  requires_approval: boolean
  has_auth: boolean
  tools: Array<{ name: string; description: string }>
  preference: { is_enabled: boolean }
}

export interface McpServerInput {
  name: string
  display_name: string
  url: string
  scope?: 'user' | 'global'
  auth?: { type: 'none' | 'bearer' | 'header'; token?: string; headers?: Record<string, string> }
  requires_approval?: boolean
}

export interface Collection {
  id: string
  name: string
  description: string
  visibility: 'private' | 'shared' | 'public'
  settings: { chunk_size: number; chunk_overlap: number }
  document_count?: number
  updated_at: string
}

export type DocumentStatus = 'queued' | 'processing' | 'ready' | 'failed'

export interface KbDocument {
  id: string
  collection_id: string
  filename: string
  mime_type: string
  size_bytes: number
  status: DocumentStatus
  progress: number
  error: string | null
  page_count: number | null
  chunk_count: number | null
  created_at: string
}

export interface UploadResult {
  items: Array<{ id: string; filename: string; status: string }>
  skipped: Array<{ filename: string; reason: 'duplicate' | 'unsupported_type' | 'empty' }>
}

async function raw(path: string, init: RequestInit): Promise<Response> {
  return fetch(`/api${path}`, {
    ...init,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...authHeaders(), ...(init.headers ?? {}) },
  })
}

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  let res = await raw(path, init)
  if (res.status === 401 && retry && !path.startsWith('/auth/login') && !path.startsWith('/auth/refresh')) {
    const token = await refreshAccessToken() // single flight: concurrent 401s share one refresh
    if (token) res = await raw(path, init)
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(res.status, body?.error?.code ?? 'error', body?.error?.message ?? `HTTP ${res.status}`)
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T)
}

const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) })

/** Multipart upload. No Content-Type header: the browser must set it so the boundary is included. */
async function uploadFiles(path: string, files: File[], retry = true): Promise<UploadResult> {
  const form = new FormData()
  for (const f of files) form.append('files', f, f.name)
  const send = () => fetch(`/api${path}`, { method: 'POST', body: form, credentials: 'same-origin', headers: authHeaders() })
  let res = await send()
  if (res.status === 401 && retry) {
    const token = await refreshAccessToken()
    if (token) res = await send()
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(res.status, body?.error?.code ?? 'error', body?.error?.message ?? `HTTP ${res.status}`)
  }
  return (await res.json()) as UploadResult
}

/** Authenticated binary GET (images and files can't use a bare <img src> because the token is a header). */
async function fetchBlob(path: string, retry = true): Promise<Blob> {
  const send = () => fetch(`/api${path}`, { credentials: 'same-origin', headers: authHeaders() })
  let res = await send()
  if (res.status === 401 && retry) {
    const token = await refreshAccessToken()
    if (token) res = await send()
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(res.status, body?.error?.code ?? 'error', body?.error?.message ?? `HTTP ${res.status}`)
  }
  return res.blob()
}

/** Authenticated request with a custom body (multipart or JSON) returning a Blob or parsed JSON, with one refresh retry. */
async function sendRaw(path: string, init: RequestInit, retry = true): Promise<Response> {
  const send = () => fetch(`/api${path}`, { credentials: 'same-origin', ...init, headers: { ...authHeaders(), ...(init.headers ?? {}) } })
  let res = await send()
  if (res.status === 401 && retry) {
    const token = await refreshAccessToken()
    if (token) res = await send()
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string } } | null
    throw new ApiError(res.status, body?.error?.code ?? 'error', body?.error?.message ?? `HTTP ${res.status}`)
  }
  return res
}

function formWith(field: string, file: Blob, name: string, extra: Record<string, string> = {}): FormData {
  const form = new FormData()
  form.append(field, file, name)
  for (const [k, v] of Object.entries(extra)) form.append(k, v)
  return form
}

export interface Attachment {
  upload_id: string
  name: string
  mime: string
  size: number
  kind: 'image' | 'pdf' | 'audio' | 'code' | 'doc'
  url: string
}

export interface ArtifactVersionInfo {
  version: number
  source: 'model' | 'user'
  created_at: string | null
}

export interface ArtifactMeta {
  id: string
  message_id: string
  type: string
  title: string | null
  language: string | null
  mime: string | null
  versions: ArtifactVersionInfo[]
}

export interface Transcript {
  text: string
  language: string | null
  duration_s: number | null
}

export interface ShareResult {
  token: string
  url: string
  expires_at: string | null
}

export interface SharedThread {
  title: string
  shared_at: string
  messages: Array<{ role: 'user' | 'assistant'; content: string; model: string | null; created_at: string | null }>
}

export interface ThreadDetail {
  thread: ThreadSummary
  messages: ServerMessage[]
}

export const api = {
  // auth
  register: (email: string, password: string, display_name: string) =>
    request<{ user: User }>('/auth/register', json('POST', { email, password, display_name })),
  login: async (email: string, password: string) => {
    const r = await request<{ access_token: string; user: User }>('/auth/login', json('POST', { email, password }))
    setAccessToken(r.access_token)
    return r.user
  },
  logout: async () => {
    await request<void>('/auth/logout', json('POST'), false).catch(() => undefined)
    setAccessToken(null)
  },
  me: () => request<{ user: User }>('/auth/me').then((r) => r.user),
  patchMe: (body: Record<string, unknown>) => request<{ user: User }>('/auth/me', json('PATCH', body)).then((r) => r.user),
  changePassword: (current_password: string, new_password: string) =>
    request<void>('/auth/change-password', json('POST', { current_password, new_password })),

  // threads and messages
  listThreads: (q?: string, archived = false) => {
    const params = new URLSearchParams()
    if (q) params.set('q', q)
    if (archived) params.set('archived', 'true')
    const query = params.toString()
    return request<{ items: ThreadSummary[]; next_cursor: string | null }>(`/threads${query ? `?${query}` : ''}`)
  },
  getThread: (id: string) => request<ThreadDetail>(`/threads/${id}`),
  patchThread: (id: string, body: Record<string, unknown>) => request<ThreadSummary>(`/threads/${id}`, json('PATCH', body)),
  deleteThread: (id: string) => request<void>(`/threads/${id}`, json('DELETE')),
  deleteMessage: (id: string) => request<void>(`/messages/${id}`, json('DELETE')),
  feedback: (id: string, feedback: -1 | 0 | 1) => request<ServerMessage>(`/messages/${id}`, json('PATCH', { feedback })),
  models: () => request<{ items: ModelInfo[] }>('/models'),

  // personas
  personas: (scope: 'mine' | 'shared' | 'all' = 'all') => request<{ items: Persona[] }>(`/personas?scope=${scope}`),
  createPersona: (body: Partial<Persona>) => request<Persona>('/personas', json('POST', body)),
  patchPersona: (id: string, body: Partial<Persona>) => request<Persona>(`/personas/${id}`, json('PATCH', body)),
  deletePersona: (id: string) => request<void>(`/personas/${id}`, json('DELETE')),
  duplicatePersona: (id: string) => request<Persona>(`/personas/${id}/duplicate`, json('POST')),

  // memories
  memories: (q?: string) => request<{ items: Memory[] }>(`/memories${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  addMemory: (content: string) => request<Memory>('/memories', json('POST', { content })),
  patchMemory: (id: string, body: Partial<Memory>) => request<Memory>(`/memories/${id}`, json('PATCH', body)),
  deleteMemory: (id: string) => request<void>(`/memories/${id}`, json('DELETE')),
  clearMemories: () => request<void>('/memories', { method: 'DELETE', headers: { 'X-Confirm': 'delete-all' } }),
  memorySettings: () => request<{ enabled: boolean }>('/memories/settings'),
  setMemoryEnabled: (enabled: boolean) => request<{ enabled: boolean }>('/memories/settings', json('PUT', { enabled })),

  // MCP servers
  mcpServers: () => request<{ items: McpServer[] }>('/mcp-servers'),
  createMcpServer: (body: McpServerInput) => request<McpServer>('/mcp-servers', json('POST', body)),
  patchMcpServer: (id: string, body: Record<string, unknown>) => request<McpServer>(`/mcp-servers/${id}`, json('PATCH', body)),
  deleteMcpServer: (id: string) => request<void>(`/mcp-servers/${id}`, json('DELETE')),
  refreshMcpServer: (id: string) => request<McpServer>(`/mcp-servers/${id}/refresh`, json('POST')),
  testMcpTool: (id: string, tool: string, args: Record<string, unknown>) =>
    request<{ status: string; summary: string; duration_ms: number }>(`/mcp-servers/${id}/test`, json('POST', { tool, args })),
  setMcpPreference: (id: string, is_enabled: boolean) =>
    request<{ is_enabled: boolean }>(`/mcp-servers/${id}/preference`, json('PUT', { is_enabled })),
  getPersonaMcp: (personaId: string) =>
    request<{ items: Array<{ server_id: string; allowed_tools: string[] | null }> }>(`/personas/${personaId}/mcp-servers`),
  setPersonaMcp: (personaId: string, items: Array<{ server_id: string; allowed_tools: string[] | null }>) =>
    request<{ items: unknown[] }>(`/personas/${personaId}/mcp-servers`, json('PUT', { items })),

  // knowledge base
  collections: () => request<{ items: Collection[] }>('/collections'),
  createCollection: (body: { name: string; description?: string }) => request<Collection>('/collections', json('POST', body)),
  patchCollection: (id: string, body: Record<string, unknown>) => request<Collection>(`/collections/${id}`, json('PATCH', body)),
  deleteCollection: (id: string) => request<void>(`/collections/${id}`, json('DELETE')),
  documents: (collectionId: string) =>
    request<{ items: KbDocument[]; next_cursor: string | null }>(`/collections/${collectionId}/documents`),
  uploadDocuments: (collectionId: string, files: File[]) => uploadFiles(`/collections/${collectionId}/documents`, files),
  reindexDocument: (id: string) => request<{ status: string }>(`/documents/${id}/reindex`, json('POST')),
  deleteDocument: (id: string) => request<void>(`/documents/${id}`, json('DELETE')),
  getPersonaCollections: (personaId: string) => request<{ collection_ids: string[] }>(`/personas/${personaId}/collections`),
  setPersonaCollections: (personaId: string, collection_ids: string[]) =>
    request<{ collection_ids: string[] }>(`/personas/${personaId}/collections`, json('PUT', { collection_ids })),

  // artifacts
  downloadArtifact: (id: string, version?: number) =>
    fetchBlob(`/artifacts/${id}/download${version ? `?version=${version}` : ''}`),
  artifact: (id: string) => request<ArtifactMeta>(`/artifacts/${id}`),
  artifactVersion: (id: string, n: number) =>
    request<ArtifactVersionInfo & { content: string }>(`/artifacts/${id}/versions/${n}`),
  addArtifactVersion: (id: string, content: string) =>
    request<{ version: number }>(`/artifacts/${id}/versions`, json('POST', { content, source: 'user' })),

  // attachments
  uploadAttachment: async (file: File) =>
    (await sendRaw('/uploads', { method: 'POST', body: formWith('file', file, file.name) })).json() as Promise<Attachment>,
  deleteUpload: (id: string) => request<void>(`/uploads/${id}`, json('DELETE')),
  fetchFile: async (url: string) => (await sendRaw(url.replace(/^\/api/, ''), {})).blob(),

  // voice
  transcribe: async (audio: Blob, language?: string) =>
    (await sendRaw('/voice/stt', {
      method: 'POST',
      body: formWith('audio', audio, 'recording.webm', language ? { language } : {}),
    })).json() as Promise<Transcript>,
  speak: async (body: { text?: string; message_id?: string; voice?: string; speed?: number }) =>
    (await sendRaw('/voice/tts', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json' },
    })).blob(),
  voices: () => request<{ items: Array<{ id: string; name: string; language: string | null }> }>('/voice/voices'),

  // sharing
  shareThread: (id: string, expires_in_days?: number) =>
    request<ShareResult>(`/threads/${id}/share`, json('POST', expires_in_days ? { expires_in_days } : {})),
  unshareThread: (id: string) => request<void>(`/threads/${id}/share`, json('DELETE')),
  sharedThread: (token: string) => request<SharedThread>(`/shared/${encodeURIComponent(token)}`),

  // admin
  adminUsers: (q?: string) => request<{ items: AdminUser[] }>(`/admin/users${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  adminPatchUser: (id: string, body: { role?: string; is_active?: boolean }) =>
    request<AdminUser>(`/admin/users/${id}`, json('PATCH', body)),
  adminModels: () => request<{ items: AdminModel[] }>('/admin/models'),
  adminPatchModel: (id: string, body: Record<string, unknown>) => request<AdminModel>(`/admin/models/${id}`, json('PATCH', body)),
  adminAudit: () => request<{ items: Array<{ id: number; action: string; target: string | null; created_at: string }> }>('/admin/audit'),
}

let leafTimer: ReturnType<typeof setTimeout> | undefined
/** Debounced persistence of the branch the user is viewing (doc 04, 4.3). */
export function persistActiveLeaf(threadId: string, leafId: string | null): void {
  clearTimeout(leafTimer)
  leafTimer = setTimeout(() => {
    void api.patchThread(threadId, { active_leaf_id: leafId }).catch(() => undefined)
  }, 500)
}
