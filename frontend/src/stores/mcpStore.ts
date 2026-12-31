import { create } from 'zustand'

interface McpState {
  /** Server names the user switched off for the current chat. Sent as `mcp_exclude` with each message. */
  excluded: string[]
  toggle(name: string): void
  isExcluded(name: string): boolean
  reset(): void
}

export const useMcpStore = create<McpState>()((set, get) => ({
  excluded: [],
  toggle: (name) =>
    set((s) => ({ excluded: s.excluded.includes(name) ? s.excluded.filter((n) => n !== name) : [...s.excluded, name] })),
  isExcluded: (name) => get().excluded.includes(name),
  reset: () => set({ excluded: [] }),
}))

/** Names to send, limited to servers that still exist so a deleted server never lingers in the request. */
export function excludedFor(known: string[], excluded: string[]): string[] {
  const set = new Set(known)
  return excluded.filter((n) => set.has(n))
}
