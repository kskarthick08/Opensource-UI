import type { FormEvent, RefObject } from 'react'
import { Pin, Search, X } from 'lucide-react'
import type { Chat } from '../mocks/mockChats'
import type { Theme } from './ProfileMenu'
import { IconButton } from './IconButton'

export type Dialog = 'search' | 'settings' | 'help' | 'activity' | 'profile' | 'shortcuts' | 'scheduled' | 'videos' | 'images' | 'rename' | null

type Props = {
  dialog: Exclude<Dialog, null>
  dialogRef: RefObject<HTMLDivElement | null>
  searchRef: RefObject<HTMLInputElement | null>
  renameInputRef: RefObject<HTMLInputElement | null>
  renameChat: { id: string; title: string } | null
  renameValue: string
  query: string
  results: Chat[]
  chatCount: number
  theme: Theme
  models: readonly string[]
  defaultModel: string
  onClose: () => void
  onRenameValue: (value: string) => void
  onRename: (id: string, title: string) => void
  onQuery: (value: string) => void
  onSelectChat: (id: string) => void
  onTheme: (theme: Theme) => void
  onDefaultModel: (model: string) => void
  onReset: () => void
}

export function WorkspaceDialogs(p: Props) {
  const titles: Record<Exclude<Dialog, null>, string> = {
    rename: 'Rename this chat', search: 'Search chats', settings: 'Settings', activity: 'Activity',
    profile: 'Profile', shortcuts: 'Keyboard shortcuts', scheduled: 'Scheduled',
    videos: 'Videos', images: 'Images', help: 'Help',
  }
  function submitRename(event: FormEvent) {
    event.preventDefault()
    const title = p.renameValue.trim()
    if (!p.renameChat || !title || title === p.renameChat.title) return
    p.onRename(p.renameChat.id, title)
    p.onClose()
  }

  return <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) p.onClose() }}>
    <div className={`modal ${p.dialog === 'search' ? 'search-modal' : ''} ${p.dialog === 'rename' ? 'rename-modal' : ''}`}
      role="dialog" aria-modal="true" aria-labelledby="dialog-title" ref={p.dialogRef} tabIndex={-1}
      onKeyDown={event => {
        if (p.dialog !== 'rename' || event.key !== 'Tab') return
        const controls = event.currentTarget.querySelectorAll<HTMLElement>('input:not([disabled]), button:not([disabled])')
        const first = controls[0]
        const last = controls[controls.length - 1]
        if (!first || !last) return
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }}>
      <div className="modal-heading"><h2 id="dialog-title">{titles[p.dialog]}</h2>{p.dialog !== 'rename' && <IconButton label="Close dialog" onClick={p.onClose}><X size={19} /></IconButton>}</div>
      {p.dialog === 'rename' && p.renameChat && <form className="rename-form" onSubmit={submitRename}>
        <input ref={p.renameInputRef} aria-label="Chat name" aria-describedby="rename-count" value={p.renameValue} maxLength={128} onChange={event => p.onRenameValue(event.target.value)} />
        <div className="rename-count" id="rename-count">{p.renameValue.length}/128</div>
        <div className="rename-actions">
          <button type="button" className="rename-cancel" onClick={p.onClose}>Cancel</button>
          <button type="submit" className="rename-submit" disabled={!p.renameValue.trim() || p.renameValue.trim() === p.renameChat.title}>Rename</button>
        </div>
      </form>}
      {p.dialog === 'search' && <>
        <div className="search-field"><Search size={19} /><input ref={p.searchRef} value={p.query} onChange={event => p.onQuery(event.target.value)} placeholder="Search titles and messages" aria-label="Search chats" /></div>
        <div className="search-results"><p>{p.query ? `${p.results.length} results` : 'Recent conversations'}</p>{p.results.map(item => <button key={item.id} onClick={() => p.onSelectChat(item.id)}><span className="result-icon"><Search size={16} /></span><span>{item.title}</span>{item.pinned && <Pin size={14} />}</button>)}{!p.results.length && <div className="empty-result">No conversations found. Try another search.</div>}</div>
      </>}
      {p.dialog === 'settings' && <div className="settings-content">
        <p className="dialog-intro">Choose how your workspace looks and behaves.</p>
        <label className="setting-row"><span><strong>Theme</strong><small>Follow your system or choose an appearance.</small></span><select value={p.theme} onChange={event => p.onTheme(event.target.value as Theme)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
        <label className="setting-row"><span><strong>Default model</strong><small>Used for new conversations. Selection is simulated.</small></span><select value={p.defaultModel} onChange={event => p.onDefaultModel(event.target.value)}>{p.models.map(name => <option key={name}>{name}</option>)}</select></label>
        <div className="setting-row"><span><strong>Reset mock data</strong><small>Restore sample conversations and discard this session’s changes.</small></span><button className="secondary-button" onClick={p.onReset}>Reset data</button></div>
      </div>}
      {p.dialog === 'profile' && <div className="dialog-copy"><p><strong>Name:</strong> Alex Morgan<br /><strong>Email:</strong> preview@example.com</p><p>This is a fictional profile. Changing passwords or account details is unavailable in the local preview.</p></div>}
      {p.dialog === 'shortcuts' && <div className="dialog-copy"><p>New chat: <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>O</kbd></p><p>Search chats: <kbd>Ctrl</kbd> + <kbd>K</kbd> or <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>K</kbd></p><p>Toggle sidebar: <kbd>Ctrl</kbd> + <kbd>\</kbd></p><p>Focus prompt: <kbd>Shift</kbd> + <kbd>Esc</kbd></p><p>Keyboard shortcuts: <kbd>Ctrl</kbd> + <kbd>/</kbd></p><p>Send: <kbd>Enter</kbd> · New line: <kbd>Shift</kbd> + <kbd>Enter</kbd></p><p>Use ⌘ instead of Ctrl on macOS.</p></div>}
      {p.dialog === 'help' && <div className="dialog-copy"><p>This is a local UI preview with simulated responses. Choose a suggestion or type a message to explore the interface.</p><p>Press <kbd>Ctrl</kbd> + <kbd>K</kbd> (or <kbd>⌘</kbd> + <kbd>K</kbd>) to search conversations. Press Enter to send and Shift + Enter for a new line.</p><p>Attachments and microphone controls are visual previews only.</p></div>}
      {p.dialog === 'activity' && <div className="dialog-copy"><p>Activity is kept in memory for this preview and is not sent to a server.</p><p>{p.chatCount} conversations in this session.</p></div>}
      {(p.dialog === 'scheduled' || p.dialog === 'videos' || p.dialog === 'images') && <div className="dialog-copy"><p>This is a navigation preview only. {p.dialog === 'scheduled' ? 'Scheduling' : p.dialog === 'videos' ? 'Video generation' : 'Image generation'} is not available or connected to a service.</p></div>}
    </div>
  </div>
}
