# 04 — React State Management and SSE Handling

## 4.1 State ownership

| Concern | Owner | Why |
|---|---|---|
| Server data: thread list, personas, collections, memories, models | **TanStack Query** | Caching, invalidation, retries, pagination |
| One thread's message **tree** (normalized) | `chatStore` (Zustand + immer) | The tree is mutated by streaming and branch actions, and it needs synchronous derived selectors |
| In-flight stream (text buffers, tool and research progress, abort handle) | `streamStore` | High-frequency writes, isolated so they cannot re-render the tree |
| Layout, drawers, composer toggles, theme | `uiStore` (persisted) | Pure client state |
| MCP server registry, tool catalogue, per-user toggles, live tool-call badges | `mcpStore` (registry data itself in TanStack Query) | Live execution state changes per event, the registry is server data (4.6b) |
| Artifacts and the right drawer content | `artifactStore` | Versioned, editable, independent of the message list |

Rules:

1. **Streaming text never enters `chatStore` until the stream ends.** The streaming message renders from `streamStore`. On `done`, `commitStream()` writes the final content into the node in one update.
2. Thread list data lives only in TanStack Query. `chatStore` holds one loaded thread at a time, keyed by `threadId`, so switching threads is a cache hit via `queryClient.getQueryData(['thread', id])`.
3. Selectors must be narrow (`useChatStore(s => s.nodes[id])`) and message components must be `React.memo`'d by id.

## 4.2 Normalized tree: `chatStore`

```ts
// src/stores/chatStore.ts
import { create } from 'zustand'
import { immer } from 'zustand/middleware/immer'

export const ROOT = '__root__' as const
export type ParentKey = string | typeof ROOT

export interface MsgNode {
  id: string
  threadId: string
  parentId: string | null
  siblingIndex: number
  role: 'user' | 'assistant' | 'system' | 'tool'
  status: 'streaming' | 'complete' | 'aborted' | 'error'
  content: string
  thinking?: string
  mcpToolCalls: McpToolCall[]               // rendered as "server -> tool" traces
  agentSteps: AgentStep[]                   // supervisor routing and sub-agent progress
  citations: Citation[]
  artifacts: ArtifactRef[]
  attachments: Attachment[]
  model?: string
  usage?: Usage
  feedback?: -1 | 1 | null
  createdAt: string
  optimistic?: boolean          // temp id, replaced on message_created
}

export interface ThreadTree {
  threadId: string
  nodes: Record<string, MsgNode>
  children: Record<ParentKey, string[]>     // ordered by siblingIndex; ROOT holds root nodes
  selected: Record<ParentKey, string>       // last-selected child per parent (client navigation state)
  activeLeafId: string | null               // mirrors server threads.active_leaf_id
}

interface ChatState {
  tree: ThreadTree | null
  loadTree(threadId: string, rows: ServerMessage[], activeLeafId: string | null): void
  upsertNode(n: MsgNode): void
  replaceId(tempId: string, realId: string, patch?: Partial<MsgNode>): void
  commitStream(id: string, patch: Partial<MsgNode>): void
  selectSibling(parent: ParentKey, siblingId: string): void
  removeSubtree(id: string): void
  reset(): void
}

const key = (p: string | null): ParentKey => p ?? ROOT

export const useChatStore = create<ChatState>()(
  immer((set, get) => ({
    tree: null,

    loadTree(threadId, rows, activeLeafId) {
      const nodes: Record<string, MsgNode> = {}
      const children: Record<ParentKey, string[]> = {}
      for (const r of rows) {
        nodes[r.id] = toNode(r)
        ;(children[key(r.parent_id)] ??= []).push(r.id)
      }
      for (const k in children) {
        children[k].sort((a, b) => nodes[a].siblingIndex - nodes[b].siblingIndex)
      }
      // Rebuild "selected" by walking from the active leaf up to the root.
      const selected: Record<ParentKey, string> = {}
      for (let id: string | null = activeLeafId; id; id = nodes[id]?.parentId ?? null) {
        selected[key(nodes[id]?.parentId ?? null)] = id
      }
      set({ tree: { threadId, nodes, children, selected, activeLeafId } })
    },

    upsertNode(n) {
      set(s => {
        const t = s.tree
        if (!t) return
        const isNew = !t.nodes[n.id]
        t.nodes[n.id] = n
        if (isNew) {
          const list = (t.children[key(n.parentId)] ??= [])
          list.push(n.id)
          list.sort((a, b) => t.nodes[a].siblingIndex - t.nodes[b].siblingIndex)
        }
        t.selected[key(n.parentId)] = n.id            // a new node becomes the selected branch
      })
    },

    replaceId(tempId, realId, patch) {
      set(s => {
        const t = s.tree
        const n = t?.nodes[tempId]
        if (!t || !n) return
        delete t.nodes[tempId]
        t.nodes[realId] = { ...n, ...patch, id: realId, optimistic: false }
        const pk = key(n.parentId)
        t.children[pk] = t.children[pk].map(c => (c === tempId ? realId : c))
        if (t.selected[pk] === tempId) t.selected[pk] = realId
        // Re-parent children that were attached to the temp id (assistant under temp user node).
        if (t.children[tempId]) {
          t.children[realId] = t.children[tempId]
          delete t.children[tempId]
          for (const c of t.children[realId]) t.nodes[c].parentId = realId
        }
        if (t.selected[tempId]) {
          t.selected[realId] = t.selected[tempId]
          delete t.selected[tempId]
        }
        if (t.activeLeafId === tempId) t.activeLeafId = realId
      })
    },

    commitStream(id, patch) {
      set(s => {
        const n = s.tree?.nodes[id]
        if (n) Object.assign(n, patch)
      })
    },

    selectSibling(parent, siblingId) {
      set(s => {
        if (!s.tree) return
        s.tree.selected[parent] = siblingId
        s.tree.activeLeafId = leafOf(s.tree, siblingId)
      })
    },

    removeSubtree(id) {
      set(s => {
        const t = s.tree
        if (!t || !t.nodes[id]) return
        const pk = key(t.nodes[id].parentId)
        const drop = (nid: string) => {
          for (const c of t.children[nid] ?? []) drop(c)
          delete t.children[nid]
          delete t.selected[nid]
          delete t.nodes[nid]
        }
        drop(id)
        t.children[pk] = (t.children[pk] ?? []).filter(c => c !== id)
        if (t.selected[pk] === id) {
          const rest = t.children[pk]
          if (rest.length) t.selected[pk] = rest[rest.length - 1]; else delete t.selected[pk]
        }
        t.activeLeafId = t.selected[pk] ? leafOf(t, t.selected[pk]) : pk === ROOT ? null : pk
      })
    },

    reset() { set({ tree: null }) },
  })),
)
```

