import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export interface ComposerTools {
  webSearch: boolean
  deepResearch: boolean
  sandbox: boolean
  mcpTools: boolean
  canvas: boolean
}

interface UiState {
  sidebarOpen: boolean
  theme: 'system' | 'light' | 'dark'
  selectedModel: string | null
  temporaryChat: boolean
  composerTools: ComposerTools
  selectedCollections: string[]
  setSidebarOpen(open: boolean): void
  toggleCollection(id: string): void
  clearCollections(): void
  setTheme(t: UiState['theme']): void
  setSelectedModel(alias: string | null): void
  setTemporaryChat(v: boolean): void
  toggleTool(k: keyof ComposerTools): void
}

/** The subset of UI state that survives a reload. Collections are deliberately excluded so a stale id never lingers. */
export function persistedUi(s: UiState) {
  return { sidebarOpen: s.sidebarOpen, theme: s.theme, selectedModel: s.selectedModel }
}

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      sidebarOpen: true,
      theme: 'system',
      selectedModel: null,
      temporaryChat: false,
      composerTools: { webSearch: false, deepResearch: false, sandbox: false, mcpTools: true, canvas: true },
      selectedCollections: [],
      toggleCollection: (id) =>
        set((s) => ({
          selectedCollections: s.selectedCollections.includes(id)
            ? s.selectedCollections.filter((c) => c !== id)
            : [...s.selectedCollections, id],
        })),
      clearCollections: () => set({ selectedCollections: [] }),
      setSidebarOpen: (open) => set({ sidebarOpen: open }),
      setTheme: (theme) => set({ theme }),
      setSelectedModel: (selectedModel) => set({ selectedModel }),
      setTemporaryChat: (temporaryChat) => set({ temporaryChat }),
      toggleTool: (k) =>
        set((s) => {
          const tools = { ...s.composerTools, [k]: !s.composerTools[k] }
          // Deep Research drives its own search, so it excludes Web Search and Sandbox.
          if (k === 'deepResearch' && tools.deepResearch) {
            tools.webSearch = false
            tools.sandbox = false
          }
          if ((k === 'webSearch' || k === 'sandbox') && tools[k]) tools.deepResearch = false
          return { composerTools: tools }
        }),
    }),
    {
      name: 'ui-v1',
      version: 1,
      // temporaryChat is deliberately not persisted, so incognito never carries over silently.
      partialize: persistedUi,
    },
  ),
)

/** The tool names sent as `tools: [...]` on each request. The server intersects them with persona and model. */
export function activeToolNames(t: ComposerTools): string[] {
  const names: string[] = []
  if (t.webSearch) names.push('web_search')
  if (t.deepResearch) names.push('deep_research')
  if (t.sandbox) names.push('code_sandbox')
  if (t.mcpTools) names.push('mcp_tools')
  if (t.canvas) names.push('canvas')
  return names
}
