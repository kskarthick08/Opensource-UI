import './styles.css'
import './mocks/preview.css'
import { USE_MOCK_DATA } from './mocks/mockService'
import { renderLogin } from './pages/login/login'
import { renderLanding } from './pages/landing/landing'
import { auth, type User } from './services/api'
import { TEXT } from './config/constants'

const root = document.querySelector<HTMLElement>('#root')
if (!root) throw new Error('Application root not found')

if (USE_MOCK_DATA) {
  const badge = document.createElement('div')
  badge.className = 'mock-preview-badge'
  badge.textContent = 'Local preview · simulated data'
  document.body.append(badge)
}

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