## 4.3 Active path and the `< 1/N >` branch navigator

The visible conversation is the chain of **selected** children from the root down. The `selected` map is the single source of truth for which branch is shown.

```ts
// src/stores/treeSelectors.ts
import { ROOT, type ParentKey, type ThreadTree } from './chatStore'

/** Follow selected[] (falling back to the newest child) from `fromId` down to a leaf. */
export function leafOf(t: ThreadTree, fromId: string): string {
  let id = fromId
  for (;;) {
    const kids = t.children[id]
    if (!kids?.length) return id
    id = t.selected[id] && t.nodes[t.selected[id]] ? t.selected[id] : kids[kids.length - 1]
  }
}

/** Root-to-leaf list of node ids that the UI renders. O(depth). */
export function resolveActivePath(t: ThreadTree | null): string[] {
  if (!t) return []
  const path: string[] = []
  let parent: ParentKey = ROOT
  for (;;) {
    const kids = t.children[parent]
    if (!kids?.length) break
    const id = t.selected[parent] && t.nodes[t.selected[parent]] ? t.selected[parent] : kids[kids.length - 1]
    path.push(id)
    parent = id
  }
  return path
}

export interface SiblingInfo { index: number; count: number; prevId?: string; nextId?: string }

export function siblingInfo(t: ThreadTree, id: string): SiblingInfo {
  const pk: ParentKey = t.nodes[id].parentId ?? ROOT
  const sibs = t.children[pk]
  const i = sibs.indexOf(id)
  return { index: i + 1, count: sibs.length, prevId: sibs[i - 1], nextId: sibs[i + 1] }
}
```

React bindings. Selectors return primitives or stable arrays so unrelated updates do not re-render:

```ts
// returns a stable array reference unless the path really changed
export const useActivePathIds = () =>
  useChatStore(s => resolveActivePath(s.tree), shallow)          // zustand/shallow

export const useSiblingInfo = (id: string) =>
  useChatStore(s => (s.tree && s.tree.nodes[id] ? siblingInfo(s.tree, id) : null), shallow)
```

### Switching branches

