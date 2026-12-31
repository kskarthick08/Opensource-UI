import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, useEffect, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AdminPage } from './components/AdminPage'
import { AuthPage } from './components/AuthPage'
import { ChatPage } from './components/ChatPage'
import { KnowledgePage } from './components/KnowledgePage'
import { McpPage } from './components/McpPage'
import { SettingsPage } from './components/SettingsPage'
import { SharedPage } from './components/SharedPage'
import { queryClient } from './lib/queryClient'
import { useAuthStore } from './stores/authStore'
import { useUiStore } from './stores/uiStore'
import './styles.css'
import './auth.css'
import './approval.css'
import './knowledge.css'
import './artifacts.css'
import './glass.css'
import './redesign.css'

function RequireAuth({ children, admin = false }: { children: ReactNode; admin?: boolean }) {
  const { status, user } = useAuthStore()
  const location = useLocation()
  if (status === 'loading') return <div className="splash" role="status">Loading…</div>
  if (status === 'anon') return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (admin && user?.role !== 'admin') return <Navigate to="/" replace />
  return <>{children}</>
}

function App() {
  const theme = useUiStore((s) => s.theme)
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const apply = () => {
      document.documentElement.dataset.theme = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme
    }
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [theme])

  const bootstrap = useAuthStore((s) => s.bootstrap)
  useEffect(() => {
    void bootstrap()
  }, [bootstrap])

  return (
    <Routes>
      <Route path="/login" element={<AuthPage />} />
      <Route path="/shared/:token" element={<SharedPage />} />
      <Route path="/" element={<RequireAuth><ChatPage /></RequireAuth>} />
      <Route path="/c/:id" element={<RequireAuth><ChatPage /></RequireAuth>} />
      <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
      <Route path="/mcp" element={<RequireAuth><McpPage /></RequireAuth>} />
      <Route path="/knowledge" element={<RequireAuth><KnowledgePage /></RequireAuth>} />
      <Route path="/admin" element={<RequireAuth admin><AdminPage /></RequireAuth>} />
    </Routes>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
