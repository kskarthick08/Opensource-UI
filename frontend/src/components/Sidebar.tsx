import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { queryClient } from '../lib/queryClient'
import { useAuthStore } from '../stores/authStore'
import { useUiStore } from '../stores/uiStore'
import type { ThreadSummary } from '../types/chat'
import nttLogo from '../assets/GlobalLogo_NTTDATA_FutureBlue_RGB.png'
import { EditIcon, MenuIcon, MoreIcon, RotateIcon, SearchIcon } from './ReferenceIcons'
import { LibraryNavIcon, PluginsNavIcon } from './SidebarIcons'
import { ShareButton } from './ShareButton'

const DAY = 86_400_000

/** Group threads for the sidebar. Pinned first, then recency buckets (computed client-side). */
export function groupThreads(items: ThreadSummary[], now = Date.now()): Array<{ label: string; items: ThreadSummary[] }> {
  const groups: Record<string, ThreadSummary[]> = {}
  const order = ['Pinned', 'Today', 'Yesterday', 'Previous 7 days', 'Older']
  for (const t of items) {
    const age = now - new Date(t.updated_at).getTime()
    const label = t.is_pinned ? 'Pinned' : age < DAY ? 'Today' : age < 2 * DAY ? 'Yesterday' : age < 7 * DAY ? 'Previous 7 days' : 'Older'
    ;(groups[label] ??= []).push(t)
  }
  return order.filter((l) => groups[l]).map((label) => ({ label, items: groups[label] }))
}