```ts
function goToSibling(id: string, dir: -1 | 1) {
  const { tree, selectSibling } = useChatStore.getState()
  if (!tree) return
  const info = siblingInfo(tree, id)
  const target = dir === -1 ? info.prevId : info.nextId
  if (!target) return
  selectSibling(tree.nodes[id].parentId ?? ROOT, target)         // also recomputes activeLeafId
  persistActiveLeaf(tree.threadId)                               // debounced
}
```

Behavior:

- Switching to sibling `k` automatically shows that sibling's own **last-selected descendants**, because `leafOf` follows `selected` at every level. Each branch remembers where the user left it.
- The `< 1/N >` control is rendered on any node whose `count > 1`: user messages (edited variants) and assistant messages (regenerations).
- **Persist** `activeLeafId` with a debounced `PATCH /api/threads/{id} { active_leaf_id }` (500 ms, `keepalive: true` on `pagehide`). The server stores only the leaf, so a reload restores the path through the parent chain (see `loadTree`). Per-branch memory of non-active branches is client-only and is intentionally lost on reload.
- Streaming guard: while a stream is active for this thread, disable the navigator on the streaming node's ancestors, so the target message does not scroll out from under the live output.

### Tree actions that create branches

| UI action | Client steps |
|---|---|
| **Send** | Create optimistic user and assistant nodes under `activeLeafId` (or `ROOT`) with temp ids. `siblingIndex` is a guess and gets corrected on `message_created`. |
| **Edit prompt** | Optimistic user node with `parentId = original.parentId`, plus an assistant child. The original subtree is untouched and becomes sibling `k-1`. |
| **Regenerate** | Optimistic assistant node with `parentId = userNode.id`. Send `{ parent_id: userNode.id, regenerate: true }`. |
| **Delete branch** | `DELETE /api/messages/{id}`, then `removeSubtree(id)` on success. |

On `message_created` the stream handler calls `replaceId(temp, real, { siblingIndex })` for both nodes, so the `< i/N >` numbers always reflect server truth.

## 4.4 `streamStore` and jank-free token rendering

SSE deltas can arrive faster than the display refreshes (a fast model can emit hundreds per second, and the server coalesces them under backpressure). Applying each one to React state causes a render per token. The fix is a **two-stage buffer**:

1. Network handlers append to a plain mutable buffer **outside React and Zustand** (no allocations, no notifications).
2. A single `requestAnimationFrame` loop flushes the buffer into `streamStore` at most once per frame (about 60 Hz). Many tokens become one state update and one render.

MCP tool, agent step and citation events are low-frequency and go straight into the store.

```ts
// src/stores/streamStore.ts
import { create } from 'zustand'

export interface StreamState {
  messageId: string
  threadId: string
  phase: 'connecting' | 'streaming' | 'interrupted' | 'done' | 'error' | 'aborted'
  content: string                      // flushed text (what React renders)
  thinking: string
  thinkingMs: number                   // for the "Thought for 12s" label
  mcpCalls: Record<string, McpToolCall>  // keyed by tool call id, insertion-ordered (see mcpStore, 4.6b)
  agentSteps: Record<string, AgentStep>  // keyed by step id, so the same id updates in place
  citations: Citation[]
  artifacts: ArtifactRef[]
  lastSeq: number
  error?: { code: string; message: string; retryable: boolean }
  interrupt?: { id: string; kind: string; prompt: string; options?: string[] }
}

interface StreamStore {
  streams: Record<string, StreamState>          // normally a single entry; keyed for multi-tab safety
  init(s: Pick<StreamState, 'messageId' | 'threadId'>): void
  flushText(id: string, dContent: string, dThinking: string): void
  patch(id: string, fn: (s: StreamState) => void): void   // immer-style via zustand/immer
  finish(id: string, phase: StreamState['phase']): void
  clear(id: string): void
}

// ---- stage 1: mutable buffers outside React ---------------------------------
const buf = new Map<string, { c: string; t: string; raf: number }>()

export function pushDelta(id: string, kind: 'token' | 'thinking', text: string) {
  let b = buf.get(id)
  if (!b) buf.set(id, (b = { c: '', t: '', raf: 0 }))
  if (kind === 'token') b.c += text; else b.t += text
  if (!b.raf) {
    b.raf = requestAnimationFrame(() => {
      const cur = buf.get(id)
      if (!cur) return
      cur.raf = 0
      const c = cur.c, t = cur.t
      cur.c = cur.t = ''
      if (c || t) useStreamStore.getState().flushText(id, c, t)   // stage 2: one update per frame
    })
  }
}

/** Call before reading final text (done, error, abort) so no tail is left in the buffer. */
export function flushNow(id: string) {
  const b = buf.get(id)
  if (!b) return
  if (b.raf) cancelAnimationFrame(b.raf)
  const { c, t } = b
  buf.delete(id)
  if (c || t) useStreamStore.getState().flushText(id, c, t)
}
```

