import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api } from '../lib/api'
import { Markdown } from './Markdown'

/** Public, read-only view of a shared snapshot. No sidebar, no composer, no actions. */
export function SharedPage() {
  const { token = '' } = useParams()
  const { data, isLoading, isError } = useQuery({
    queryKey: ['shared', token],
    queryFn: () => api.sharedThread(token),
    retry: false,
  })

  if (isLoading) return <div className="splash" role="status">Loading…</div>
  if (isError || !data) {
    return (
      <main className="shared-page">
        <h1>Link not available</h1>
        <p className="muted">This link has been stopped, has expired, or never existed.</p>
      </main>
    )
  }

  return (
    <main className="shared-page">
      <header>
        <h1>{data.title}</h1>
        <p className="muted">Shared snapshot, {new Date(data.shared_at).toLocaleString()}</p>
      </header>
      {data.messages.map((m, i) => (
        <div key={i} className={`msg ${m.role}`}>
          {m.role === 'user' ? <div className="bubble">{m.content}</div> : <Markdown text={m.content} citations={[]} />}
        </div>
      ))}
    </main>
  )
}
