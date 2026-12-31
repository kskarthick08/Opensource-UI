/** Global keyboard shortcuts (doc 04). Matching is pure so it can be unit-tested without a DOM. */
export type ShortcutAction = 'newChat' | 'focusComposer' | 'toggleSidebar' | 'closeDrawer'

export interface KeyLike {
  key: string
  ctrlKey: boolean
  metaKey: boolean
  shiftKey: boolean
  altKey: boolean
}

/** True when the key press happened inside a field where typing must not be hijacked. */
export function isEditable(target: { tagName?: string; isContentEditable?: boolean } | null): boolean {
  if (!target) return false
  const tag = (target.tagName ?? '').toUpperCase()
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!target.isContentEditable
}

export function matchShortcut(e: KeyLike, editable: boolean, drawerOpen: boolean): ShortcutAction | null {
  const mod = e.ctrlKey || e.metaKey
  const key = e.key.toLowerCase()
  if (mod && e.shiftKey && !e.altKey && key === 'o') return 'newChat'
  if (mod && !e.shiftKey && !e.altKey && key === 'b') return 'toggleSidebar'
  if (mod && !e.shiftKey && !e.altKey && key === 'k') return 'focusComposer'
  if (e.key === 'Escape' && !editable && drawerOpen) return 'closeDrawer'
  return null
}