**Hidden tab caveat:** browsers pause `requestAnimationFrame` in background tabs, so the buffer would grow while text is not rendered. That is acceptable, since nothing is visible, and `visibilitychange` calls `flushNow` when the tab returns. Do not fall back to `setTimeout` for background flushing. It gets throttled to 1 Hz anyway and would add work for no visible gain.

### Rendering the streaming message

Re-parsing the entire markdown string on every frame is O(n) per frame, which gets expensive for long answers (and Deep Research reports). Instead:

- **Block memoization.** Split `content` into top-level blocks with a cheap splitter on blank lines, **ignoring blank lines inside fenced code blocks** (track an open ` ``` ` fence). Render each block as `<MemoBlock text={block} />` via `React.memo`. All finished blocks keep identical props, so only the last (open) block re-renders per frame.
- **Open fence handling.** If a code fence is unclosed, render the partial block as plain `<pre>` and skip syntax highlighting until it closes. Highlighting a half-written block flickers and wastes CPU.
- **Shiki off the hot path.** Highlight only completed code blocks, lazily (`requestIdleCallback`), with the highlighter created once and cached. Show a plain monospace block until the highlight resolves.
- **Citation pills.** Parse `[n]` with a remark plugin that only matches numbers present in `citations`. Unknown `[n]` stays as text, so `arr[0]` in prose is untouched, and code blocks are skipped.
- **Auto-scroll.** Stay pinned to the bottom only if the user was within about 80 px of it. Use `IntersectionObserver` on a bottom sentinel, not scroll math per frame. A manual scroll up detaches and shows a "Jump to latest" button.

## 4.5 SSE client, `AbortController` and Stop

### Library pitfalls (both cause duplicate messages)

| Default behaviour of `@microsoft/fetch-event-source` | Consequence | Fix |
|---|---|---|
| Closes the stream when the tab becomes hidden and re-opens it when visible | The POST is re-sent, so the user message is duplicated | `openWhenHidden: true` |
| `onerror` returning normally means retry with the same request | The POST is re-sent after any network blip | `onerror` must **throw**. Recovery is the explicit GET reattach below |
| Non-2xx responses are not treated as errors unless `onopen` checks them | A 401 or 429 JSON body is parsed as SSE | Validate status and `content-type` in `onopen` |

### Stream controller

```ts
// src/lib/chatStream.ts
import { fetchEventSource } from '@microsoft/fetch-event-source'

class FatalError extends Error { constructor(public status: number, public body: any) { super(`HTTP ${status}`) } }

const controllers = new Map<string, AbortController>()      // key: assistant message id (or temp id before message_created)

export async function sendMessage(req: SendRequest) {
  const tempAsst = optimisticInsert(req)                      // chatStore: temp user + assistant nodes
  const ac = new AbortController()
  controllers.set(tempAsst, ac)
  useStreamStore.getState().init({ messageId: tempAsst, threadId: req.threadId })

  let realId = tempAsst
  let lastSeq = 0
  const handle = (event: string, data: any) => {
    lastSeq = data.seq ?? lastSeq
    if (event === 'message_created') {
      realId = data.assistant_message.id
      controllers.set(realId, ac); controllers.delete(tempAsst)
      migrateStream(tempAsst, realId)                          // rekey streamStore + buffer
      useChatStore.getState().replaceId(req.tempUserId, data.user_message.id, { siblingIndex: data.user_message.sibling_index })
      useChatStore.getState().replaceId(tempAsst, realId, { siblingIndex: data.assistant_message.sibling_index })
      queryClient.setQueryData(['thread-meta', req.threadId], (m: any) => ({ ...m, title: data.thread.title }))
      return
    }
    dispatchEvent(realId, event, data)                         // see mapping table below
  }

  try {
    await fetchEventSource(`/api/threads/${req.threadId}/messages/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getAccessToken()}` },
      body: JSON.stringify(req.body),
      signal: ac.signal,
      openWhenHidden: true,                                    // never re-POST on tab hide
      async onopen(res) {
        if (res.ok && res.headers.get('content-type')?.includes('text/event-stream')) return
        throw new FatalError(res.status, await res.json().catch(() => null))
      },
      onmessage(ev) {
        if (!ev.event) return                                  // comment pings never reach here
        handle(ev.event, JSON.parse(ev.data))
      },
      onclose() {
        // Server closed the stream. If no terminal event arrived, treat it as a drop.
        if (!isTerminal(realId)) throw new Error('stream closed early')
      },
      onerror(err) { throw err },                              // NEVER auto-retry a POST
    })
  } catch (err) {
    if (ac.signal.aborted) return finishAborted(realId)        // user pressed Stop
    if (err instanceof FatalError && err.status === 401) return retryAfterRefresh(req)   // safe: nothing was created
    if (err instanceof FatalError) return failStream(realId, err)
    await reattach(realId, lastSeq, ac)                        // network drop: resume, never re-POST
  } finally {
    flushNow(realId)
    finalizeStream(realId)                                     // commitStream() into chatStore, invalidate queries
    controllers.delete(realId)
  }
}
```

### Reattach after a drop

```ts
async function reattach(id: string, lastSeq: number, ac: AbortController, attempt = 0): Promise<void> {
  if (ac.signal.aborted || attempt >= 5) return failStream(id, { code: 'connection_lost', retryable: true })
  await sleep(Math.min(1000 * 2 ** attempt, 8000))             // 1s, 2s, 4s, 8s, 8s
  useStreamStore.getState().patch(id, s => { s.phase = 'connecting' })
  try {
    await fetchEventSource(`/api/messages/${id}/stream?last_event_id=${lastSeq}`, {
      headers: { Authorization: `Bearer ${getAccessToken()}` },   // GET is idempotent, so retry is safe here
      signal: ac.signal, openWhenHidden: true,
      onopen: assertSse,
      onmessage: ev => { if (ev.event) { const d = JSON.parse(ev.data); lastSeq = d.seq; dispatchEvent(id, ev.event, d) } },
      onerror: err => { throw err },
    })
  } catch (e) {
    if (!ac.signal.aborted) return reattach(id, lastSeq, ac, attempt + 1)
  }
}
```

The server replays from `last_event_id + 1` out of Redis, so a client that missed 3 seconds of tokens receives them, and `seq` keeps deltas idempotent: the handler drops any event with `seq <= lastSeq`. If the server reports the run already finished, the reattach endpoint returns a terminal frame built from the stored row (doc 03, 3.11).

### Event dispatch

| SSE event | Store effect | Cost |
|---|---|---|
| `token` / `thinking` | `pushDelta(id, kind, t)`, which is rAF-buffered (4.4) | O(1), no render |
| `mcp_tool_start` / `mcp_tool_end` | `streamStore.patch`: upsert `mcpCalls[id]`, and mirror into `mcpStore.live` for the badges | Low frequency |
| `agent_step` | Upsert `agentSteps[id]`, so the same id updates in place | Low |
| `citation` | Append to `citations` (dedupe by `n`) | Low |
| `artifact` | `streamStore.artifacts` plus `artifactStore.upsert()`, and open the drawer on first `create` | Low |
| `memory_saved` | Toast, plus `queryClient.invalidateQueries(['memories'])` | Low |
| `interrupt` | `phase = 'interrupted'` and render an approval card | Low |
| `title` | `queryClient.setQueryData(['threads'], renameThread(...))` | Low |
| `done` | `flushNow`, `phase = 'done'`, store `usage` and `active_leaf_id` | Once |
| `error` | `flushNow`, `phase = 'error'`, show Retry if `retryable` | Once |

Terminal handling (`finalizeStream`) runs once, in `finally`:

1. `flushNow(id)` so the last tokens are in `streamStore`.
2. `chatStore.commitStream(id, { content, thinking, mcpToolCalls, agentSteps, citations, artifacts, usage, status })`, a single immer update. `mcpStore.live` entries for this run are cleared.
3. `streamStore.clear(id)`.
4. `queryClient.invalidateQueries({ queryKey: ['threads'] })`. This reorders the sidebar. Do not refetch the thread's messages, because the store already holds the committed content.

### Stop button

```ts
export async function stopStream(messageId: string) {
  // 1. Tell the server explicitly. A bare disconnect only starts a 20 s grace timer (doc 03, 3.11).
  //    Fire it first, with keepalive so it survives navigation.
  fetch(`/api/messages/${messageId}/cancel`, {
    method: 'POST', keepalive: true, headers: { Authorization: `Bearer ${getAccessToken()}` },
  }).catch(() => {})
  // 2. Stop reading immediately. The UI reacts at once and does not wait for the server.
  controllers.get(messageId)?.abort()
}
```

- After `abort()` the `catch` branch sees `signal.aborted` and calls `finishAborted`, which flushes the buffer and commits whatever text arrived with `status: 'aborted'`. The partial answer stays visible, with a "Stopped" badge and a Regenerate action.
- The server persists the same partial text (`persist_run` from its accumulator), so a reload shows the same content. Because both sides stop at slightly different points, the client may hold a few tokens less than the server. The next `GET /threads/{id}` is authoritative.
- Pressing Escape inside the composer calls `stopStream`. Unmounting the chat view does **not** abort: the stream keeps running and the user can come back to it. Only Stop, delete-thread, and logout abort.
- Logout, token refresh and thread deletion call `abortAll()`, which iterates `controllers`.

### Token refresh during a stream

The access token is only checked at connection time. A 15-minute token that expires mid-stream does not affect the open connection. Reattach calls `getAccessToken()` again, which triggers the refresh flow. A 401 on the **POST** is safe to retry once after refresh, because the server rejects before creating any rows.

## 4.6 `uiStore` and `artifactStore`

### `uiStore` (persisted to `localStorage`, UI preferences only)

```ts
// src/stores/uiStore.ts
import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface UiState {
  sidebarOpen: boolean
  rightDrawer: { open: boolean; tab: 'artifact' | 'sources' | 'code-output'; width: number }
  theme: 'system' | 'light' | 'dark'
  selectedModel: string | null            // model alias
  selectedPersonaId: string | null
  temporaryChat: boolean                  // incognito toggle, sent as is_temporary on thread creation
  composerTools: { webSearch: boolean; deepResearch: boolean; sandbox: boolean; mcpTools: boolean; canvas: boolean }
  toggleTool(k: keyof UiState['composerTools']): void
  openDrawer(tab: UiState['rightDrawer']['tab']): void
  closeDrawer(): void
}

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      sidebarOpen: true,
      rightDrawer: { open: false, tab: 'artifact', width: 520 },
      theme: 'system',
      selectedModel: null,
      selectedPersonaId: null,
      temporaryChat: false,
      composerTools: { webSearch: false, deepResearch: false, sandbox: false, mcpTools: true, canvas: true },
      toggleTool: (k) => set((s) => ({ composerTools: { ...s.composerTools, [k]: !s.composerTools[k] } })),
      openDrawer: (tab) => set((s) => ({ rightDrawer: { ...s.rightDrawer, open: true, tab } })),
      closeDrawer: () => set((s) => ({ rightDrawer: { ...s.rightDrawer, open: false } })),
    }),
    {
      name: 'ui-v1',
      partialize: (s) => ({
        sidebarOpen: s.sidebarOpen, theme: s.theme, selectedModel: s.selectedModel,
        rightDrawer: { ...s.rightDrawer, open: false },   // never restore an open drawer
      }),
      version: 1,
    },
  ),
)
```

Rules: `temporaryChat` is deliberately **not** persisted, so a user cannot forget that incognito is on across sessions. Deep Research is mutually exclusive with Web Search and Sandbox in the composer, because it drives its own search. Toggling Deep Research on switches the others off. Tool toggles are sent per request as `tools: [...]` and are intersected server-side with the persona and the model's capabilities, so the client is never the authority.

### `artifactStore` (Claude Artifacts and ChatGPT Canvas)

```ts
// src/stores/artifactStore.ts
export type ArtifactType = 'html' | 'react' | 'svg' | 'mermaid' | 'markdown' | 'code' | 'python-output'

