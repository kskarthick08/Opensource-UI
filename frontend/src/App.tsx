import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { PenLine, Pin, Trash2 } from 'lucide-react'
import { PreviewLogin } from './components/PreviewLogin'
import { WorkspaceSidebar } from './components/WorkspaceSidebar'
import { WorkspaceHeader } from './components/WorkspaceHeader'
import { WelcomeBanner, EmptyWelcome, SuggestionTiles } from './components/WelcomeContent'
import { Conversation } from './components/Conversation'
import { ChatComposer } from './components/ChatComposer'
import { ChatHistory } from './components/ChatHistory'
import { ProfileMenu, type Theme } from './components/ProfileMenu'
import { WorkspaceDialogs, type Dialog } from './components/WorkspaceDialogs'
import { useMockChats } from './hooks/useMockChats'
import './app.css'

const MODELS = ['Gemini 2.5 Flash', 'Gemini 2.5 Pro']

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

  if (!signedIn) return <PreviewLogin onEnter={() => { setWelcomePhase('welcome'); setSignedIn(true) }} />

  return <div className={`app ${(theme === 'dark' || (theme === 'system' && systemDark)) ? 'theme-dark' : ''}`}>
    {drawerOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setDrawerOpen(false)} />}
    <WorkspaceSidebar open={drawerOpen} onExpand={() => setDrawerOpen(true)}
      onCollapse={() => { setDrawerOpen(false); setProfileOpen(false); setSettingsOpen(false); setThemeOpen(false) }}
      onNewChat={() => { selectChat(null); setModel(defaultModel); window.setTimeout(() => inputRef.current?.focus(), 0) }}
      onSearch={() => { setQuery(''); setDialog('search') }} onExplore={setDialog}>
      <ChatHistory chats={ordered} activeChat={chat.activeChat} activeId={chat.activeId} menuId={menuId} onSelect={selectChat}
        onRename={(item, trigger) => openRename(item.id, item.title, trigger)}
        onMenu={(id, trigger) => {
          const rect = trigger.getBoundingClientRect()
          const sidebarRight = trigger.closest('aside')?.getBoundingClientRect().right ?? rect.right
          chatMenuTriggerRef.current = trigger
          setMenuPosition({ top: Math.max(8, Math.min(rect.top, window.innerHeight - 150)), left: Math.max(8, Math.min(sidebarRight + 8, window.innerWidth - 153)) })
          setMenuId(menuId === id ? null : id)
        }} />
      <div className="sidebar-bottom">
        <ProfileMenu profileRef={profileRef} profileOpen={profileOpen} settingsOpen={settingsOpen} themeOpen={themeOpen} theme={theme}
          onToggleProfile={() => { setProfileOpen(open => !open); setSettingsOpen(false); setThemeOpen(false) }}
          onToggleSettings={() => { setSettingsOpen(open => !open); setThemeOpen(false) }}
          onToggleTheme={() => setThemeOpen(open => !open)}
          onChooseTheme={choice => { setTheme(choice); setThemeOpen(false); setSettingsOpen(false); setProfileOpen(false) }}
          onOpenDialog={name => { setProfileOpen(false); setSettingsOpen(false); setDialog(name) }}
          onLogout={() => { chat.reset(); setSignedIn(false); setDraft(''); setFile(null); setDialog(null); setProfileOpen(false); setSettingsOpen(false); setThemeOpen(false) }} />
        <div className="sidebar-foot"><span className="status-dot" /><span>Local preview · Mock data</span></div>
      </div>
    </WorkspaceSidebar>
    {menuChat && <div className="chat-menu" ref={chatMenuRef} style={{ top: menuPosition.top, left: menuPosition.left }}>
      <button onClick={() => { chat.togglePin(menuChat.id); setMenuId(null) }}><Pin size={15} />{menuChat.pinned ? 'Unpin' : 'Pin'}</button>
      <button onClick={() => openRename(menuChat.id, menuChat.title, chatMenuTriggerRef.current)}><PenLine size={15} />Rename</button>
      <button className="danger" onClick={() => { setMenuId(null); if (window.confirm(`Delete “${menuChat.title}”?`)) chat.remove(menuChat.id) }}><Trash2 size={15} />Delete</button>
    </div>}
    <main className={`main ${welcomePhase === 'chat' && !chat.activeChat ? 'chat-empty' : ''} ${draft.trim() ? 'has-draft' : ''}`}>
      <WorkspaceHeader models={MODELS} model={model} modelOpen={modelOpen} pickerRef={modelPickerRef} triggerRef={modelTriggerRef}
        onToggle={() => setModelOpen(open => !open)} onSelect={name => { setModel(name); setModelOpen(false); modelTriggerRef.current?.focus() }} />
      {welcomePhase !== 'chat' ? <WelcomeBanner leaving={welcomePhase === 'leaving'} onContinue={() => setWelcomePhase('leaving')} /> :
        <div className="main-scroll" key={chat.activeId ?? 'welcome'}>
          {!chat.activeChat ? <EmptyWelcome hasDraft={Boolean(draft.trim())} /> :
            <Conversation chat={chat.activeChat} streaming={chat.streaming} endRef={endRef}
              onEdit={(id, content) => { const value = window.prompt('Edit prompt. Later messages will be replaced.', content); if (value?.trim()) chat.send(value, id) }}
              onRegenerate={chat.regenerate} />}
        </div>}
      {welcomePhase === 'chat' && <ChatComposer composerRef={composerRef} inputRef={inputRef} fileRef={fileRef} uploadRef={uploadRef}
        draft={draft} file={file} mic={mic} notice={notice} streaming={chat.streaming} uploadOpen={uploadOpen}
        onSubmit={submit} onDraft={setDraft} onFile={selected => { setFile(selected); if (selected) setNotice('Attachment preview only. The file is not read, uploaded, or used by the simulated response.') }}
        onToggleUpload={() => setUploadOpen(open => !open)} onCloseUpload={() => setUploadOpen(false)}
        onToggleMic={() => { setMic(!mic); setNotice(mic ? 'Microphone preview turned off.' : 'Microphone is a visual preview only. No audio is recorded.') }}
        onDismissNotice={() => setNotice('')} onStop={chat.stop} />}
      {welcomePhase === 'chat' && !chat.activeChat && <SuggestionTiles hasDraft={Boolean(draft.trim())} onChoose={prompt => { setDraft(prompt); inputRef.current?.focus() }} />}
    </main>
    {dialog && <WorkspaceDialogs dialog={dialog} dialogRef={dialogRef} searchRef={searchRef} renameInputRef={renameInputRef}
      renameChat={renameChat} renameValue={renameValue} query={query} results={results} chatCount={chat.chats.length}
      theme={theme} models={MODELS} defaultModel={defaultModel} onClose={() => setDialog(null)}
      onRenameValue={setRenameValue} onRename={chat.rename} onQuery={setQuery} onSelectChat={selectChat}
      onTheme={setTheme} onDefaultModel={setDefaultModel}
      onReset={() => { if (window.confirm('Reset all preview conversations?')) { chat.reset(); setDraft(''); setFile(null); setDialog(null) } }} />}
  </div>
}
