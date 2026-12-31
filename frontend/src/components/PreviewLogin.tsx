import { useState, type FormEvent } from 'react'
import { ArrowRight, Eye, EyeOff, LockKeyhole, Mail } from 'lucide-react'
import logo from '../assets/ntt-data-logo.png'
import '../pages/login/login.css'

export function PreviewLogin({ onEnter }: { onEnter: () => void }) {
  const [showPassword, setShowPassword] = useState(false)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (event.currentTarget.reportValidity()) onEnter()
  }

  return <main className="login-layout">
    <section className="brand-panel" aria-label="Welcome to NTT DATA">
      <div className="brand-panel__top"><span className="brand-mark" aria-hidden="true"><span /></span><span>NTT DATA <span className="brand-panel__divider">/</span> DIGITAL EXPERIENCE</span></div>
      <div className="brand-panel__content">
        <div className="eyebrow eyebrow--light"><span /> A BETTER WAY TO WORK</div>
        <h1>Ideas move<br /><em>forward.</em><br />Together.</h1>
        <p>Welcome to a more connected workspace, designed to make every possibility feel closer.</p>
      </div>
      <div className="orbital-art" aria-hidden="true"><div className="orbital-art__ring orbital-art__ring--one" /><div className="orbital-art__ring orbital-art__ring--two" /><div className="orbital-art__ring orbital-art__ring--three" /><div className="orbital-art__core" /><span className="orbital-art__dot orbital-art__dot--one" /><span className="orbital-art__dot orbital-art__dot--two" /><span className="orbital-art__cross">+</span></div>
      <div className="brand-panel__bottom"><span>HUMAN-CENTERED. FUTURE-READY.</span><span>01 — 01</span></div>
    </section>
    <section className="login-panel" aria-labelledby="login-title">
      <header className="login-header"><img className="login-logo" src={logo} alt="NTT DATA" /></header>
      <div className="login-content">
        <div className="login-intro">
          <div className="eyebrow"><span /> YOUR WORKSPACE AWAITS</div>
          <h2 id="login-title">Good to see you again<span className="heading-dot">.</span></h2>
          <p>Log in to continue to your workspace.</p>
        </div>
        <div className="preview-notice">Local preview only — this form does not authenticate. Do not enter real credentials. Changes reset on reload.</div>
        <button type="button" className="preview-open" onClick={onEnter}>Open preview workspace</button>
        <form className="login-form" onSubmit={submit}>
          <div className="field"><label htmlFor="preview-email">Email address</label><div className="input-wrap"><Mail aria-hidden="true" /><input id="preview-email" type="email" autoComplete="off" placeholder="you@example.com" required /></div></div>
          <div className="field"><label htmlFor="preview-password">Password</label><div className="input-wrap"><LockKeyhole aria-hidden="true" /><input id="preview-password" type={showPassword ? 'text' : 'password'} autoComplete="off" placeholder="Enter a mock password" required /><button className="visibility-toggle" type="button" aria-label={showPassword ? 'Hide password' : 'Show password'} aria-pressed={showPassword} onClick={() => setShowPassword(!showPassword)}>{showPassword ? <EyeOff /> : <Eye />}</button></div></div>
          <button className="submit-button" type="submit"><span>Login to preview</span><ArrowRight aria-hidden="true" /></button>
        </form>
        <div className="security-note"><div><strong>Designed for your workspace.</strong><p>Use fictional credentials when exploring this local preview.</p></div></div>
      </div>
      <footer className="login-footer"><span>© {new Date().getFullYear()} NTT DATA</span><span>Made for what’s next <span aria-hidden="true">✳</span></span></footer>
    </section>
  </main>
}