export interface ArtifactVersion {
  version: number
  content: string               // inline text; large payloads are fetched from `url`
  url?: string                  // presigned MinIO URL
  source: 'model' | 'user'      // user edits create a new version
  createdAt: string
}

export interface Artifact {
  id: string
  messageId: string             // the assistant message that produced it
  type: ArtifactType
  title: string
  language?: string
  versions: ArtifactVersion[]
  viewing: number               // index into versions
  mode: 'preview' | 'code'
}

interface ArtifactState {
  byId: Record<string, Artifact>
  order: string[]               // creation order, for the drawer's artifact picker
  activeId: string | null
  upsertFromEvent(e: ArtifactEvent): void       // op=create creates, op=update appends a version
  setActive(id: string): void
  editLocal(id: string, content: string): void  // debounced PATCH to /api/artifacts/{id}
  setVersion(id: string, index: number): void
  setMode(id: string, m: 'preview' | 'code'): void
  hydrateFromThread(threadId: string, messages: ServerMessage[]): void   // rebuild from messages.artifacts
}
```

Behavior:

- On the **first** `artifact` event with `op: 'create'` during a stream, open the drawer and set `activeId`. Later `update` events append a version without stealing focus if the user switched artifacts.
- Switching branches (`< 1/N >`) re-points the drawer to artifacts of the newly visible messages, via `hydrateFromThread`, which indexes by `messageId`. An artifact belongs to its message, never to the thread.
- **Live rendering of streaming code:** while the model is still writing an artifact (an `artifact` event with `op: 'create'` and partial content), show it in `code` mode only. Switch to `preview` when the artifact is complete, because partial HTML and React rarely render.
- **Sandboxed preview.** HTML, React and SVG render in `<iframe sandbox="allow-scripts" srcdoc=...>` with **no** `allow-same-origin`, so artifact code cannot read the app's cookies or tokens or call `/api` as the user. React artifacts are compiled in a worker (Sucrase or esbuild-wasm), with an import allowlist (`react`, `recharts`, `lucide-react`) served inside the frame. Add a CSP `<meta>` inside `srcdoc` that blocks network access (`default-src 'none'; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'`). Mermaid renders in the same sandbox, with `securityLevel: 'strict'`.
- Parent and frame communicate only through `postMessage` with an origin-and-source check (`event.source === iframe.contentWindow`) for resize and error reporting. A runtime error in the frame is shown in the drawer with an "Ask the model to fix" action, which sends the error text as a new user turn.
- The **Sources** tab lists the message's `citations`. Clicking a pill `[n]` calls `openDrawer('sources')` and scrolls to source `n`. RAG sources show the exact chunk text and page, with a link to the document viewer.
- User edits in the code tab are saved as `source: 'user'` versions, so the model sees the edited content on the next turn (the server injects the latest version into context).

