import { useState } from 'react'
import { api } from '../lib/api'

/** Creates a read-only snapshot link for a thread, or revokes the existing ones. */
export function ShareButton({ threadId }: { threadId: string }) {
  const [link, setLink] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)

  const create = async () => {
    setBusy(true)
    setMessage(null)
    try {
      const r = await api.shareThread(threadId)
      setLink(`${window.location.origin}${r.url}`)
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Could not create a link.')
    } finally {
      setBusy(false)
    }
  }

  const revoke = async () => {
    setBusy(true)
    try {
      await api.unshareThread(threadId)
      setLink(null)
      setMessage('Sharing stopped. Existing links no longer work.')
    } catch {
      setMessage('Could not stop sharing.')
    } finally {
      setBusy(false)
    }
  }

  const copy = async () => {
    if (!link) return
    try {
      await navigator.clipboard.writeText(link)
      setMessage('Link copied.')
    } catch {
      setMessage('Copy failed. Select the link and copy it manually.')
    }
  }

  return (
    <details className="share-menu">
      <summary>Share</summary>
      <div className="share-panel">
        <p className="muted">Anyone with the link can read a snapshot of this conversation as it is now.</p>
        {link ? (
          <>
            <input readOnly value={link} aria-label="Share link" onFocus={(e) => e.currentTarget.select()} />
            <button onClick={() => void copy()}>Copy</button>
            <button disabled={busy} onClick={() => void revoke()}>
              Stop sharing
            </button>
          </>
        ) : (
          <>
            <button disabled={busy} onClick={() => void create()}>
              Create link
            </button>
            <button disabled={busy} onClick={() => void revoke()}>
              Revoke existing links
            </button>
          </>
        )}
        {message ? (
          <p role="status" className="muted">
            {message}
          </p>
        ) : null}
      </div>
    </details>
  )
}
