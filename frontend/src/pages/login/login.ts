import template from './login.html?raw'
import logo from '../../assets/ntt-data-logo.png'
import './login.css'
import { auth, type LoginResult, type User } from '../../services/api'
import { USE_MOCK_DATA } from '../../mocks/mockService'

type Mode = 'login' | 'register' | 'forgot' | 'mfa' | 'reset'
type Field = 'name' | 'email' | 'password' | 'confirm'
type Challenge = Exclude<LoginResult, { status: 'authenticated' }>

const copy: Record<Mode, { eyebrow: string; title: string; description: string; submit: string }> = {
  login: { eyebrow: 'YOUR WORKSPACE AWAITS', title: 'Good to see you again', description: 'Log in to continue to your workspace.', submit: 'Login' },
  register: { eyebrow: 'LET’S GET STARTED', title: 'Create your account', description: 'Enter your details to create an account.', submit: 'Create account' },
  forgot: { eyebrow: 'ACCOUNT RECOVERY', title: 'Forgot your password?', description: 'Enter your email to request a reset link.', submit: 'Send reset link' },
  mfa: { eyebrow: 'TWO-STEP VERIFICATION', title: 'Verify it’s you', description: 'Enter the code from your authenticator app.', submit: 'Verify code' },
  reset: { eyebrow: 'ACCOUNT RECOVERY', title: 'Choose a new password', description: 'Enter your new password and authenticator code, if required.', submit: 'Reset password' },
}