## 4.6b `mcpStore`, MCP tool badges and the agent timeline

### Types

```ts
// src/types/mcp.ts
export interface McpToolCall {
  id: string                       // tool call id from mcp_tool_start
  server: string                   // "web_search"
  tool: string                     // "read_url"
  agent: string                    // "research" | "rag" | "coding"
  args: Record<string, unknown>    // already redacted by the server
  status: 'running' | 'ok' | 'error'
  summary?: string
  durationMs?: number
  startedAt: number
}

export interface AgentStep {
  id: string
  agent: 'supervisor' | 'research' | 'rag' | 'coding' | 'synthesizer'
  kind: 'route' | 'plan' | 'search' | 'read' | 'reflect' | 'tool' | 'write'
  label: string
  status: 'running' | 'done' | 'error'
  detail?: unknown
}

export interface McpServerInfo {          // from GET /api/mcp-servers (TanStack Query)
  id: string; name: string; displayName: string; scope: 'builtin' | 'global' | 'user'
  status: 'unknown' | 'healthy' | 'unreachable' | 'auth_failed'
  isEnabled: boolean; tools: { name: string; description: string }[]
}
```

### `mcpStore`

The registry (server list, tool catalogue, health) is server data and lives in TanStack Query under `['mcp-servers']`. The store keeps only what changes per event or per UI interaction.

