import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Activity, ArrowUp, Check, ChevronDown, ChevronRight, CircleHelp, Clapperboard, Clock3, Cloud, Code2, FileText, Images, Keyboard, Lightbulb, LogOut, Mic, MoreVertical, PanelLeftClose, PanelLeftOpen, Paperclip, PenLine, Pin, Plus, Search, Settings, Sparkles, Square, SunMoon, Trash2, UserRound, X } from 'lucide-react'
import { ChatMessage } from './components/ChatMessage'
import { PreviewLogin } from './components/PreviewLogin'
import { useMockChats } from './hooks/useMockChats'
import { suggestions } from './mocks/mockChats'
import nttDataLogo from './assets/ntt-data-logo.png'
import compactLogo from './assets/Logo.png'
import './app.css'

const MODELS = ['Gemini 2.5 Flash', 'Gemini 2.5 Pro']
type Dialog = 'search' | 'settings' | 'help' | 'activity' | 'profile' | 'shortcuts' | 'scheduled' | 'videos' | 'images' | 'rename' | null
type Theme = 'system' | 'light' | 'dark'

function IconButton({ label, onClick, children, className = '' }: { label: string; onClick: () => void; children: ReactNode; className?: string }) {
  return <button type="button" className={`icon-button ${className}`} aria-label={label} title={label} onClick={onClick}>{children}</button>
}

function NewChatIcon() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M19.5 12.5a8 8 0 1 1-8-8" />
    <path d="m10 14 1.1-3.2 6.7-6.7a1.6 1.6 0 0 1 2.3 2.3l-6.7 6.7L10 14Z" />
  </svg>
}