export function Sidebar({ activeId }: { activeId?: string }) {
  const [q, setQ] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [archived, setArchived] = useState(false)
  const [openMenu, setOpenMenu] = useState<string | null>(null)
  const sidebarRef = useRef<HTMLElement>(null)
  const navigate = useNavigate()
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)
  const sidebarOpen = useUiStore((s) => s.sidebarOpen)
  const setSidebarOpen = useUiStore((s) => s.setSidebarOpen)
  const deepResearch = useUiStore((s) => s.composerTools.deepResearch)
  const toggleTool = useUiStore((s) => s.toggleTool)
  const { data, isLoading, isError } = useQuery({
    queryKey: ['threads', q, archived],
    queryFn: () => api.listThreads(q.trim() || undefined, archived),
  })
  useEffect(() => {
    if (!openMenu) return
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Element | null
      if (!target?.closest('.thread-actions') || !sidebarRef.current?.contains(target)) setOpenMenu(null)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpenMenu(null)
        sidebarRef.current?.querySelector<HTMLElement>('.thread-actions[open] > summary')?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [openMenu])
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['threads'] })
  const fail = (error: unknown) => setNotice(error instanceof Error ? error.message : 'Unable to update conversation.')
  const update = useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: Record<string, unknown> }) => api.patchThread(id, changes),
    onSuccess: (_row, variables) => {
      setNotice(null)
      void refresh()
      if (variables.id === activeId && variables.changes.archived === true) navigate('/')
    },
    onError: fail,
  })
  const del = useMutation({
    mutationFn: (id: string) => api.deleteThread(id),
    onSuccess: (_data, id) => {
      setNotice(null)
      void refresh()
      if (id === activeId) navigate('/')
    },
    onError: fail,
  })

  const closeMobile = () => {
    setOpenMenu(null)
    if (window.matchMedia('(max-width: 760px)').matches) setSidebarOpen(false)
  }
  const startResearch = () => {
    if (!deepResearch) toggleTool('deepResearch')
    navigate('/')
    closeMobile()
    window.setTimeout(() => document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(), 0)
  }

  return (
    <aside className="sidebar" aria-label="Sidebar" ref={sidebarRef}>
      <div className="sidebar-brand-row">
        <button
          type="button"
          className="sidebar-brand-toggle"
          onClick={() => setSidebarOpen(!sidebarOpen)}
          aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
          aria-expanded={sidebarOpen}
          title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
        >
          <span className="sidebar-logo-window"><img src={nttLogo} className="ntt-logo" alt="NTT DATA" /></span>
          <span className="sidebar-brand-menu" aria-hidden="true"><MenuIcon size={16} /></span>
        </button>
      </div>
      <button className="new-chat" type="button" title="New chat" aria-label="New chat" onClick={() => { navigate('/'); closeMobile() }}>
        <span className="workspace-icon" aria-hidden="true"><EditIcon size={18} /></span><span className="sidebar-label">New chat</span>
      </button>
      <nav className="workspace-nav" aria-label="Workspace">
        <NavLink to="/knowledge" className="workspace-link" title="Library" aria-label="Library" onClick={closeMobile}>
          <span className="workspace-icon"><LibraryNavIcon size={20} /></span><span className="sidebar-label">Library</span>
        </NavLink>
        <NavLink to="/mcp" className="workspace-link" title="Plugins and MCP servers" aria-label="Plugins and MCP servers" onClick={closeMobile}>
          <span className="workspace-icon"><PluginsNavIcon size={20} /></span><span className="sidebar-label">Plugins</span>
        </NavLink>
        <button type="button" className="workspace-link" title="Deep research" aria-label="Deep research" onClick={startResearch}>
          <span className="workspace-icon" aria-hidden="true"><SearchIcon size={18} /></span><span className="sidebar-label">Deep Research</span>
        </button>
        <NavLink to="/settings" className="workspace-link" title="Settings" aria-label="Settings" onClick={closeMobile}>
          <span className="workspace-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-1.42 2.46-.09-.03a1.7 1.7 0 0 0-1.79.65l-.05.08h-2.84l-.04-.08a1.7 1.7 0 0 0-1.57-.99 1.7 1.7 0 0 0-1.57.99l-.04.08H7.55l-.05-.08a1.7 1.7 0 0 0-1.79-.65l-.09.03L4.2 16.94l.06-.06A1.7 1.7 0 0 0 4.6 15l-.04-.08L5.98 12.5l.1.01a1.7 1.7 0 0 0 1.53-1.08 1.7 1.7 0 0 0-.34-1.88l-.06-.06 1.42-2.46.09.03a1.7 1.7 0 0 0 1.79-.65l.05-.08h2.84l.04.08a1.7 1.7 0 0 0 3.14 0l.04-.08h2.84l.05.08a1.7 1.7 0 0 0 1.79.65l.09-.03 1.42 2.46-.06.06a1.7 1.7 0 0 0 .34 1.88l.04.08L21.7 14l-.1-.01A1.7 1.7 0 0 0 19.4 15Z" />
            </svg>
          </span><span className="sidebar-label">Settings</span>
        </NavLink>
      </nav>
      <div className="sidebar-history">
        <div className="sidebar-history-heading">
          <span className="sidebar-section-label">{archived ? 'Archived' : 'Recents'}</span>
          <button type="button" className="sidebar-refresh" title="Refresh conversations" aria-label="Refresh conversations" onClick={() => void refresh()}>
            <RotateIcon size={15} />
          </button>
        </div>
        <div className="history-filters" role="group" aria-label="Conversation filter">
          <button type="button" aria-pressed={!archived} onClick={() => { setArchived(false); setOpenMenu(null) }}>Chats</button>
          <button type="button" aria-pressed={archived} onClick={() => { setArchived(true); setOpenMenu(null) }}>Archived</button>
        </div>
        <input className="search" placeholder="Search chats" value={q} onChange={(e) => { setQ(e.target.value); setOpenMenu(null) }} aria-label="Search chats" />
        {notice && <p className="sidebar-notice" role="alert">{notice}</p>}
        <nav className="thread-list" aria-label="Chat history">
          {isLoading && <p className="history-empty">Loading conversations…</p>}
          {isError && <p className="history-empty" role="alert">Could not load conversations.</p>}
          {data && !data.items.length && <p className="history-empty">{q ? 'No matching conversations.' : archived ? 'No archived conversations.' : 'No conversations yet.'}</p>}
          {groupThreads(data?.items ?? []).map((g) => (
            <section key={g.label}>
              <h4>{g.label}</h4>
              {g.items.map((t) => (
                <div key={t.id} className="thread-row">
                  <NavLink to={`/c/${t.id}`} onClick={closeMobile} className={({ isActive }) => (isActive ? 'active' : '')}>
                    {t.title || 'Untitled'}
                  </NavLink>
                  <details className="thread-actions" open={openMenu === t.id} onToggle={(e) => {
                    if (e.currentTarget.open) setOpenMenu(t.id)
                    else setOpenMenu((current) => current === t.id ? null : current)
                  }}>
                    <summary title={`Actions for ${t.title || 'conversation'}`} aria-label={`Actions for ${t.title || 'conversation'}`}><MoreIcon size={16} /></summary>
                    <div className="thread-actions-menu">
                      {!archived && <button type="button" onClick={() => { setOpenMenu(null); update.mutate({ id: t.id, changes: { is_pinned: !t.is_pinned } }) }}>{t.is_pinned ? 'Unpin' : 'Pin'}</button>}
                      <button type="button" onClick={() => {
                        const title = window.prompt('Rename conversation', t.title || '')
                        setOpenMenu(null)
                        if (title?.trim() && title.trim() !== t.title) update.mutate({ id: t.id, changes: { title: title.trim().slice(0, 200) } })
                      }}>Rename</button>
                      <ShareButton threadId={t.id} />
                      <button type="button" onClick={() => {
                        if (archived || window.confirm(`Archive "${t.title || 'this conversation'}"?`)) {
                          setOpenMenu(null)
                          update.mutate({ id: t.id, changes: { archived: !archived } })
                        }
                      }}>{archived ? 'Unarchive' : 'Archive'}</button>
                      <button type="button" className="thread-delete" onClick={() => {
                        if (window.confirm(`Delete "${t.title || 'this conversation'}"?`)) {
                          setOpenMenu(null)
                          del.mutate(t.id)
                        }
                      }}>Delete</button>
                    </div>
                  </details>
                </div>
              ))}
            </section>
          ))}
          {data?.next_cursor && <p className="history-empty">Showing the first 50 conversations. Use search to find others.</p>}
        </nav>
      </div>
      <footer className="sidebar-footer">
        <span className="user-name">{user?.display_name}</span>
        {user?.role === 'admin' && <NavLink to="/admin" onClick={closeMobile}>Admin</NavLink>}
        <button type="button" onClick={() => void logout().then(() => navigate('/login'))}>Sign out</button>
      </footer>
    </aside>
  )
}