```ts
// src/stores/mcpStore.ts
interface McpState {
  live: Record<string, McpToolCall>               // in-flight and just-finished calls of the active stream, by call id
  expanded: Record<string, boolean>               // which traces the user opened (survives re-render, not reload)
  personaDraft: Record<string, string[] | null>   // serverId -> allowed tool names while editing a persona (null = all)
  onStart(e: { id: string; server: string; tool: string; agent: string; args: object }): void
  onEnd(e: { id: string; status: 'ok' | 'error'; summary: string; duration_ms: number }): void
  toggleExpanded(id: string): void
  clearRun(callIds: string[]): void               // called from finalizeStream
}
```

`onStart` and `onEnd` are called from the same `dispatchEvent` branch that patches `streamStore.mcpCalls`. A call without a matching `mcp_tool_end` when the stream ends is marked `error: "interrupted"` in `finalizeStream`, so no badge spins forever.

### UI

| Element | Source | Behaviour |
|---|---|---|
| **Header model badge "MCP Tools"** | `models.supports_tools` | Shown only when the model can call tools. The `MCP Tools` composer pill is disabled with a tooltip otherwise |
| **Composer `MCP Tools` pill** | `uiStore.composerTools.mcpTools` | Opens a popover listing the servers allowed for the selected persona with per-server switches. Disabled servers are sent as `tools` exclusions and persisted per user through `PUT /api/mcp-servers/{id}/preference` |
| **Live tool badges** | `streamStore.mcpCalls` | One chip per call, `server -> tool`, with a spinner, then a check or an error icon and the duration. Chips group by `agent` |
| **Expandable trace** | `MsgNode.mcpToolCalls` | Click a chip to show redacted args, the short `summary`, and status. Full results are never shown, because the server never sends them |
| **Agent timeline** | `streamStore.agentSteps`, then `MsgNode.agentSteps` | A collapsible "Working" block above the answer: supervisor route, plan, searches, reads, "Writing the answer". Collapses to "Worked for 18s" when the stream ends. Deep Research renders it as a checklist with the plan's sub-queries as the `detail` |
| **Interrupt card** | `streamStore.interrupt` | Approve or deny buttons that call `POST /api/messages/{id}/resume` |
| **MCP Servers manager** (sidebar page) | TanStack Query | Lists built-in, global and personal servers with health, tools and a "Refresh tools" action. Users add personal HTTP servers. Admins add global servers and stdio servers. Credentials are write-only fields |

