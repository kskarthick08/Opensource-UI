import './styles.css'
import { renderLogin } from './pages/login/login'
import { renderLanding } from './pages/landing/landing'
import { auth, type User } from './services/api'
import { TEXT } from './config/constants'

const root = document.querySelector<HTMLElement>('#root')
if (!root) throw new Error('Application root not found')

let cleanup: (() => void) | undefined

function showWorkspace(user: User | null): void {
  cleanup?.()
  cleanup = renderLanding(root!, user, showLogin)
  window.scrollTo(0, 0)
}

function showLogin(): void {
  cleanup?.()
  cleanup = undefined
  renderLogin(root!, showWorkspace, () => showWorkspace(null))
  window.scrollTo(0, 0)
}

root.textContent = TEXT.loading
void auth.restore().then((user) => {
  if (user) showWorkspace(user)
  else showLogin()
})
