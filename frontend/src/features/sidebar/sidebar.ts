import template from './sidebar.html?raw'
import logo from '../../assets/ntt-data-logo.png'
import compactLogo from '../../assets/Logo.png'
import { UI } from '../../config/constants'
import { auth, type ThreadSummary, type User } from '../../services/api'
import './sidebar.css'

type Theme = 'light' | 'dark' | 'system'

export interface SidebarOptions {
  user: User
  signal: AbortSignal
  onNewChat: () => void
  onSelectThread: (id: string) => void
  onRename: () => void
  onDeleteThread: () => void
  onLogout: () => void
  onPasswordChanged: () => void
  onFocusPrompt: () => void
  onLlmSettings: () => void
}

export interface SidebarController {
  renderThreads: (threads: ThreadSummary[], activeId?: string) => void
  setThreadStatus: (message: string) => void
  setBusy: (busy: boolean) => void
}

export function mountSidebar(host: HTMLElement, options: SidebarOptions): SidebarController {
  host.innerHTML = template
  const { signal } = options
  const get = <T extends Element>(selector: string): T => {
    const element = host.querySelector<T>(selector)
    if (!element) throw new Error(`Missing sidebar element: ${selector}`)
    return element
  }
  const sidebar = get<HTMLElement>('.workspace-sidebar')
  const toggle = get<HTMLButtonElement>('.sidebar-toggle')
  const expand = get<HTMLButtonElement>('.sidebar-expand')
  const backdrop = get<HTMLButtonElement>('.sidebar-backdrop')
  const profile = get<HTMLButtonElement>('.profile-button')
  const menu = get<HTMLElement>('.profile-menu')
  const settings = get<HTMLButtonElement>('[data-action="settings"]')
  const preferences = get<HTMLElement>('.preferences-flyout')
  const themeButton = get<HTMLButtonElement>('[data-action="theme"]')
  const themeOptions = get<HTMLElement>('.theme-options')
  const rename = get<HTMLButtonElement>('[data-action="rename"]')
  const deleteThread = get<HTMLButtonElement>('[data-action="delete-thread"]')
  const newChat = get<HTMLButtonElement>('.new-chat')
  const threadList = get<HTMLElement>('[data-threads]')
  const threadStatus = get<HTMLElement>('[data-thread-status]')
  const media = window.matchMedia('(prefers-color-scheme: dark)')
  let busy = false
  let closeTimer: number | undefined
  let theme: Theme = 'system'

  get<HTMLImageElement>('.sidebar-logo').src = logo
  get<HTMLImageElement>('.sidebar-compact-logo').src = compactLogo
  host.querySelectorAll<HTMLElement>('[data-sidebar-name]').forEach((element) => {
    element.textContent = options.user.display_name
  })
  host.querySelectorAll<HTMLElement>('[data-sidebar-email]').forEach((element) => {
    element.textContent = options.user.email
  })

  try {
    const saved = localStorage.getItem(UI.themeStorageKey)
    if (saved === 'light' || saved === 'dark') theme = saved
  } catch { /* Storage may be unavailable. */ }
  function applyTheme(): void {
    document.documentElement.dataset.theme = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme
    host.querySelectorAll<HTMLInputElement>('[name="theme"]').forEach((radio) => { radio.checked = radio.value === theme })
  }
  applyTheme()
  media.addEventListener('change', applyTheme, { signal })

  function closePreferences(): void {
    window.clearTimeout(closeTimer)
    preferences.hidden = true
    themeOptions.hidden = true
    settings.setAttribute('aria-expanded', 'false')
    themeButton.setAttribute('aria-expanded', 'false')
  }
  function closeMenu(): void {
    closePreferences()
    menu.hidden = true
    profile.setAttribute('aria-expanded', 'false')
  }
  function setCollapsed(collapsed: boolean): void {
    sidebar.classList.toggle('workspace-sidebar--collapsed', collapsed)
    toggle.tabIndex = collapsed ? -1 : 0
    toggle.setAttribute('aria-hidden', String(collapsed))
    toggle.setAttribute('aria-expanded', String(!collapsed))
    expand.tabIndex = collapsed ? 0 : -1
    expand.setAttribute('aria-hidden', String(!collapsed))
    expand.setAttribute('aria-expanded', String(!collapsed))
    backdrop.hidden = collapsed || window.innerWidth > UI.sidebarBreakpoint
    closeMenu()
  }
  function positionPreferences(): void {
    const bounds = menu.getBoundingClientRect()
    const width = Math.min(260, window.innerWidth - 24)
    const left = Math.max(12, Math.min(bounds.right + 8, window.innerWidth - width - 12))
    preferences.style.left = `${left}px`
    preferences.style.bottom = `${Math.max(12, window.innerHeight - bounds.bottom)}px`
    const themeWidth = Math.min(180, window.innerWidth - 24)
    preferences.classList.toggle('preferences-flyout--stacked', left + width + 8 + themeWidth + 12 > window.innerWidth)
  }
  function openPreferences(focus: boolean): void {
    window.clearTimeout(closeTimer)
    preferences.hidden = false
    settings.setAttribute('aria-expanded', 'true')
    positionPreferences()
    if (focus) themeButton.focus()
  }
  function scheduleClose(): void {
    window.clearTimeout(closeTimer)
    closeTimer = window.setTimeout(closePreferences, UI.sidebarFlyoutCloseMs)
  }
  setCollapsed(window.innerWidth <= UI.sidebarBreakpoint)
  toggle.addEventListener('click', () => setCollapsed(true), { signal })
  expand.addEventListener('click', () => setCollapsed(false), { signal })
  backdrop.addEventListener('click', () => setCollapsed(true), { signal })
  window.addEventListener('resize', () => {
    backdrop.hidden = sidebar.classList.contains('workspace-sidebar--collapsed') || window.innerWidth > UI.sidebarBreakpoint
    if (!preferences.hidden) positionPreferences()
  }, { signal })

  profile.addEventListener('click', () => {
    if (!menu.hidden) closeMenu()
    else { menu.hidden = false; profile.setAttribute('aria-expanded', 'true') }
  }, { signal })
  settings.addEventListener('click', (event) => {
    if (!preferences.hidden && (event.detail === 0 || !window.matchMedia('(hover: hover)').matches)) closePreferences()
    else openPreferences(event.detail === 0)
  }, { signal })
  settings.addEventListener('pointerenter', (event) => { if (event.pointerType === 'mouse') openPreferences(false) }, { signal })
  settings.addEventListener('pointerleave', (event) => { if (event.pointerType === 'mouse') scheduleClose() }, { signal })
  preferences.addEventListener('pointerenter', () => window.clearTimeout(closeTimer), { signal })
  preferences.addEventListener('pointerleave', (event) => { if (event.pointerType === 'mouse') scheduleClose() }, { signal })
  themeButton.addEventListener('click', (event) => {
    window.clearTimeout(closeTimer)
    const toggle = event.detail === 0 || !window.matchMedia('(hover: hover) and (pointer: fine)').matches
    themeOptions.hidden = toggle ? !themeOptions.hidden : false
    themeButton.setAttribute('aria-expanded', String(!themeOptions.hidden))
  }, { signal })
  themeButton.addEventListener('pointerenter', (event) => {
    if (event.pointerType === 'mouse') { themeOptions.hidden = false; themeButton.setAttribute('aria-expanded', 'true') }
  }, { signal })
  host.querySelectorAll<HTMLInputElement>('[name="theme"]').forEach((radio) => {
    radio.addEventListener('change', () => {
      if (radio.value !== 'light' && radio.value !== 'dark' && radio.value !== 'system') return
      theme = radio.value
      applyTheme()
      try { localStorage.setItem(UI.themeStorageKey, theme) } catch { /* Keep session preference. */ }
      closeMenu()
      profile.focus()
    }, { signal })
  })
  for (const action of ['profile', 'shortcuts'] as const) {
    get<HTMLButtonElement>(`[data-action="${action}"]`).addEventListener('click', () => {
      closeMenu()
      get<HTMLDialogElement>(`.${action}-dialog`).showModal()
    }, { signal })
  }
  get<HTMLButtonElement>('[data-action="llm-settings"]').addEventListener('click', () => {
    closeMenu()
    options.onLlmSettings()
  }, { signal })
  const passwordForm = get<HTMLFormElement>('[data-password-form]')
  const passwordStatus = get<HTMLElement>('[data-password-status]')
  const profileDialog = get<HTMLDialogElement>('.profile-dialog')
  profileDialog.addEventListener('close', () => {
    passwordForm.reset()
    passwordStatus.hidden = true
  }, { signal })
  passwordForm.addEventListener('submit', async (event) => {
    event.preventDefault()
    if (!passwordForm.reportValidity()) return
    const current = get<HTMLInputElement>('#current-password')
    const next = get<HTMLInputElement>('#new-password')
    const code = get<HTMLInputElement>('#password-code')
    const submit = passwordForm.querySelector<HTMLButtonElement>('button[type="submit"]')!
    submit.disabled = true
    passwordStatus.hidden = true
    try {
      await auth.changePassword(current.value, next.value, code.value || undefined)
      passwordForm.reset()
      options.onPasswordChanged()
    } catch (error) {
      passwordStatus.textContent = error instanceof Error ? error.message : 'Unable to change password.'
      passwordStatus.hidden = false
    } finally {
      submit.disabled = false
    }
  }, { signal })
  host.querySelectorAll<HTMLDialogElement>('dialog').forEach((dialog) => {
    dialog.querySelector<HTMLButtonElement>('[data-close]')?.addEventListener('click', () => dialog.close(), { signal })
    dialog.addEventListener('close', () => profile.focus(), { signal })
  })
  document.addEventListener('pointerdown', (event) => {
    if (event.target instanceof Node && !get<HTMLElement>('.sidebar-profile').contains(event.target) && !preferences.contains(event.target)) closeMenu()
  }, { signal })
  window.addEventListener('keydown', (event) => {
    if (event.isComposing || event.repeat || document.querySelector('dialog[open]')) return
    if (event.ctrlKey && event.shiftKey && event.code === 'KeyO') {
      event.preventDefault()
      if (!busy) options.onNewChat()
    } else if (event.ctrlKey && !event.shiftKey && event.code === 'Backslash') {
      event.preventDefault()
      setCollapsed(!sidebar.classList.contains('workspace-sidebar--collapsed'))
    } else if (event.ctrlKey && !event.shiftKey && event.code === 'Slash') {
      event.preventDefault()
      closeMenu()
      get<HTMLDialogElement>('.shortcuts-dialog').showModal()
    } else if (event.shiftKey && event.key === 'Escape') {
      event.preventDefault()
      options.onFocusPrompt()
    } else if (event.key === 'Escape' && !themeOptions.hidden) {
      themeOptions.hidden = true
      themeButton.setAttribute('aria-expanded', 'false')
      themeButton.focus()
    } else if (event.key === 'Escape' && !preferences.hidden) {
      closePreferences()
      settings.focus()
    } else if (event.key === 'Escape' && !menu.hidden) {
      closeMenu()
      profile.focus()
    } else if (event.key === 'Escape' && !sidebar.classList.contains('workspace-sidebar--collapsed')) {
      setCollapsed(true)
      expand.focus()
    }
  }, { signal })
  signal.addEventListener('abort', () => window.clearTimeout(closeTimer), { once: true })
  newChat.addEventListener('click', options.onNewChat, { signal })
  rename.addEventListener('click', options.onRename, { signal })
  deleteThread.addEventListener('click', options.onDeleteThread, { signal })
  get<HTMLButtonElement>('[data-action="logout"]').addEventListener('click', options.onLogout, { signal })

  function setBusy(value: boolean): void {
    busy = value
    newChat.disabled = value
    rename.disabled = value
    deleteThread.disabled = value
    threadList.querySelectorAll<HTMLButtonElement>('button').forEach((button) => { button.disabled = value })
  }

  return {
    renderThreads(threads, activeId) {
      rename.hidden = !activeId
      deleteThread.hidden = !activeId
      threadList.replaceChildren()
      for (const item of threads) {
        const button = document.createElement('button')
        button.type = 'button'
        button.className = 'thread'
        button.textContent = item.title
        button.title = item.title
        button.setAttribute('aria-current', String(item.id === activeId))
        button.disabled = busy
        button.addEventListener('click', () => options.onSelectThread(item.id), { signal })
        threadList.append(button)
      }
    },
    setThreadStatus(message) {
      threadStatus.textContent = message
      threadStatus.hidden = !message
    },
    setBusy,
  }
}
