import template from './login.html?raw'
import logo from '../../assets/ntt-data-logo.png'
import './login.css'
import { auth, type User } from '../../services/api'
import { DEMO_LOGIN } from '../../config/constants'

type Mode = 'login' | 'register' | 'forgot'
type Field = 'name' | 'email' | 'password' | 'confirm'

const copy: Record<Mode, { eyebrow: string; title: string; description: string; submit: string }> = {
  login: { eyebrow: 'YOUR WORKSPACE AWAITS', title: 'Good to see you again', description: 'Log in to continue to your workspace.', submit: 'Login' },
  register: { eyebrow: 'LET’S GET STARTED', title: 'Create your account', description: 'A few details and you’re ready to get started.', submit: 'Create account' },
  forgot: { eyebrow: 'ACCOUNT RECOVERY', title: 'Forgot your password?', description: 'Enter your email and we’ll help you get back in.', submit: 'Send reset link' },
}

export function renderLogin(root: HTMLElement, onAuthenticated: (user: User) => void, onPreview: () => void): void {
  root.innerHTML = template
  const get = <T extends Element>(selector: string): T => {
    const element = root.querySelector<T>(selector)
    if (!element) throw new Error(`Missing login element: ${selector}`)
    return element
  }
  const inputs: Record<Field, HTMLInputElement> = {
    name: get('#name'), email: get('#email'), password: get('#password'), confirm: get('#confirm'),
  }
  const form = get<HTMLFormElement>('.login-form')
  const formError = get<HTMLElement>('.form-error')
  const visibilityButtons = root.querySelectorAll<HTMLButtonElement>('[data-visibility]')
  function setVisibility(button: HTMLButtonElement, field: 'password' | 'confirm', visible: boolean): void {
    inputs[field].type = visible ? 'text' : 'password'
    button.setAttribute('aria-pressed', String(visible))
    button.setAttribute('aria-label', `${visible ? 'Hide' : 'Show'} ${field === 'confirm' ? 'confirm password' : 'password'}`)
    button.querySelector<SVGElement>('[data-eye-visible]')?.toggleAttribute('hidden', !visible)
    button.querySelector<SVGElement>('[data-eye-hidden]')?.toggleAttribute('hidden', visible)
  }
  let mode: Mode = 'login'
  let busy = false

  get<HTMLImageElement>('.login-logo').src = logo
  get<HTMLElement>('[data-year]').textContent = String(new Date().getFullYear())

  function clearErrors(): void {
    formError.hidden = true
    for (const field of Object.keys(inputs) as Field[]) {
      const error = get<HTMLElement>(`[data-error="${field}"]`)
      error.hidden = true
      inputs[field].removeAttribute('aria-invalid')
      inputs[field].removeAttribute('aria-describedby')
    }
  }

  function changeMode(next: Mode): void {
    if (busy) return
    mode = next
    clearErrors()
    inputs.password.value = ''
    inputs.confirm.value = ''
    visibilityButtons.forEach((button) => {
      const field = button.dataset.visibility
      if (field === 'password' || field === 'confirm') setVisibility(button, field, false)
    })
    inputs.password.autocomplete = next === 'register' ? 'new-password' : 'current-password'
    get<HTMLElement>('[data-field="name"]').hidden = next !== 'register'
    get<HTMLElement>('[data-field="password"]').hidden = next === 'forgot'
    get<HTMLElement>('[data-field="confirm"]').hidden = next !== 'register'
    get<HTMLButtonElement>('[data-mode="forgot"]').hidden = next !== 'login'
    get<HTMLElement>('[data-switch="login"]').hidden = next !== 'login'
    get<HTMLElement>('[data-switch="back"]').hidden = next === 'login'
    for (const key of ['eyebrow', 'title', 'description', 'submit'] as const) {
      get<HTMLElement>(`[data-copy="${key}"]`).textContent = copy[next][key]
    }
    get<HTMLElement>('#login-title').focus()
  }

  root.querySelectorAll<HTMLButtonElement>('[data-mode]').forEach((button) => {
    button.addEventListener('click', () => changeMode(button.dataset.mode as Mode))
  })

  visibilityButtons.forEach((button) => {
    button.addEventListener('click', () => {
      const field = button.dataset.visibility
      if (field === 'password' || field === 'confirm') {
        setVisibility(button, field, inputs[field].type === 'password')
      }
    })
  })

  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    if (busy) return
    clearErrors()
    const errors: Partial<Record<Field, string>> = {}
    if (!inputs.email.value.trim() || !inputs.email.validity.valid) errors.email = 'Enter a valid email address.'
    if (mode === 'login' && !inputs.password.value) errors.password = 'Enter your password.'
    if (mode === 'register') {
      if (!inputs.name.value.trim()) errors.name = 'Enter your name.'
      if (inputs.password.value.length < 8) errors.password = 'Use at least 8 characters.'
      if (inputs.password.value !== inputs.confirm.value) errors.confirm = 'Passwords do not match.'
    }
    for (const [field, message] of Object.entries(errors) as [Field, string][]) {
      const error = get<HTMLElement>(`[data-error="${field}"]`)
      error.id = `${field}-error`
      error.textContent = message
      error.hidden = false
      inputs[field].setAttribute('aria-invalid', 'true')
      inputs[field].setAttribute('aria-describedby', error.id)
    }
    const firstError = (Object.keys(errors) as Field[])[0]
    if (firstError) {
      inputs[firstError].focus()
      return
    }
    if (mode === 'login' && DEMO_LOGIN.enabled && inputs.email.value.trim() === DEMO_LOGIN.email && inputs.password.value === DEMO_LOGIN.password) {
      inputs.password.value = ''
      onPreview()
      return
    }
    busy = true
    const buttons = Array.from(form.querySelectorAll<HTMLButtonElement>('button'))
    buttons.forEach((button) => { button.disabled = true })
    try {
      if (mode === 'forgot') {
        await auth.forgotPassword(inputs.email.value.trim())
        formError.textContent = 'If an account exists for this email, a reset link may arrive shortly.'
        formError.hidden = false
      } else {
        const user = mode === 'register'
          ? await auth.register(inputs.email.value.trim(), inputs.password.value, inputs.name.value.trim())
          : await auth.login(inputs.email.value.trim(), inputs.password.value)
        inputs.password.value = ''
        inputs.confirm.value = ''
        onAuthenticated(user)
      }
    } catch (error) {
      formError.textContent = error instanceof Error ? error.message : 'Unable to connect. Please try again.'
      formError.hidden = false
    } finally {
      busy = false
      buttons.forEach((button) => { button.disabled = false })
    }
  })
}