Rendering rules:

- The timeline and the chips render from `streamStore` during a stream and from `chatStore.nodes[id]` afterwards, through one component that takes `{ steps, calls }` so the two phases look identical and a reload shows the same traces.
- Chips are keyed by call id and never remount when status changes, which keeps the spinner animation continuous.
- Tool and server names, summaries and args come from third-party servers for non-built-in servers. Render them as text only (never as HTML or markdown), and truncate long values.

## 4.7 Render performance checklist

| Risk | Mitigation |
|---|---|
| Re-render per token | rAF-buffered `pushDelta` (4.4). One store update per frame at most |
| Whole message list re-renders on stream flush | The streaming message subscribes to `streamStore`, history messages to `chatStore.nodes[id]`. The list renders ids from `useActivePathIds` and each row is `React.memo`'d |
| Re-parsing markdown every frame | Block memoization with an open-fence guard (4.4). Memoize `remarkPlugins` and `rehypePlugins` arrays at module level |
| Long threads (hundreds of messages) | Virtualize with `@tanstack/react-virtual` (dynamic row heights). Keep the streaming row outside the virtualized range, or pinned as the last item |
| KaTeX and Shiki cost | Load both lazily (`import()`), and only when the content contains `$`/`$$` or a fenced block. Highlight completed blocks only |
| Large initial bundle | Route-level `lazy()` for settings, admin and knowledge pages. Dynamic import for the artifact sandbox, Mermaid and the code editor (CodeMirror 6) |
| Zustand selector churn | Always select the narrowest slice. Use `shallow` for arrays and objects. Never `useChatStore()` without a selector |
| Memory growth from `buf` map | `flushNow` deletes the entry. `clear(id)` runs in `finally`, and `abortAll()` clears every entry on logout |
| Scroll jank | Pin to bottom through an `IntersectionObserver` sentinel. Use `overflow-anchor: none` on the list to avoid scroll jumps when markdown reflows |

### Test plan for the state layer

1. **Tree reducers** (Vitest, pure): `loadTree` rebuilds `selected` from `activeLeafId`. `replaceId` re-parents children and moves `selected`. `removeSubtree` falls back to the last sibling or the parent. `resolveActivePath` ends at the leaf and follows remembered branches.
2. **Buffering:** feed 10,000 deltas synchronously and assert that `flushText` is called once per animation frame (fake rAF), and that `flushNow` leaves no tail.
3. **SSE client** (MSW or a mock server): `message_created` swaps ids. An early close triggers GET reattach with the correct `last_event_id`, and **never** a second POST. Duplicate `seq` values are dropped. `abort()` plus the cancel call yields `status: 'aborted'` with the partial content kept.
4. **Hidden tab:** simulate `visibilitychange` mid-stream and assert that no new request is made (`openWhenHidden`).
5. **Playwright e2e:** edit a prompt, regenerate twice, step through `< 1/N >`, reload, and assert that the same branch is restored from `active_leaf_id`.

Next: [05 — REST and SSE API Contract](./05-api-contract.md)
