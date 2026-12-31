import { MoreVertical, Pin } from 'lucide-react'
import type { Chat } from '../mocks/mockChats'

export function ChatHistory({ chats, activeChat, activeId, menuId, onSelect, onRename, onMenu }: {
  chats: Chat[]
  activeChat: Chat | null
  activeId: string | null
  menuId: string | null
  onSelect: (id: string) => void
  onRename: (chat: Chat, trigger: HTMLButtonElement) => void
  onMenu: (id: string, trigger: HTMLButtonElement) => void
}) {
  return <>
    <div className="history-heading"><span>Chat history</span><span>{chats.length}</span></div>
    <div className="history-list">
      {activeChat && <button className="rename-current" onClick={event => onRename(activeChat, event.currentTarget)}>Rename current chat</button>}
      {!chats.length && <p className="history-empty">Your conversations will appear here.</p>}
      {chats.map(item => <div className={`history-item ${activeId === item.id ? 'active' : ''}`} key={item.id}>
        <button className="history-select" onClick={() => onSelect(item.id)} title={item.title}>{item.pinned && <Pin size={13} />}<span>{item.title}</span></button>
        <button type="button" className="icon-button history-more" aria-label={`More options for ${item.title}`} aria-expanded={menuId === item.id} aria-haspopup="true" onClick={event => onMenu(item.id, event.currentTarget)}><MoreVertical size={18} /></button>
      </div>)}
    </div>
  </>
}
