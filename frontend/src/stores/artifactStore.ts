import { create } from 'zustand'
import type { ArtifactRef } from '../types/chat'

export type DrawerTab = 'preview' | 'code'

interface ArtifactState {
  /** The artifact shown in the drawer, or null when closed. */
  open: ArtifactRef | null
  /** Version being viewed. null means "latest". */
  version: number | null
  tab: DrawerTab
  /** Unsaved edit text. null means not editing. */
  draft: string | null
  openArtifact(a: ArtifactRef, tab?: DrawerTab): void
  close(): void
  setVersion(v: number | null): void
  setTab(t: DrawerTab): void
  startEdit(current: string): void
  setDraft(text: string): void
  discardEdit(): void
}

/** Artifacts the drawer can show as text. Files (images, pdf, xlsx...) are downloads only. */
export const TEXT_TYPES = new Set(['html', 'react', 'svg', 'mermaid', 'markdown', 'code', 'text', 'csv', 'python-output'])

export function isTextArtifact(a: Pick<ArtifactRef, 'type' | 'content'>): boolean {
  return TEXT_TYPES.has(a.type) || a.content !== undefined
}

export const useArtifactStore = create<ArtifactState>()((set, get) => ({
  open: null,
  version: null,
  tab: 'preview',
  draft: null,
  openArtifact: (a, tab = 'preview') => {
    const cur = get().open
    // re-opening the same artifact keeps the viewed version; a different one starts fresh
    set({ open: a, tab, version: cur?.id === a.id ? get().version : null, draft: cur?.id === a.id ? get().draft : null })
  },
  close: () => set({ open: null, version: null, draft: null, tab: 'preview' }),
  setVersion: (version) => set({ version, draft: null }),
  setTab: (tab) => set({ tab }),
  startEdit: (current) => set({ draft: current, tab: 'code' }),
  setDraft: (draft) => set({ draft }),
  discardEdit: () => set({ draft: null }),
}))

/** Swap in a newer record of the open artifact (for example after the model updates it mid-stream). */
export function refreshOpenArtifact(a: ArtifactRef): void {
  const { open } = useArtifactStore.getState()
  if (open && open.id === a.id) useArtifactStore.setState({ open: { ...open, ...a }, version: null })
}
