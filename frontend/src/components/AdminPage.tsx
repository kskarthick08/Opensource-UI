import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api } from '../lib/api'
import { queryClient } from '../lib/queryClient'
import { useAuthStore } from '../stores/authStore'

type Tab = 'users' | 'models' | 'audit'

const msg = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong')

function Users() {
  const [q, setQ] = useState('')
  const me = useAuthStore((s) => s.user)
  const { data } = useQuery({ queryKey: ['admin-users', q], queryFn: () => api.adminUsers(q || undefined) })
  const patch = useMutation({
    mutationFn: (v: { id: string; body: { role?: string; is_active?: boolean } }) => api.adminPatchUser(v.id, v.body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin-users'] }),
  })
  return (
    <section>
      <input aria-label="Search users" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} />
      {patch.error && <p role="alert">{msg(patch.error)}</p>}
      <table>
        <thead>
          <tr>
            <th>Email</th>
            <th>Name</th>
            <th>Role</th>
            <th>Active</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((u) => (
            <tr key={u.id}>
              <td>{u.email}</td>
              <td>{u.display_name}</td>
              <td>
                <select
                  aria-label={`Role of ${u.email}`}
                  value={u.role}
                  disabled={u.id === me?.id}
                  onChange={(e) => patch.mutate({ id: u.id, body: { role: e.target.value } })}
                >
                  <option value="user">user</option>
                  <option value="admin">admin</option>
                </select>
              </td>
              <td>
                <input
                  type="checkbox"
                  aria-label={`Active ${u.email}`}
                  checked={u.is_active}
                  disabled={u.id === me?.id}
                  onChange={(e) => patch.mutate({ id: u.id, body: { is_active: e.target.checked } })}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function Models() {
  const { data } = useQuery({ queryKey: ['admin-models'], queryFn: api.adminModels })
  const patch = useMutation({
    mutationFn: (v: { id: string; body: Record<string, unknown> }) => api.adminPatchModel(v.id, v.body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-models'] })
      void queryClient.invalidateQueries({ queryKey: ['models'] })
    },
  })
  return (
    <section>
      {patch.error && <p role="alert">{msg(patch.error)}</p>}
      <table>
        <thead>
          <tr>
            <th>Alias</th>
            <th>Upstream</th>
            <th>Visibility</th>
            <th>Enabled</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((m) => (
            <tr key={m.id}>
              <td>{m.display_name}</td>
              <td>{m.upstream_name}</td>
              <td>
                <select
                  aria-label={`Visibility of ${m.alias}`}
                  value={m.visibility}
                  onChange={(e) => patch.mutate({ id: m.id, body: { visibility: e.target.value } })}
                >
                  <option value="all">All users</option>
                  <option value="admin">Admins only</option>
                  <option value="restricted">Restricted</option>
                </select>
              </td>
              <td>
                <input
                  type="checkbox"
                  aria-label={`Enabled ${m.alias}`}
                  checked={m.is_enabled}
                  onChange={(e) => patch.mutate({ id: m.id, body: { is_enabled: e.target.checked } })}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function Audit() {
  const { data } = useQuery({ queryKey: ['admin-audit'], queryFn: api.adminAudit })
  return (
    <section>
      <ul>
        {data?.items.map((e) => (
          <li key={e.id}>
            <time>{new Date(e.created_at).toLocaleString()}</time> <strong>{e.action}</strong> {e.target}
          </li>
        ))}
      </ul>
    </section>
  )
}

export function AdminPage() {
  const [tab, setTab] = useState<Tab>('users')
  return (
    <div className="settings-page">
      <nav>
        <Link to="/">← Chat</Link>
        <Link to="/settings">Settings</Link>
      </nav>
      <h1>Admin</h1>
      <div role="tablist">
        {(['users', 'models', 'audit'] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>
      {tab === 'users' && <Users />}
      {tab === 'models' && <Models />}
      {tab === 'audit' && <Audit />}
    </div>
  )
}
