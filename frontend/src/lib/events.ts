import { fetchEventSource } from '@microsoft/fetch-event-source'
import { authHeaders } from './queryClient'
import { refreshAccessToken } from './token'

export interface DocumentStatusEvent {
  id: string
  collection_id: string
  status: 'queued' | 'processing' | 'ready' | 'failed'
  progress: number
  error: string | null
  chunk_count: number | null
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

/**
 * Subscribe to the per-user `GET /events` channel. Reconnects with backoff (a GET is safe to repeat) and refreshes
 * the access token on 401. Returns an unsubscribe function. Callers keep their own polling as a fallback.
 */
export function watchEvents(onDocumentStatus: (e: DocumentStatusEvent) => void): () => void {
  const ac = new AbortController()
  const run = async () => {
    let delay = 1000
    while (!ac.signal.aborted) {
      try {
        await fetchEventSource('/api/events', {
          headers: authHeaders(),
          signal: ac.signal,
          openWhenHidden: true,
          async onopen(res) {
            if (!res.ok) {
              if (res.status === 401) await refreshAccessToken()
              throw new Error(`HTTP ${res.status}`)
            }
            delay = 1000
          },
          onmessage(ev) {
            if (ev.event !== 'document_status') return
            try {
              onDocumentStatus(JSON.parse(ev.data) as DocumentStatusEvent)
            } catch {
              /* ignore a malformed frame */
            }
          },
          onerror(err) {
            throw err // stop the library's own retry: the loop below owns reconnection
          },
        })
      } catch {
        /* dropped or rejected: fall through to the backoff */
      }
      if (ac.signal.aborted) return
      await sleep(delay)
      delay = Math.min(delay * 2, 15000)
    }
  }
  void run()
  return () => ac.abort()
}
