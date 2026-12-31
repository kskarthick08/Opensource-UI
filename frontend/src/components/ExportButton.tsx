import { useState } from 'react'
import { api } from '../lib/api'
import { activePath, downloadText, exportFileName, toJson, toMarkdown } from '../lib/exportThread'

/** Downloads the active branch of a thread as Markdown or JSON. Fetches fresh so a finished reply is included. */
export function ExportButton({ threadId }: { threadId: string }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const run = async (kind: 'md' | 'json') => {
    setBusy(true)
    setError(null)
    try {
      const d = await api.getThread(threadId)
      const path = activePath(d.messages, d.thread.active_leaf_id)
      if (!path.length) {
        setError('Nothing to export yet.')
        return
      }
      const title = d.thread.title
      if (kind === 'md') downloadText(exportFileName(title, 'md'), toMarkdown(title, path), 'text/markdown')
      else downloadText(exportFileName(title, 'json'), toJson(title, path), 'application/json')
    } catch {
      setError('Could not export this conversation.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="share-menu export-menu">
      <summary>Export</summary>
      <div className="share-panel">
        <button disabled={busy} onClick={() => void run('md')}>
          Markdown (.md)
        </button>
        <button disabled={busy} onClick={() => void run('json')}>
          JSON (.json)
        </button>
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : null}
      </div>
    </details>
  )
}
