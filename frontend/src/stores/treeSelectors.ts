import { ROOT, type ParentKey, type ThreadTree } from '../types/chat'

/** Follow selected[] (falling back to the newest child) from `fromId` down to a leaf. */
export function leafOf(t: ThreadTree, fromId: string): string {
  let id = fromId
  for (;;) {
    const kids = t.children[id]
    if (!kids?.length) return id
    const sel = t.selected[id]
    id = sel && t.nodes[sel] ? sel : kids[kids.length - 1]
  }
}

/** Root-to-leaf list of node ids that the UI renders. O(depth). */
export function resolveActivePath(t: ThreadTree | null): string[] {
  if (!t) return []
  const path: string[] = []
  let parent: ParentKey = ROOT
  for (;;) {
    const kids: string[] | undefined = t.children[parent]
    if (!kids?.length) break
    const sel: string | undefined = t.selected[parent]
    const id: string = sel && t.nodes[sel] ? sel : kids[kids.length - 1]
    path.push(id)
    parent = id
  }
  return path
}

export interface SiblingInfo {
  index: number
  count: number
  prevId?: string
  nextId?: string
}

export function siblingInfo(t: ThreadTree, id: string): SiblingInfo {
  const pk: ParentKey = t.nodes[id].parentId ?? ROOT
  const sibs = t.children[pk] ?? [id]
  const i = sibs.indexOf(id)
  return { index: i + 1, count: sibs.length, prevId: sibs[i - 1], nextId: sibs[i + 1] }
}
