import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import { abortAll, sendMessage, stopStream } from '../lib/chatStream'
import { isEditable, matchShortcut } from '../lib/shortcuts'
import { useChatStore } from '../stores/chatStore'
import { resolveActivePath } from '../stores/treeSelectors'
import { useStreamStore } from '../stores/streamStore'
import { useArtifactStore } from '../stores/artifactStore'
import { useMcpStore } from '../stores/mcpStore'
import { useUiStore } from '../stores/uiStore'
import { ArtifactDrawer } from './ArtifactDrawer'
import { Composer } from './Composer'
import { ExportButton } from './ExportButton'
import { ShareButton } from './ShareButton'
import { MessageList } from './MessageList'
import type { MessageActions } from './MessageView'
import { Sidebar } from './Sidebar'
import { MenuIcon } from './ReferenceIcons'

export function ChatPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const skipLoad = useRef<string | null>(null) // thread we just created: its tree is already live
  const [starterPrompt, setStarterPrompt] = useState<string | null>(null)
  const model = useUiStore((s) => s.selectedModel)
  const setModel = useUiStore((s) => s.setSelectedModel)
  const theme = useUiStore((s) => s.theme)
  const setTheme = useUiStore((s) => s.setTheme)
  const temporary = useUiStore((s) => s.temporaryChat)
  const sidebarOpen = useUiStore((s) => s.sidebarOpen)
  const setSidebarOpen = useUiStore((s) => s.setSidebarOpen)
  const hasMessages = useChatStore((s) => resolveActivePath(s.tree).length > 0)
  const busy = useStreamStore((s) =>
    Object.values(s.streams).some((x) => x.phase === 'connecting' || x.phase === 'streaming'),
  )
  const { data: models } = useQuery({ queryKey: ['models'], queryFn: api.models })

  useEffect(() => {
    if (!id) {
      useChatStore.getState().reset()
      return
    }
    if (skipLoad.current === id) {
      skipLoad.current = null
      return
    }
    let cancelled = false
    void api.getThread(id).then((d) => {
      if (!cancelled) useChatStore.getState().loadTree(id, d.messages, d.thread.active_leaf_id)
    })
    return () => {
      cancelled = true
    }
  }, [id])

  useEffect(() => () => abortAll(), [])

  // an artifact belongs to one thread: never leave a stale drawer open after navigating
  useEffect(() => {
    useArtifactStore.getState().close()
    useMcpStore.getState().reset() // server choices are per chat
  }, [id])

  // global keyboard shortcuts; modifier combos work while typing, Escape only when not in a field
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const action = matchShortcut(e, isEditable(e.target as HTMLElement | null), !!useArtifactStore.getState().open)
      if (!action) return
      e.preventDefault()
      if (action === 'newChat') navigate('/')
      else if (action === 'toggleSidebar') {
        const ui = useUiStore.getState()
        ui.setSidebarOpen(!ui.sidebarOpen)
      } else if (action === 'focusComposer') document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
      else if (action === 'closeDrawer') useArtifactStore.getState().close()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [navigate])

  const send = (req: { mode: 'send' | 'edit' | 'regenerate'; parentId: string | null; content: string; extra?: Record<string, unknown>; tools?: string[] }) =>
    sendMessage({
      threadId: id ?? 'new',
      mode: req.mode,
      parentId: req.parentId,
      content: req.content,
      body: {
        model: model ?? undefined,
        tools: req.tools ?? [],
        is_temporary: temporary,
        // read at send time: regenerate/edit actions are memoized and must not capture a stale selection
        collection_ids: useUiStore.getState().selectedCollections,
        mcp_exclude: useMcpStore.getState().excluded,
        ...req.extra,
      },
      onThreadCreated: (tid) => {
        skipLoad.current = tid
        navigate(`/c/${tid}`, { replace: true })
      },
    })

  const actions: MessageActions = useMemo(
    () => ({
      onRegenerate: (userMessageId) => void send({ mode: 'regenerate', parentId: userMessageId, content: '' }),
      onEdit: (messageId, content) => {
        const node = useChatStore.getState().tree?.nodes[messageId]
        void send({ mode: 'edit', parentId: node?.parentId ?? null, content, extra: { edit_of: messageId } })
      },
      onStop: (messageId) => stopStream(messageId),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [id, model, temporary],
  )

  const stopCurrent = () => {
    for (const s of Object.values(useStreamStore.getState().streams)) stopStream(s.messageId)
  }

  return (
    <div className={`layout with-drawer${sidebarOpen ? '' : ' sidebar-collapsed'}`}>
      <Sidebar activeId={id} />
      {sidebarOpen ? (
        <button
          type="button"
          className="sidebar-backdrop"
          aria-label="Close sidebar"
          onClick={() => setSidebarOpen(false)}
        />
      ) : null}
      <main className={`chat${hasMessages ? '' : ' chat-empty'}`}>
        <header className="topbar">
          <button
            type="button"
            className="sidebar-toggle"
            aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
            title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
            onClick={() => setSidebarOpen(!sidebarOpen)}
          >
            <MenuIcon size={18} />
          </button>
          <span className="topbar-brand">NTT DATA AI</span>
          <select value={model ?? ''} onChange={(e) => setModel(e.target.value || null)} aria-label="Model">
            <option value="">Default model</option>
            {models?.items.map((m) => (
              <option key={m.alias} value={m.alias}>
                {m.display_name}
              </option>
            ))}
          </select>
          <select
            className="theme-select"
            aria-label="Appearance"
            title="Appearance"
            value={theme}
            onChange={(e) => setTheme(e.target.value as typeof theme)}
          >
            <option value="system">System</option>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
          {temporary ? <span className="badge">Temporary chat</span> : null}
          {id && !temporary ? <ShareButton key={id} threadId={id} /> : null}
          {id ? <ExportButton key={`x-${id}`} threadId={id} /> : null}
        </header>
        <MessageList actions={actions} onPrompt={setStarterPrompt} />
        <Composer
          busy={busy}
          prompt={starterPrompt}
          onPromptConsumed={() => setStarterPrompt(null)}
          onStop={stopCurrent}
          onSend={(content, tools, attachments) =>
            void send({
              mode: 'send',
              parentId: null,
              content,
              tools,
              extra: attachments.length ? { attachments } : undefined,
            })
          }
        />
      </main>
      <ArtifactDrawer />
    </div>
  )
}
