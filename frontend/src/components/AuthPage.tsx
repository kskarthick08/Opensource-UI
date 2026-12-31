import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { ApiError } from '../lib/api'
import { useAuthStore } from '../stores/authStore'
import nttLogo from '../assets/GlobalLogo_NTTDATA_FutureBlue_RGB.png'

export function AuthPage() {
  const { status, login, register } = useAuthStore()
  const location = useLocation()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (status === 'authed') {
    const from = (location.state as { from?: string } | null)?.from ?? '/'
    return <Navigate to={from} replace />
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      if (mode === 'login') await login(email, password)
      else await register(email, password, name || email.split('@')[0])
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <aside className="redesign-brand" aria-label="NTT DATA AI workspace">
        <div className="redesign-brand__top"><span className="redesign-brand__mark" /> NTT DATA <span>/</span> AI WORKSPACE</div>
        <div className="redesign-brand__content">
          <div className="redesign-brand__eyebrow">INTELLIGENCE, REIMAGINED</div>
          <h2>Your ideas.<br /><em>Amplified.</em></h2>
          <p>A smarter space to explore ideas, find answers and get more done together.</p>
        </div>
        <div className="redesign-brand__orbit" aria-hidden="true">
          <span /><span /><span /><i />
        </div>
        <div className="redesign-brand__bottom">NTT DATA AI WORKSPACE <span>BUILT FOR WHAT’S NEXT</span></div>
      </aside>
      <form className="auth-card" onSubmit={submit} aria-label={mode === 'login' ? 'Sign in' : 'Create account'}>
        <img className="auth-logo" src={nttLogo} alt="NTT DATA" />
        <h1>{mode === 'login' ? 'Sign in' : 'Create account'}</h1>
        {mode === 'register' && (
          <label>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={80} />
          </label>
        )}
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            minLength={mode === 'register' ? 8 : undefined}
            required
          />
        </label>
        {error && (
          <p role="alert" className="auth-error">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setMode(mode === 'login' ? 'register' : 'login')
            setError(null)
          }}
        >
          {mode === 'login' ? 'Need an account? Register' : 'Have an account? Sign in'}
        </button>
      </form>
    </div>
  )
}
