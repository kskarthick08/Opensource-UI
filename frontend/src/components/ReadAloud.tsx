import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'

type Phase = 'idle' | 'loading' | 'playing'

/** Reads one finished assistant message aloud. The server strips code, links and citation markers first. */
export function ReadAloud({ messageId }: { messageId: string }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [error, setError] = useState<string | null>(null)
  const audio = useRef<HTMLAudioElement | null>(null)
  const url = useRef<string | null>(null)

  const cleanup = () => {
    audio.current?.pause()
    audio.current = null
    if (url.current) URL.revokeObjectURL(url.current)
    url.current = null
  }

  useEffect(() => cleanup, [])

  const toggle = async () => {
    if (phase === 'playing' || phase === 'loading') {
      cleanup()
      setPhase('idle')
      return
    }
    setError(null)
    setPhase('loading')
    try {
      const blob = await api.speak({ message_id: messageId })
      url.current = URL.createObjectURL(blob)
      const el = new Audio(url.current)
      el.onended = () => {
        cleanup()
        setPhase('idle')
      }
      audio.current = el
      await el.play()
      setPhase('playing')
    } catch {
      cleanup()
      setPhase('idle')
      setError('Could not read this aloud.')
    }
  }

  return (
    <>
      <button onClick={() => void toggle()} aria-label={phase === 'idle' ? 'Read aloud' : 'Stop reading'}>
        {phase === 'idle' ? '🔊' : phase === 'loading' ? '…' : '⏹'}
      </button>
      {error ? (
        <span role="alert" className="error">
          {error}
        </span>
      ) : null}
    </>
  )
}
