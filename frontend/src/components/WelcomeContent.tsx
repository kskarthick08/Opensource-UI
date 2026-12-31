import { Code2, Lightbulb, PenLine, Sparkles } from 'lucide-react'
import { suggestions } from '../mocks/mockChats'

const icons = { plan: Lightbulb, learn: Sparkles, write: PenLine, code: Code2 }

export function WelcomeBanner({ leaving, onContinue }: { leaving: boolean; onContinue: () => void }) {
  return <section className={`welcome-banner ${leaving ? 'welcome-banner-leaving' : ''}`} onClick={onContinue} aria-labelledby="welcome-heading">
    <div className="welcome-banner-card">
      <div className="eyebrow"><span className="welcome-dot" /> YOUR WORKSPACE</div>
      <h1 id="welcome-heading">Welcome, Alex Morgan<span className="heading-dot">.</span></h1>
      <p>Your ideas start here. Let’s explore what’s possible together.</p>
      <button type="button" onClick={onContinue}>Click anywhere here to continue, or wait a moment.</button>
    </div>
  </section>
}

export function EmptyWelcome({ hasDraft }: { hasDraft: boolean }) {
  return <section className="welcome content-width" aria-hidden={hasDraft} inert={hasDraft}>
    <div className="welcome-inner">
      <h1 className="chat-heading">How can I help you today<span className="heading-dot">?</span></h1>
      <p className="welcome-copy">Ask anything or choose a starting point below.</p>
    </div>
  </section>
}

export function SuggestionTiles({ hasDraft, onChoose }: { hasDraft: boolean; onChoose: (prompt: string) => void }) {
  return <div className="empty-suggestions" aria-hidden={hasDraft} inert={hasDraft}>
    <div className="suggestion-grid content-width">{suggestions.map(item => {
      const SuggestionIcon = icons[item.icon]
      return <button key={item.label} className="suggestion" onClick={() => onChoose(item.prompt)}>
        <span className="suggestion-icon"><SuggestionIcon size={19} /></span><span className="suggestion-label">{item.label}</span><span className="suggestion-title">{item.title}</span>
      </button>
    })}</div>
  </div>
}