export default function App() {
  const chat = useMockChats()
  const [signedIn, setSignedIn] = useState(false)
  const [welcomePhase, setWelcomePhase] = useState<'welcome' | 'leaving' | 'chat'>('welcome')
  const [drawerOpen, setDrawerOpen] = useState(() => window.innerWidth > 760)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [query, setQuery] = useState('')
  const [renameChat, setRenameChat] = useState<{ id: string; title: string } | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const renameInputRef = useRef<HTMLInputElement>(null)
  const renameReturnRef = useRef<HTMLElement | null>(null)
  const [menuId, setMenuId] = useState<string | null>(null)
  const [menuPosition, setMenuPosition] = useState({ top: 0, left: 0 })
  const chatMenuRef = useRef<HTMLDivElement>(null)
  const chatMenuTriggerRef = useRef<HTMLButtonElement | null>(null)
  const [model, setModel] = useState(MODELS[0])
  const [modelOpen, setModelOpen] = useState(false)
  const modelPickerRef = useRef<HTMLDivElement>(null)
  const modelTriggerRef = useRef<HTMLButtonElement>(null)
  const [defaultModel, setDefaultModel] = useState(MODELS[0])
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const saved = localStorage.getItem('ntt-preview-theme')
      return saved === 'light' || saved === 'dark' ? saved : 'system'
    } catch { return 'system' }
  })
  const [systemDark, setSystemDark] = useState(() => window.matchMedia('(prefers-color-scheme: dark)').matches)
  const [profileOpen, setProfileOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [themeOpen, setThemeOpen] = useState(false)
  const [uploadOpen, setUploadOpen] = useState(false)
  const profileRef = useRef<HTMLDivElement>(null)
  const uploadRef = useRef<HTMLDivElement>(null)
  const composerRef = useRef<HTMLDivElement>(null)
  const composerPreviousTop = useRef<number | null>(null)
  const [draft, setDraft] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [mic, setMic] = useState(false)
  const [notice, setNotice] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const update = () => setSystemDark(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    try { localStorage.setItem('ntt-preview-theme', theme) } catch { /* Use session preference. */ }
  }, [theme])

  useEffect(() => {
    if (!profileOpen && !settingsOpen) return
    const close = (event: PointerEvent) => {
      if (!(event.target instanceof Node)) return
      if (!profileRef.current?.contains(event.target)) {
        setProfileOpen(false)
        setSettingsOpen(false)
        setThemeOpen(false)
      }
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [profileOpen, settingsOpen])

  useEffect(() => {
    if (!menuId) return
    const closeOnOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !chatMenuRef.current?.contains(event.target) && !chatMenuTriggerRef.current?.contains(event.target)) setMenuId(null)
    }
    const close = () => setMenuId(null)
    document.addEventListener('pointerdown', closeOnOutside)
    document.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('pointerdown', closeOnOutside)
      document.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [menuId])

  useEffect(() => {
    if (!modelOpen) return
    const close = (event: PointerEvent) => {
      if (event.target instanceof Node && !modelPickerRef.current?.contains(event.target)) setModelOpen(false)
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [modelOpen])

  useEffect(() => {
    if (!uploadOpen) return
    const close = (event: PointerEvent) => {
      if (event.target instanceof Node && !uploadRef.current?.contains(event.target)) setUploadOpen(false)
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [uploadOpen])

  useEffect(() => {
    const handleKey = (event: globalThis.KeyboardEvent) => {
      if (!signedIn || event.isComposing || event.repeat) return
      const command = event.metaKey || event.ctrlKey
      if (dialog && event.key !== 'Escape') return
      if (command && event.shiftKey && event.code === 'KeyO') {
        event.preventDefault()
        selectChat(null)
        setModel(defaultModel)
      } else if (command && event.code === 'KeyK') {
        event.preventDefault()
        setQuery('')
        setDialog('search')
      } else if (command && !event.shiftKey && event.code === 'Backslash') {
        event.preventDefault()
        setDrawerOpen(open => !open)
        setProfileOpen(false)
        setSettingsOpen(false)
        setThemeOpen(false)
      } else if (command && !event.shiftKey && event.code === 'Slash') {
        event.preventDefault()
        setProfileOpen(false)
        setDialog('shortcuts')
      } else if (event.shiftKey && event.key === 'Escape') {
        event.preventDefault()
        setWelcomePhase('chat')
        window.setTimeout(() => inputRef.current?.focus(), 0)
      } else if (event.key === 'Escape') {
        if (dialog) setDialog(null)
        else if (modelOpen) { setModelOpen(false); modelTriggerRef.current?.focus() }
        else if (uploadOpen) setUploadOpen(false)
        else if (themeOpen) setThemeOpen(false)
        else if (settingsOpen) setSettingsOpen(false)
        else if (profileOpen) setProfileOpen(false)
        else if (menuId) setMenuId(null)
        else if (window.innerWidth <= 760) setDrawerOpen(false)
      }
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  })

  useEffect(() => {
    if (!dialog) return
    lastFocus.current = dialog === 'rename' ? renameReturnRef.current : document.activeElement instanceof HTMLElement ? document.activeElement : null
    const timer = window.setTimeout(() => {
      if (dialog === 'rename') {
        renameInputRef.current?.focus()
        renameInputRef.current?.select()
      } else {
        (dialog === 'search' ? searchRef.current : dialogRef.current)?.focus()
      }
    }, 0)
    return () => { window.clearTimeout(timer); if (lastFocus.current?.isConnected) lastFocus.current.focus() }
  }, [dialog])

  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [chat.activeId, chat.activeChat?.messages])

  useLayoutEffect(() => {
    const previousTop = composerPreviousTop.current
    composerPreviousTop.current = null
    const composer = composerRef.current
    if (previousTop === null || !composer || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const delta = previousTop - composer.getBoundingClientRect().top
    if (Math.abs(delta) > 1) composer.animate(
      [{ transform: `translateY(${delta}px)` }, { transform: 'translateY(0)' }],
      { duration: 380, easing: 'cubic-bezier(.2, 0, 0, 1)' },
    )
  }, [chat.activeId])

  useEffect(() => {
    if (!signedIn || welcomePhase === 'chat') return
    const delay = welcomePhase === 'welcome' ? 3000 : (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 300)
    const timer = window.setTimeout(() => setWelcomePhase(welcomePhase === 'welcome' ? 'leaving' : 'chat'), delay)
    return () => window.clearTimeout(timer)
  }, [signedIn, welcomePhase])

  function selectChat(id: string | null) {
    setWelcomePhase('chat')
    chat.selectChat(id)
    setDraft('')
    setFile(null)
    if (fileRef.current) fileRef.current.value = ''
    setMic(false)
    setUploadOpen(false)
    setModelOpen(false)
    setMenuId(null)
    setProfileOpen(false)
    setSettingsOpen(false)
    setThemeOpen(false)
    setDialog(null)
    if (window.innerWidth <= 760) setDrawerOpen(false)
  }

  function openRename(id: string, title: string, returnTo: HTMLElement | null) {
    renameReturnRef.current = returnTo
    setRenameChat({ id, title })
    setRenameValue(title)
    setMenuId(null)
    setDialog('rename')
  }

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (!draft.trim() || chat.streaming) return
    if (!chat.activeChat && composerRef.current) composerPreviousTop.current = composerRef.current.getBoundingClientRect().top
    chat.send(draft)
    setUploadOpen(false)
    setDraft('')
    setFile(null)
    setMic(false)
    if (fileRef.current) fileRef.current.value = ''
    if (inputRef.current) inputRef.current.style.height = 'auto'
  }

  const ordered = [...chat.chats].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.updatedAt - a.updatedAt)
  const results = ordered.filter(item => `${item.title} ${item.messages.map(message => message.content).join(' ')}`.toLowerCase().includes(query.trim().toLowerCase()))
  const menuChat = chat.chats.find(item => item.id === menuId)
  const assistants = chat.activeChat?.messages.filter(message => message.role === 'assistant') ?? []
  const lastAssistant = assistants[assistants.length - 1]?.id
  const icons = { plan: Lightbulb, learn: Sparkles, write: PenLine, code: Code2 }

  if (!signedIn) return <PreviewLogin onEnter={() => { setWelcomePhase('welcome'); setSignedIn(true) }} />

  return <div className={`app ${(theme === 'dark' || (theme === 'system' && systemDark)) ? 'theme-dark' : ''}`}>
    {drawerOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setDrawerOpen(false)} />}
    <aside className={`sidebar ${drawerOpen ? 'sidebar-open' : 'sidebar-closed'}`} aria-label="Main navigation">
      <div className="side-top">
        {drawerOpen ? <>
          <img className="sidebar-logo" src={nttDataLogo} alt="NTT DATA" />
          <IconButton label="Search chats" onClick={() => { setQuery(''); setDialog('search') }}><Search size={19} /></IconButton>
          <IconButton label="Collapse sidebar" onClick={() => { setDrawerOpen(false); setProfileOpen(false); setSettingsOpen(false); setThemeOpen(false) }}><PanelLeftClose size={21} /></IconButton>
        </> : <button type="button" className="compact-logo-button" aria-label="Expand sidebar" title="Expand sidebar" onClick={() => setDrawerOpen(true)}><img src={compactLogo} alt="" /><PanelLeftOpen className="compact-expand-icon" size={20} /></button>}
      </div>
      <button className="new-chat" aria-label="New chat" title="New chat" onClick={() => { selectChat(null); setModel(defaultModel); window.setTimeout(() => inputRef.current?.focus(), 0) }}><NewChatIcon /><span>New chat</span></button>
      {!drawerOpen && <button className="sidebar-search" aria-label="Search chats" title="Search chats" onClick={() => { setQuery(''); setDialog('search') }}><Search size={18} /></button>}
      <nav className="sidebar-discover" aria-label="Explore">
        <button aria-label="Scheduled" title="Scheduled" onClick={() => setDialog('scheduled')}><Clock3 size={18} /><span>Scheduled</span></button>
        <button aria-label="Videos" title="Videos" onClick={() => setDialog('videos')}><Clapperboard size={18} /><span>Videos</span></button>
        <button aria-label="Images" title="Images" onClick={() => setDialog('images')}><Images size={18} /><span>Images</span></button>
      </nav>
      <div className="history-heading"><span>Chat history</span><span>{chat.chats.length}</span></div>
      <div className="history-list">
        {chat.activeChat && <button className="rename-current" onClick={event => openRename(chat.activeChat!.id, chat.activeChat!.title, event.currentTarget)}>Rename current chat</button>}
        {!ordered.length && <p className="history-empty">Your conversations will appear here.</p>}
        {ordered.map(item => <div className={`history-item ${chat.activeId === item.id ? 'active' : ''}`} key={item.id}>
          <button className="history-select" onClick={() => selectChat(item.id)} title={item.title}>{item.pinned && <Pin size={13} />}<span>{item.title}</span></button>
          <button type="button" className="icon-button history-more" aria-label={`More options for ${item.title}`} aria-expanded={menuId === item.id} aria-haspopup="true" onClick={event => {
            const trigger = event.currentTarget
            const rect = trigger.getBoundingClientRect()
            const sidebarRight = trigger.closest('aside')?.getBoundingClientRect().right ?? rect.right
            chatMenuTriggerRef.current = trigger
            setMenuPosition({ top: Math.max(8, Math.min(rect.top, window.innerHeight - 150)), left: Math.max(8, Math.min(sidebarRight + 8, window.innerWidth - 153)) })
            setMenuId(menuId === item.id ? null : item.id)
          }}><MoreVertical size={18} /></button>
        </div>)}
      </div>
      <div className="sidebar-bottom">
        <div className="profile-area" ref={profileRef}>
          {profileOpen && <div className="profile-popover">
            <div className="profile-settings">
              <button type="button" aria-expanded={settingsOpen} aria-controls="sidebar-settings" onClick={() => { setSettingsOpen(open => !open); setThemeOpen(false) }}><Settings size={18} /><span>Settings</span><ChevronRight size={16} /></button>
              {settingsOpen && <div className="settings-popover" id="sidebar-settings">
                <p>Preferences</p>
                <button type="button" aria-expanded={themeOpen} onClick={() => setThemeOpen(open => !open)}><SunMoon size={18} /><span>Theme</span><ChevronRight className={themeOpen ? 'chevron-open' : ''} size={16} /></button>
                {themeOpen && <div className="theme-submenu" role="group" aria-label="Theme">
                  {(['system', 'light', 'dark'] as const).map(choice => <button key={choice} type="button" onClick={() => { setTheme(choice); setThemeOpen(false); setSettingsOpen(false); setProfileOpen(false) }}><span className="theme-check">{theme === choice && <Check size={15} />}</span>{choice[0].toUpperCase() + choice.slice(1)}</button>)}
                </div>}
                <button type="button" onClick={() => { setProfileOpen(false); setSettingsOpen(false); setDialog('shortcuts') }}><Keyboard size={18} /><span>Keyboard shortcuts</span></button>
                <button type="button" onClick={() => { setProfileOpen(false); setSettingsOpen(false); setDialog('settings') }}><Settings size={18} /><span>Workspace settings</span></button>
                <p>Account</p>
                <button type="button" onClick={() => { setProfileOpen(false); setSettingsOpen(false); setDialog('profile') }}><UserRound size={18} /><span>Profile</span></button>
                <button type="button" onClick={() => { setProfileOpen(false); setSettingsOpen(false); setDialog('activity') }}><Activity size={18} /><span>Activity</span></button>
                <p>Support</p>
                <button type="button" onClick={() => { setProfileOpen(false); setSettingsOpen(false); setDialog('help') }}><CircleHelp size={18} /><span>Help</span></button>
              </div>}
            </div>
            <button onClick={() => { chat.reset(); setSignedIn(false); setDraft(''); setFile(null); setDialog(null); setProfileOpen(false); setSettingsOpen(false); setThemeOpen(false) }}><LogOut size={18} />Log out</button>
          </div>}
          <button className="profile-button" aria-expanded={profileOpen} aria-label="Alex Morgan profile menu" onClick={() => { setProfileOpen(open => !open); setSettingsOpen(false); setThemeOpen(false) }}><span className="avatar"><UserRound size={18} /></span><span className="profile-name">Alex Morgan</span></button>
        </div>
        <div className="sidebar-foot"><span className="status-dot" /><span>Local preview · Mock data</span></div>
      </div>
    </aside>
    {menuChat && <div className="chat-menu" ref={chatMenuRef} style={{ top: menuPosition.top, left: menuPosition.left }}>
      <button onClick={() => { chat.togglePin(menuChat.id); setMenuId(null) }}><Pin size={15} />{menuChat.pinned ? 'Unpin' : 'Pin'}</button>
      <button onClick={() => openRename(menuChat.id, menuChat.title, chatMenuTriggerRef.current)}><PenLine size={15} />Rename</button>
      <button className="danger" onClick={() => { setMenuId(null); if (window.confirm(`Delete “${menuChat.title}”?`)) chat.remove(menuChat.id) }}><Trash2 size={15} />Delete</button>
    </div>}
    <main className={`main ${welcomePhase === 'chat' && !chat.activeChat ? 'chat-empty' : ''} ${draft.trim() ? 'has-draft' : ''}`}>
      <header className="header">
        <div className="header-left">
          <div className="model-picker" ref={modelPickerRef}>
            <button ref={modelTriggerRef} type="button" className="model-trigger" aria-label={`Select model, current: ${model}`} aria-expanded={modelOpen} aria-controls="model-options" onClick={() => setModelOpen(open => !open)}>
              <span>{model}</span><ChevronDown size={15} aria-hidden="true" />
            </button>
            {modelOpen && <div className="model-options" id="model-options" role="group" aria-label="Select model">
              {MODELS.map(name => <button key={name} type="button" aria-pressed={model === name} onClick={() => { setModel(name); setModelOpen(false); modelTriggerRef.current?.focus() }}>
                <span>{name}</span>{model === name && <Check size={16} aria-hidden="true" />}
              </button>)}
            </div>}
          </div>
        </div>
        <div className="header-right"><span className="preview-label"><span className="status-dot" />Preview mode</span><span className="avatar" aria-label="Profile: Alex Morgan" title="Alex Morgan">AM</span></div>
      </header>
      {welcomePhase !== 'chat' ? <section className={`welcome-banner ${welcomePhase === 'leaving' ? 'welcome-banner-leaving' : ''}`} onClick={() => setWelcomePhase('leaving')} aria-labelledby="welcome-heading">
        <div className="welcome-banner-card">
          <div className="eyebrow"><span className="welcome-dot" /> YOUR WORKSPACE</div>
          <h1 id="welcome-heading">Welcome, Alex Morgan<span className="heading-dot">.</span></h1>
          <p>Your ideas start here. Let’s explore what’s possible together.</p>
          <button type="button" onClick={() => setWelcomePhase('leaving')}>Click anywhere here to continue, or wait a moment.</button>
        </div>
      </section> : <div className="main-scroll" key={chat.activeId ?? 'welcome'}>
        {!chat.activeChat ? <section className="welcome content-width" aria-hidden={Boolean(draft.trim())} inert={Boolean(draft.trim())}>
          <div className="welcome-inner">
            <h1 className="chat-heading">How can I help you today<span className="heading-dot">?</span></h1>
            <p className="welcome-copy">Ask anything or choose a starting point below.</p>
          </div>
        </section> : <section className="conversation content-width" aria-label="Conversation">
          {chat.activeChat.messages.map(message => <ChatMessage key={message.id} message={message} lastAssistant={message.id === lastAssistant} streaming={chat.streaming}
            onEdit={() => { const value = window.prompt('Edit prompt. Later messages will be replaced.', message.content); if (value?.trim()) chat.send(value, message.id) }}
            onRegenerate={chat.regenerate} />)}
          <div ref={endRef} />
        </section>}
      </div>}
      {welcomePhase === 'chat' && <div className="composer-outer" ref={composerRef}><div className="composer-width">
        {notice && <div className="notice" role="status">{notice}<button type="button" onClick={() => setNotice('')} aria-label="Dismiss"><X size={14} /></button></div>}
        <form className="composer" onSubmit={submit}>
          {file && <div className="attachment-chip"><FileText size={15} /><span>{file.name}</span><button type="button" aria-label="Remove attachment" onClick={() => { setFile(null); if (fileRef.current) fileRef.current.value = '' }}><X size={14} /></button></div>}
          <div className="composer-actions"><div className="composer-tools">
            <input ref={fileRef} type="file" hidden onChange={event => { setFile(event.target.files?.[0] ?? null); if (event.target.files?.[0]) setNotice('Attachment preview only. The file is not read, uploaded, or used by the simulated response.') }} />
            <div className="upload-area" ref={uploadRef}>
              <button type="button" className="icon-button" aria-label={uploadOpen ? 'Close upload menu' : 'Open upload menu'} aria-expanded={uploadOpen} aria-controls="upload-menu" onClick={() => setUploadOpen(open => !open)}>{uploadOpen ? <X size={19} /> : <Plus size={21} />}</button>
              {uploadOpen && <div className="upload-menu" id="upload-menu" aria-label="Upload options">
                <div className="upload-sources">
                  <button type="button" onClick={() => { setUploadOpen(false); fileRef.current?.click() }}><Paperclip size={19} /><span>Files</span></button>
                  <button type="button" disabled title="Not available in this preview"><Cloud size={19} /><span>Drive</span></button>
                  <button type="button" disabled title="Not available in this preview"><Images size={19} /><span>Photos</span></button>
                </div>
                <div className="upload-tools">
                  <button type="button" disabled title="Not available in this preview"><Images size={18} />Create image</button>
                  <button type="button" disabled title="Not available in this preview"><Clapperboard size={18} />Create video</button>
                  <button type="button" disabled title="Not available in this preview"><FileText size={18} />Canvas</button>
                  <button type="button" disabled title="Not available in this preview"><Search size={18} />Deep research</button>
                </div>
                <p>File selection is a preview only. Cloud sources and tools are unavailable.</p>
              </div>}
            </div>
          </div>
          <textarea ref={inputRef} value={draft} onChange={event => { setDraft(event.target.value); event.target.style.height = 'auto'; event.target.style.height = `${Math.min(event.target.scrollHeight, 160)}px` }} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit() } }} rows={1} placeholder="Ask NTT DATA AI..." aria-label="Message" />
          <div className="composer-end">
            <IconButton label={mic ? 'Turn off microphone preview' : 'Microphone preview'} className={mic ? 'mic-active' : ''} onClick={() => { setMic(!mic); setNotice(mic ? 'Microphone preview turned off.' : 'Microphone is a visual preview only. No audio is recorded.') }}><Mic size={19} /></IconButton>
            {chat.streaming ? <IconButton className="send-button" label="Stop response" onClick={chat.stop}><Square size={16} fill="currentColor" /></IconButton> : draft.trim() && <button className="send-button send-appear" aria-label="Send message" type="submit"><ArrowUp size={20} /></button>}
          </div></div>
        </form>
        <p className="disclaimer">Simulated responses can be inaccurate. Nothing is sent to an AI provider.</p>
      </div></div>}
      {welcomePhase === 'chat' && !chat.activeChat && <div className="empty-suggestions" aria-hidden={Boolean(draft.trim())} inert={Boolean(draft.trim())}>
        <div className="suggestion-grid content-width">{suggestions.map(item => {
          const SuggestionIcon = icons[item.icon]
          return <button key={item.label} className="suggestion" onClick={() => { setDraft(item.prompt); inputRef.current?.focus() }}>
            <span className="suggestion-icon"><SuggestionIcon size={19} /></span><span className="suggestion-label">{item.label}</span><span className="suggestion-title">{item.title}</span>
          </button>
        })}</div>
      </div>}
    </main>
    {dialog && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setDialog(null) }}>
      <div className={`modal ${dialog === 'search' ? 'search-modal' : ''} ${dialog === 'rename' ? 'rename-modal' : ''}`} role="dialog" aria-modal="true" aria-labelledby="dialog-title" ref={dialogRef} tabIndex={-1} onKeyDown={event => {
        if (dialog !== 'rename' || event.key !== 'Tab') return
        const controls = event.currentTarget.querySelectorAll<HTMLElement>('input:not([disabled]), button:not([disabled])')
        const first = controls[0]
        const last = controls[controls.length - 1]
        if (!first || !last) return
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }}>
        <div className="modal-heading"><h2 id="dialog-title">{dialog === 'rename' ? 'Rename this chat' : dialog === 'search' ? 'Search chats' : dialog === 'settings' ? 'Settings' : dialog === 'activity' ? 'Activity' : dialog === 'profile' ? 'Profile' : dialog === 'shortcuts' ? 'Keyboard shortcuts' : dialog === 'scheduled' ? 'Scheduled' : dialog === 'videos' ? 'Videos' : dialog === 'images' ? 'Images' : 'Help'}</h2>{dialog !== 'rename' && <IconButton label="Close dialog" onClick={() => setDialog(null)}><X size={19} /></IconButton>}</div>
        {dialog === 'rename' && renameChat && <form className="rename-form" onSubmit={event => {
          event.preventDefault()
          const title = renameValue.trim()
          if (!title || title === renameChat.title) return
          chat.rename(renameChat.id, title)
          setDialog(null)
        }}>
          <input ref={renameInputRef} aria-label="Chat name" aria-describedby="rename-count" value={renameValue} maxLength={128} onChange={event => setRenameValue(event.target.value)} />
          <div className="rename-count" id="rename-count">{renameValue.length}/128</div>
          <div className="rename-actions">
            <button type="button" className="rename-cancel" onClick={() => setDialog(null)}>Cancel</button>
            <button type="submit" className="rename-submit" disabled={!renameValue.trim() || renameValue.trim() === renameChat.title}>Rename</button>
          </div>
        </form>}
        {dialog === 'search' && <>
          <div className="search-field"><Search size={19} /><input ref={searchRef} value={query} onChange={event => setQuery(event.target.value)} placeholder="Search titles and messages" aria-label="Search chats" /></div>
          <div className="search-results"><p>{query ? `${results.length} results` : 'Recent conversations'}</p>{results.map(item => <button key={item.id} onClick={() => selectChat(item.id)}><span className="result-icon"><Search size={16} /></span><span>{item.title}</span>{item.pinned && <Pin size={14} />}</button>)}{!results.length && <div className="empty-result">No conversations found. Try another search.</div>}</div>
        </>}
        {dialog === 'settings' && <div className="settings-content">
          <p className="dialog-intro">Choose how your workspace looks and behaves.</p>
          <label className="setting-row"><span><strong>Theme</strong><small>Follow your system or choose an appearance.</small></span><select value={theme} onChange={event => setTheme(event.target.value as Theme)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
          <label className="setting-row"><span><strong>Default model</strong><small>Used for new conversations. Selection is simulated.</small></span><select value={defaultModel} onChange={event => setDefaultModel(event.target.value)}>{MODELS.map(name => <option key={name}>{name}</option>)}</select></label>
          <div className="setting-row"><span><strong>Reset mock data</strong><small>Restore sample conversations and discard this session’s changes.</small></span><button className="secondary-button" onClick={() => { if (window.confirm('Reset all preview conversations?')) { chat.reset(); setDraft(''); setFile(null); setDialog(null) } }}>Reset data</button></div>
        </div>}
        {dialog === 'profile' && <div className="dialog-copy"><p><strong>Name:</strong> Alex Morgan<br /><strong>Email:</strong> preview@example.com</p><p>This is a fictional profile. Changing passwords or account details is unavailable in the local preview.</p></div>}
        {dialog === 'shortcuts' && <div className="dialog-copy"><p>New chat: <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>O</kbd></p><p>Search chats: <kbd>Ctrl</kbd> + <kbd>K</kbd> or <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>K</kbd></p><p>Toggle sidebar: <kbd>Ctrl</kbd> + <kbd>\</kbd></p><p>Focus prompt: <kbd>Shift</kbd> + <kbd>Esc</kbd></p><p>Keyboard shortcuts: <kbd>Ctrl</kbd> + <kbd>/</kbd></p><p>Send: <kbd>Enter</kbd> · New line: <kbd>Shift</kbd> + <kbd>Enter</kbd></p><p>Use ⌘ instead of Ctrl on macOS.</p></div>}
        {dialog === 'help' && <div className="dialog-copy"><p>This is a local UI preview with simulated responses. Choose a suggestion or type a message to explore the interface.</p><p>Press <kbd>Ctrl</kbd> + <kbd>K</kbd> (or <kbd>⌘</kbd> + <kbd>K</kbd>) to search conversations. Press Enter to send and Shift + Enter for a new line.</p><p>Attachments and microphone controls are visual previews only.</p></div>}
        {dialog === 'activity' && <div className="dialog-copy"><p>Activity is kept in memory for this preview and is not sent to a server.</p><p>{chat.chats.length} conversations in this session.</p></div>}
        {(dialog === 'scheduled' || dialog === 'videos' || dialog === 'images') && <div className="dialog-copy"><p>This is a navigation preview only. {dialog === 'scheduled' ? 'Scheduling' : dialog === 'videos' ? 'Video generation' : 'Image generation'} is not available or connected to a service.</p></div>}
      </div>
    </div>}
  </div>
}
