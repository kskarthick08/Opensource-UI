import type { ReactNode } from 'react'
import { Clapperboard, Clock3, Images, PanelLeftClose, PanelLeftOpen, Search } from 'lucide-react'
import nttDataLogo from '../assets/ntt-data-logo.png'
import compactLogo from '../assets/Logo.png'
import { IconButton } from './IconButton'

type Props = {
  open: boolean
  onExpand: () => void
  onCollapse: () => void
  onNewChat: () => void
  onSearch: () => void
  onExplore: (target: 'scheduled' | 'videos' | 'images') => void
  children: ReactNode
}

function NewChatIcon() {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M19.5 12.5a8 8 0 1 1-8-8" />
    <path d="m10 14 1.1-3.2 6.7-6.7a1.6 1.6 0 0 1 2.3 2.3l-6.7 6.7L10 14Z" />
  </svg>
}

export function WorkspaceSidebar({ open, onExpand, onCollapse, onNewChat, onSearch, onExplore, children }: Props) {
  return <aside className={`sidebar ${open ? 'sidebar-open' : 'sidebar-closed'}`} aria-label="Main navigation">
    <div className="side-top">
      {open ? <>
        <img className="sidebar-logo" src={nttDataLogo} alt="NTT DATA" />
        <IconButton label="Search chats" onClick={onSearch}><Search size={19} /></IconButton>
        <IconButton label="Collapse sidebar" onClick={onCollapse}><PanelLeftClose size={21} /></IconButton>
      </> : <button type="button" className="compact-logo-button" aria-label="Expand sidebar" title="Expand sidebar" onClick={onExpand}><img src={compactLogo} alt="" /><PanelLeftOpen className="compact-expand-icon" size={20} /></button>}
    </div>
    <button className="new-chat" aria-label="New chat" title="New chat" onClick={onNewChat}><NewChatIcon /><span>New chat</span></button>
    {!open && <button className="sidebar-search" aria-label="Search chats" title="Search chats" onClick={onSearch}><Search size={18} /></button>}
    <nav className="sidebar-discover" aria-label="Explore">
      <button aria-label="Scheduled" title="Scheduled" onClick={() => onExplore('scheduled')}><Clock3 size={18} /><span>Scheduled</span></button>
      <button aria-label="Videos" title="Videos" onClick={() => onExplore('videos')}><Clapperboard size={18} /><span>Videos</span></button>
      <button aria-label="Images" title="Images" onClick={() => onExplore('images')}><Images size={18} /><span>Images</span></button>
    </nav>
    {children}
  </aside>
}
