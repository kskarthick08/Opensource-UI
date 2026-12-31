import './styles.css'
import { renderLogin } from './pages/login/login'
import { renderLanding } from './pages/landing/landing'
import { auth, type User } from './services/api'
import { TEXT } from './config/constants'

const root = document.querySelector<HTMLElement>('#root')
if (!root) throw new Error('Application root not found')

let cleanup: (() => void) | undefined

function showWorkspace(user: User): void {
  cleanup?.()
  cleanup = renderLanding(root!, user, showLogin)
  window.scrollTo(0, 0)
}

function showLogin(): void {
  cleanup?.()
  cleanup = undefined
  renderLogin(root!, showWorkspace)
  window.scrollTo(0, 0)
}

const authAction = new URLSearchParams(window.location.search).get('auth_action')
if (authAction === 'verify-email' || authAction === 'reset-password') {
  showLogin()
} else {
  root.textContent = TEXT.loading
  void auth.restore().then((user) => {
    if (user) showWorkspace(user)
    else showLogin()
  })
}
