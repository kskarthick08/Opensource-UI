import type { RefObject } from 'react'
import { Activity, Check, ChevronRight, CircleHelp, Keyboard, LogOut, Settings, SunMoon, UserRound } from 'lucide-react'

export type Theme = 'system' | 'light' | 'dark'
type ProfileDialog = 'shortcuts' | 'settings' | 'profile' | 'activity' | 'help'

type Props = {
  profileRef: RefObject<HTMLDivElement | null>
  profileOpen: boolean
  settingsOpen: boolean
  themeOpen: boolean
  theme: Theme
  onToggleProfile: () => void
  onToggleSettings: () => void
  onToggleTheme: () => void
  onChooseTheme: (theme: Theme) => void
  onOpenDialog: (dialog: ProfileDialog) => void
  onLogout: () => void
}

export function ProfileMenu(props: Props) {
  return <div className="profile-area" ref={props.profileRef}>
    {props.profileOpen && <div className="profile-popover">
      <div className="profile-settings">
        <button type="button" aria-expanded={props.settingsOpen} aria-controls="sidebar-settings" onClick={props.onToggleSettings}><Settings size={18} /><span>Settings</span><ChevronRight size={16} /></button>
        {props.settingsOpen && <div className="settings-popover" id="sidebar-settings">
          <p>Preferences</p>
          <button type="button" aria-expanded={props.themeOpen} onClick={props.onToggleTheme}><SunMoon size={18} /><span>Theme</span><ChevronRight className={props.themeOpen ? 'chevron-open' : ''} size={16} /></button>
          {props.themeOpen && <div className="theme-submenu" role="group" aria-label="Theme">
            {(['system', 'light', 'dark'] as const).map(choice => <button key={choice} type="button" onClick={() => props.onChooseTheme(choice)}><span className="theme-check">{props.theme === choice && <Check size={15} />}</span>{choice[0].toUpperCase() + choice.slice(1)}</button>)}
          </div>}
          <button type="button" onClick={() => props.onOpenDialog('shortcuts')}><Keyboard size={18} /><span>Keyboard shortcuts</span></button>
          <button type="button" onClick={() => props.onOpenDialog('settings')}><Settings size={18} /><span>Workspace settings</span></button>
          <p>Account</p>
          <button type="button" onClick={() => props.onOpenDialog('profile')}><UserRound size={18} /><span>Profile</span></button>
          <button type="button" onClick={() => props.onOpenDialog('activity')}><Activity size={18} /><span>Activity</span></button>
          <p>Support</p>
          <button type="button" onClick={() => props.onOpenDialog('help')}><CircleHelp size={18} /><span>Help</span></button>
        </div>}
      </div>
      <button onClick={props.onLogout}><LogOut size={18} />Log out</button>
    </div>}
    <button className="profile-button" aria-expanded={props.profileOpen} aria-label="Alex Morgan profile menu" onClick={props.onToggleProfile}><span className="avatar"><UserRound size={18} /></span><span className="profile-name">Alex Morgan</span></button>
  </div>
}
