import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type DocumentStatus, type UploadResult } from '../lib/api'
import { watchEvents } from '../lib/events'
import { queryClient } from '../lib/queryClient'

const POLL_MS = 2000
const SKIP_TEXT: Record<string, string> = {
  duplicate: 'already in this collection',
  unsupported_type: 'unsupported file type',
  empty: 'file is empty',
}

/** True while any document is still being ingested, so the list keeps refreshing on its own. */
export function hasPendingDocuments(statuses: DocumentStatus[]): boolean {
  return statuses.some((s) => s === 'queued' || s === 'processing')
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export function describeSkips(skipped: UploadResult['skipped']): string[] {
  return skipped.map((s) => `${s.filename}: ${SKIP_TEXT[s.reason] ?? s.reason}`)
}

export function KnowledgePage() {
  const [selected, setSelected] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [notes, setNotes] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  const { data: collections } = useQuery({ queryKey: ['collections'], queryFn: api.collections })
  const current = collections?.items.find((c) => c.id === selected) ?? null
  const { data: docs } = useQuery({
    queryKey: ['documents', selected],
    queryFn: () => api.documents(selected as string),
    enabled: !!selected,
    refetchInterval: (q) => (hasPendingDocuments((q.state.data?.items ?? []).map((d) => d.status)) ? POLL_MS : false),
  })

  // Live updates from GET /events. Polling (refetchInterval above) remains as the fallback if the channel is down.
  useEffect(
    () =>
      watchEvents(() => {
        void queryClient.invalidateQueries({ queryKey: ['documents'] })
        void queryClient.invalidateQueries({ queryKey: ['collections'] })
      }),
    [],
  )

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: ['collections'] })
    void queryClient.invalidateQueries({ queryKey: ['documents'] })
  }
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : 'Something went wrong')

  const create = useMutation({
    mutationFn: () => api.createCollection({ name: name.trim() }),
    onSuccess: (c) => {
      setName('')
      setError(null)
      setSelected(c.id)
      refreshAll()
    },
    onError: fail,
  })
  const removeCollection = useMutation({
    mutationFn: (id: string) => api.deleteCollection(id),
    onSuccess: () => {
      setSelected(null)
      refreshAll()
    },
    onError: fail,
  })
  const upload = useMutation({
    mutationFn: (files: File[]) => api.uploadDocuments(selected as string, files),
    onSuccess: (r) => {
      setError(null)
      setNotes(describeSkips(r.skipped))
      refreshAll()
    },
    onError: fail,
  })
  const reindex = useMutation({ mutationFn: (id: string) => api.reindexDocument(id), onSuccess: refreshAll, onError: fail })
  const removeDoc = useMutation({ mutationFn: (id: string) => api.deleteDocument(id), onSuccess: refreshAll, onError: fail })

  const onFiles = (list: FileList | null) => {
    if (!list || list.length === 0 || !selected) return
    setNotes([])
    upload.mutate(Array.from(list))
    if (fileInput.current) fileInput.current.value = ''
  }

  return (
    <div className="kb-page">
      <header>
        <Link to="/">← Back to chat</Link>
        <h1>Knowledge</h1>
      </header>
      {error ? <p role="alert" className="error">{error}</p> : null}
      <div className="kb-columns">
        <section className="kb-collections">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (name.trim()) create.mutate()
            }}
          >
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="New collection" aria-label="Collection name" />
            <button type="submit" disabled={!name.trim() || create.isPending}>Create</button>
          </form>
          <ul>
            {collections?.items.map((c) => (
              <li key={c.id}>
                <button className={c.id === selected ? 'active' : ''} onClick={() => { setSelected(c.id); setNotes([]) }}>
                  {c.name} <span className="muted">{c.document_count ?? 0}</span>
                </button>
              </li>
            ))}
          </ul>
          {collections && collections.items.length === 0 ? <p className="muted">No collections yet.</p> : null}
        </section>
        <section className="kb-documents">
          {!current ? (
            <p className="muted">Select or create a collection to add documents.</p>
          ) : (
            <>
              <div className="kb-toolbar">
                <h2>{current.name}</h2>
                <input
                  ref={fileInput}
                  type="file"
                  multiple
                  accept=".pdf,.docx,.pptx,.xlsx,.html,.htm,.md,.markdown,.txt,.csv"
                  onChange={(e) => onFiles(e.target.files)}
                  aria-label="Upload documents"
                  disabled={upload.isPending}
                />
                <button
                  className="danger"
                  onClick={() => window.confirm(`Delete "${current.name}" and all its documents?`) && removeCollection.mutate(current.id)}
                >
                  Delete collection
                </button>
              </div>
              {upload.isPending ? <p role="status">Uploading…</p> : null}
              {notes.length ? <ul className="kb-notes">{notes.map((n) => <li key={n}>Skipped {n}</li>)}</ul> : null}
              <table>
                <thead>
                  <tr><th>File</th><th>Size</th><th>Status</th><th /></tr>
                </thead>
                <tbody>
                  {docs?.items.map((d) => (
                    <tr key={d.id}>
                      <td>{d.filename}</td>
                      <td>{formatSize(d.size_bytes)}</td>
                      <td title={d.error ?? undefined}>
                        {d.status === 'processing' ? `processing ${d.progress}%` : d.status}
                        {d.status === 'ready' && d.chunk_count != null ? ` · ${d.chunk_count} chunks` : ''}
                        {d.status === 'failed' && d.error ? ` · ${d.error}` : ''}
                      </td>
                      <td>
                        <button onClick={() => reindex.mutate(d.id)} disabled={d.status === 'processing'}>Reindex</button>
                        <button onClick={() => removeDoc.mutate(d.id)}>Delete</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {docs && docs.items.length === 0 ? <p className="muted">No documents yet. Upload some above.</p> : null}
            </>
          )}
        </section>
      </div>
    </div>
  )
}
