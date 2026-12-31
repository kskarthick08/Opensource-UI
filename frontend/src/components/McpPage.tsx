import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, type McpServer } from '../lib/api'
import { queryClient } from '../lib/queryClient'
import { useAuthStore } from '../stores/authStore'

const msg = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong')
const STATUS_LABEL: Record<McpServer['status'], string> = {
  healthy: 'Healthy',
  unreachable: 'Unreachable',
  auth_failed: 'Auth failed',
  unknown: 'Not checked',
}

function AddServer({ isAdmin }: { isAdmin: boolean }) {
  const [name, setName] = useState('')
  const [display, setDisplay] = useState('')
  const [url, setUrl] = useState('')
  const [token, setToken] = useState('')
  const [global, setGlobal] = useState(false)
  const [approval, setApproval] = useState(false)
  const add = useMutation({
    mutationFn: () =>
      api.createMcpServer({
        name,
        display_name: display || name,
        url,
        scope: global ? 'global' : 'user',
        requires_approval: approval,
        auth: token ? { type: 'bearer', token } : { type: 'none' },
      }),
    onSuccess: () => {
      setName('')
      setDisplay('')
      setUrl('')
      setToken('')
      void queryClient.invalidateQueries({ queryKey: ['mcp-servers'] })
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    add.mutate()
  }
  return (
    <form onSubmit={submit} aria-label="Add MCP server">
      <h2>Add a server</h2>
      <label>
        Name (letters, digits and underscores; becomes the tool prefix)
        <input value={name} onChange={(e) => setName(e.target.value)} pattern="[a-z][a-z0-9_]{1,31}" required />
      </label>
      <label>
        Display name
        <input value={display} onChange={(e) => setDisplay(e.target.value)} maxLength={80} />
      </label>
      <label>
        URL
        <input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://host/mcp" required />
      </label>
      <label>
        Bearer token (optional, stored encrypted, never shown again)
        <input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" />
      </label>
      <label>
        <input type="checkbox" checked={approval} onChange={(e) => setApproval(e.target.checked)} />
        Ask me before every tool call
      </label>
      {isAdmin && (
        <label>
          <input type="checkbox" checked={global} onChange={(e) => setGlobal(e.target.checked)} />
          Global (available to all users)
        </label>
      )}
      <button type="submit" disabled={add.isPending}>
        {add.isPending ? 'Connecting…' : 'Connect and save'}
      </button>
      {add.error && <p role="alert">{msg(add.error)}</p>}
    </form>
  )
}

function ServerRow({ s, canEdit }: { s: McpServer; canEdit: boolean }) {
  const [result, setResult] = useState<string | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['mcp-servers'] })
  const reload = useMutation({ mutationFn: () => api.refreshMcpServer(s.id), onSuccess: refresh })
  const remove = useMutation({ mutationFn: () => api.deleteMcpServer(s.id), onSuccess: refresh })
  const pref = useMutation({ mutationFn: (on: boolean) => api.setMcpPreference(s.id, on), onSuccess: refresh })
  const enable = useMutation({ mutationFn: (on: boolean) => api.patchMcpServer(s.id, { is_enabled: on }), onSuccess: refresh })
  const test = useMutation({
    mutationFn: (tool: string) => api.testMcpTool(s.id, tool, {}),
    onSuccess: (r) => setResult(`${r.status} in ${r.duration_ms} ms: ${r.summary}`),
    onError: (e) => setResult(msg(e)),
  })
  const error = reload.error ?? remove.error ?? pref.error ?? enable.error

  return (
    <li className="mcp-row">
      <strong>{s.display_name}</strong> <code>{s.name}</code> <small>{s.scope}</small>{' '}
      <span className={`status status-${s.status}`}>{STATUS_LABEL[s.status]}</span>
      {s.last_error && <small role="note"> {s.last_error}</small>}
      <div>
        {s.tools.length ? s.tools.map((t) => <code key={t.name} title={t.description}>{t.name} </code>) : <small>No tools cached</small>}
      </div>
      <div>
        {s.scope === 'global' && (
          <label>
            <input type="checkbox" checked={s.preference.is_enabled} onChange={(e) => pref.mutate(e.target.checked)} />
            Use this server
          </label>
        )}
        {canEdit && (
          <>
            {s.scope === 'builtin' ? (
              <label>
                <input type="checkbox" checked={s.is_enabled} onChange={(e) => enable.mutate(e.target.checked)} />
                Enabled
              </label>
            ) : (
              <button type="button" onClick={() => remove.mutate()}>Delete</button>
            )}
            <button type="button" onClick={() => reload.mutate()} disabled={reload.isPending}>Refresh tools</button>
            {s.tools[0] && (
              <button type="button" onClick={() => test.mutate(s.tools[0].name)} disabled={test.isPending}>
                Test {s.tools[0].name}
              </button>
            )}
          </>
        )}
      </div>
      {result && <p role="status">{result}</p>}
      {error && <p role="alert">{msg(error)}</p>}
    </li>
  )
}

export function McpPage() {
  const user = useAuthStore((s) => s.user)
  const isAdmin = user?.role === 'admin'
  const { data } = useQuery({ queryKey: ['mcp-servers'], queryFn: api.mcpServers })
  const items = data?.items ?? []
  const canEdit = (s: McpServer) => (s.scope === 'user' ? true : isAdmin)
  return (
    <div className="settings-page">
      <nav>
        <Link to="/">← Chat</Link>
        <Link to="/settings">Settings</Link>
      </nav>
      <h1>MCP servers</h1>
      <p>Tools from these servers are offered to the assistant when the MCP tools pill is on and the persona allows them.</p>
      <ul>
        {items.map((s) => (
          <ServerRow key={s.id} s={s} canEdit={canEdit(s)} />
        ))}
        {!items.length && <li>No servers yet.</li>}
      </ul>
      <AddServer isAdmin={isAdmin} />
    </div>
  )
}
