import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { useUiStore } from '../stores/uiStore'

export function SettingsPage() {
  const theme = useUiStore((state) => state.theme)
  const setTheme = useUiStore((state) => state.setTheme)
  const model = useUiStore((state) => state.selectedModel)
  const setModel = useUiStore((state) => state.setSelectedModel)
  const models = useQuery({ queryKey: ['models'], queryFn: api.models })

  return (
    <div className="settings-page">
      <nav><Link to="/">← Chat</Link></nav>
      <h1>Settings</h1>
      <section aria-label="Appearance and models">
        <form onSubmit={(event) => event.preventDefault()}>
          <label>
            Theme
            <select value={theme} onChange={(event) => setTheme(event.target.value as typeof theme)}>
              <option value="system">System</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </label>
          <label>
            Default model
            <select
              value={model ?? ''}
              onChange={(event) => setModel(event.target.value || null)}
              disabled={models.isLoading}
            >
              <option value="">Default model</option>
              {models.data?.items.map((item) => (
                <option key={item.alias} value={item.alias}>{item.display_name}</option>
              ))}
            </select>
          </label>
          {models.isError && <p role="alert">Unable to load models. Try again later.</p>}
        </form>
      </section>
    </div>
  )
}