export function renderLogin(root: HTMLElement, onAuthenticated: (user: User) => void): void {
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
  const code = get<HTMLInputElement>('#mfa-code')
  const visibilityButtons = root.querySelectorAll<HTMLButtonElement>('[data-visibility]')
  let mode: Mode = 'login'
  let busy = false
  let challenge: Challenge | null = null
  let resetToken: string | null = null

  get<HTMLImageElement>('.login-logo').src = logo
  get<HTMLElement>('[data-year]').textContent = String(new Date().getFullYear())

  if (USE_MOCK_DATA) {
    const preview = document.createElement('div')
    preview.className = 'mock-preview-login'
    const note = document.createElement('p')
    note.textContent = 'Local preview only. Do not enter real credentials. Changes reset when you reload.'
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = 'Open preview workspace'
    button.addEventListener('click', async () => {
      button.disabled = true
      try {
        const result = await auth.login('preview@example.com', 'preview')
        if (result.status === 'authenticated') onAuthenticated(result.user)
      } catch {
        button.disabled = false
        formError.textContent = 'Unable to open the preview. Reload and try again.'
        formError.hidden = false
      }
    })
    preview.append(note, button)
    form.before(preview)
  }

  function setVisibility(button: HTMLButtonElement, field: 'password' | 'confirm', visible: boolean): void {
    inputs[field].type = visible ? 'text' : 'password'
    button.setAttribute('aria-pressed', String(visible))
    button.setAttribute('aria-label', `${visible ? 'Hide' : 'Show'} ${field === 'confirm' ? 'confirm password' : 'password'}`)
    button.querySelector<SVGElement>('[data-eye-visible]')?.toggleAttribute('hidden', !visible)
    button.querySelector<SVGElement>('[data-eye-hidden]')?.toggleAttribute('hidden', visible)
  }

  function clearErrors(): void {
    formError.hidden = true
    code.removeAttribute('aria-invalid')
    for (const field of Object.keys(inputs) as Field[]) {
      get<HTMLElement>(`[data-error="${field}"]`).hidden = true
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
    code.value = ''
    if (next !== 'mfa') {
      challenge = null
      get<HTMLElement>('[data-mfa-secret]').textContent = ''
    }
    if (next !== 'reset') resetToken = null
    visibilityButtons.forEach((button) => {
      const field = button.dataset.visibility
      if (field === 'password' || field === 'confirm') setVisibility(button, field, false)
    })
    inputs.password.autocomplete = next === 'register' || next === 'reset' ? 'new-password' : 'current-password'
    get<HTMLElement>('[data-field="name"]').hidden = next !== 'register'
    get<HTMLElement>('[data-field="email"]').hidden = next === 'mfa' || next === 'reset'
    get<HTMLElement>('[data-field="password"]').hidden = next === 'forgot' || next === 'mfa'
    get<HTMLElement>('[data-field="confirm"]').hidden = next !== 'register' && next !== 'reset'
    get<HTMLElement>('[data-field="mfa"]').hidden = next !== 'mfa' && next !== 'reset'
    get<HTMLElement>('[data-mfa-enrollment]').hidden = true
    get<HTMLButtonElement>('[data-mode="forgot"]').hidden = next !== 'login'
    get<HTMLElement>('[data-resend-container]').hidden = next !== 'login'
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
  get<HTMLButtonElement>('[data-resend-verification]').addEventListener('click', async () => {
    if (busy) return
    clearErrors()
    if (!inputs.email.value.trim() || !inputs.email.validity.valid) {
      formError.textContent = 'Enter a valid email address.'
      formError.hidden = false
      inputs.email.focus()
      return
    }
    busy = true
    const button = get<HTMLButtonElement>('[data-resend-verification]')
    button.disabled = true
    try {
      await auth.resendVerification(inputs.email.value.trim())
      formError.textContent = 'If the account needs verification, an email may arrive shortly.'
    } catch (error) {
      formError.textContent = error instanceof Error ? error.message : 'Unable to send verification email.'
    } finally {
      formError.hidden = false
      busy = false
      button.disabled = false
    }
  })
  visibilityButtons.forEach((button) => {
    button.addEventListener('click', () => {
      const field = button.dataset.visibility
      if (field === 'password' || field === 'confirm') setVisibility(button, field, inputs[field].type === 'password')
    })
  })

  const params = new URLSearchParams(window.location.search)
  const action = params.get('auth_action')
  const token = params.get('token')
  if (action || token) {
    params.delete('auth_action')
    params.delete('token')
    const query = params.toString()
    window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`)
    if (token && action === 'reset-password') {
      changeMode('reset')
      resetToken = token
    } else if (token && action === 'verify-email') {
      void auth.verifyEmail(token).then((result) => {
        formError.textContent = result.message
        formError.hidden = false
      }).catch((error: unknown) => {
        formError.textContent = error instanceof Error ? error.message : 'Unable to verify email.'
        formError.hidden = false
      })
    }
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    if (busy) return
    clearErrors()
    const errors: Partial<Record<Field, string>> = {}
    if (mode !== 'mfa' && mode !== 'reset' && (!inputs.email.value.trim() || !inputs.email.validity.valid)) errors.email = 'Enter a valid email address.'
    if (mode === 'login' && !inputs.password.value) errors.password = 'Enter your password.'
    if (mode === 'register' || mode === 'reset') {
      if (mode === 'register' && !inputs.name.value.trim()) errors.name = 'Enter your name.'
      if (inputs.password.value.length < 12) errors.password = 'Use at least 12 characters.'
      if (inputs.password.value !== inputs.confirm.value) errors.confirm = 'Passwords do not match.'
    }
    for (const [field, message] of Object.entries(errors) as [Field, string][]) {
      const fieldError = get<HTMLElement>(`[data-error="${field}"]`)
      fieldError.id = `${field}-error`
      fieldError.textContent = message
      fieldError.hidden = false
      inputs[field].setAttribute('aria-invalid', 'true')
      inputs[field].setAttribute('aria-describedby', fieldError.id)
    }
    const firstError = (Object.keys(errors) as Field[])[0]
    if (firstError) {
      inputs[firstError].focus()
      return
    }
    if ((mode === 'mfa' && !/^[0-9]{6}$/.test(code.value)) || (mode === 'reset' && code.value !== '' && !/^[0-9]{6}$/.test(code.value))) {
      code.setAttribute('aria-invalid', 'true')
      formError.textContent = 'Enter a six-digit authenticator code.'
      formError.hidden = false
      code.focus()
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
      } else if (mode === 'register') {
        await auth.register(inputs.email.value.trim(), inputs.password.value, inputs.name.value.trim())
        inputs.password.value = ''
        inputs.confirm.value = ''
        formError.textContent = 'If the account can be created, follow the verification instructions sent to your email. In local development, you can sign in.'
        formError.hidden = false
      } else if (mode === 'reset') {
        if (!resetToken) throw new Error('The reset link is invalid. Request a new link.')
        await auth.resetPassword(resetToken, inputs.password.value, code.value || undefined)
        busy = false
        changeMode('login')
        formError.textContent = 'Password updated. Sign in again.'
        formError.hidden = false
      } else if (mode === 'mfa') {
        if (!challenge) throw new Error('Verification expired. Sign in again.')
        const user = await auth.verifyMfa(challenge.challenge, code.value, challenge.status === 'mfa_enrollment_required')
        onAuthenticated(user)
      } else {
        const result = await auth.login(inputs.email.value.trim(), inputs.password.value)
        inputs.password.value = ''
        if (result.status === 'authenticated') {
          onAuthenticated(result.user)
        } else {
          busy = false
          changeMode('mfa')
          challenge = result
          if (result.status === 'mfa_enrollment_required') {
            get<HTMLElement>('[data-mfa-secret]').textContent = result.secret
            get<HTMLElement>('[data-mfa-enrollment]').hidden = false
          }
          code.focus()
        }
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
