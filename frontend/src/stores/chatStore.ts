import { create } from 'zustand'
import { immer } from 'zustand/middleware/immer'
import { ROOT, type MsgNode, type ParentKey, type ServerMessage, type ThreadTree } from '../types/chat'
import { leafOf } from './treeSelectors'

const key = (p: string | null): ParentKey => p ?? ROOT

export function toNode(r: ServerMessage): MsgNode {
  return {
    id: r.id,
    threadId: r.thread_id,
    parentId: r.parent_id,
    siblingIndex: r.sibling_index,
    role: r.role,
    status: r.status,
    content: r.content ?? '',
    thinking: r.thinking_content ?? undefined,
    mcpToolCalls: r.mcp_tool_calls ?? [],
    agentSteps: r.agent_steps ?? [],
    citations: r.citations ?? [],
    artifacts: r.artifacts ?? [],
    model: r.model ?? undefined,
    usage: r.usage ?? undefined,
    feedback: r.feedback ?? null,
    createdAt: r.created_at,
  }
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

export const useChatStore = create<ChatState>()(
  immer((set) => ({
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
      for (let id: string | null = activeLeafId; id && nodes[id]; id = nodes[id].parentId) {
        selected[key(nodes[id].parentId)] = id
      }
      set({ tree: { threadId, nodes, children, selected, activeLeafId } })
    },

    upsertNode(n) {
      set((s) => {
        const t = s.tree
        if (!t) return
        const isNew = !t.nodes[n.id]
        t.nodes[n.id] = n
        if (isNew) {
          const list = (t.children[key(n.parentId)] ??= [])
          list.push(n.id)
          list.sort((a, b) => t.nodes[a].siblingIndex - t.nodes[b].siblingIndex)
        }
        t.selected[key(n.parentId)] = n.id // a new node becomes the selected branch
        t.activeLeafId = n.id
      })
    },

    replaceId(tempId, realId, patch) {
      set((s) => {
        const t = s.tree
        const n = t?.nodes[tempId]
        if (!t || !n) return
        delete t.nodes[tempId]
        t.nodes[realId] = { ...n, ...patch, id: realId, optimistic: false }
        const pk = key(n.parentId)
        t.children[pk] = (t.children[pk] ?? []).map((c) => (c === tempId ? realId : c))
        t.children[pk].sort((a, b) => t.nodes[a].siblingIndex - t.nodes[b].siblingIndex)
        if (t.selected[pk] === tempId) t.selected[pk] = realId
        // Re-parent children that were attached to the temp id (assistant under a temp user node).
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
      set((s) => {
        const n = s.tree?.nodes[id]
        if (n) Object.assign(n, patch)
      })
    },

    selectSibling(parent, siblingId) {
      set((s) => {
        if (!s.tree) return
        s.tree.selected[parent] = siblingId
        s.tree.activeLeafId = leafOf(s.tree, siblingId)
      })
    },

    removeSubtree(id) {
      set((s) => {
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
        t.children[pk] = (t.children[pk] ?? []).filter((c) => c !== id)
        if (t.selected[pk] === id) {
          const rest = t.children[pk]
          if (rest.length) t.selected[pk] = rest[rest.length - 1]
          else delete t.selected[pk]
        }
        t.activeLeafId = t.selected[pk] ? leafOf(t, t.selected[pk]) : pk === ROOT ? null : pk
      })
    },

    reset() {
      set({ tree: null })
    },
  })),
)
