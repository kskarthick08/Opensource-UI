import { create } from 'zustand'
import { api, type User } from '../lib/api'
import { abortAll } from '../lib/chatStream'
import { queryClient } from '../lib/queryClient'
import { getAccessToken, onTokenChange, refreshAccessToken, setAccessToken } from '../lib/token'

type Status = 'loading' | 'authed' | 'anon'

interface AuthState {
  status: Status
  user: User | null
  bootstrap: () => Promise<void>
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, displayName: string) => Promise<void>
  logout: () => Promise<void>
  setUser: (user: User) => void
}

function clearSession(): void {
  abortAll()
  queryClient.clear() // no data from the previous user may survive in the cache
}

export const useAuthStore = create<AuthState>((set, get) => ({
  status: 'loading',
  user: null,

  /** Restore the session from the httpOnly refresh cookie. The access token only ever lives in memory. */
  bootstrap: async () => {
    const token = await refreshAccessToken()
    if (!token) return set({ status: 'anon', user: null })
    try {
      set({ status: 'authed', user: await api.me() })
    } catch {
      setAccessToken(null)
      set({ status: 'anon', user: null })
    }
  },

  login: async (email, password) => {
    clearSession()
    const user = await api.login(email, password)
    set({ status: 'authed', user })
  },

  register: async (email, password, displayName) => {
    await api.register(email, password, displayName)
    await get().login(email, password)
  },

  logout: async () => {
    abortAll()
    await api.logout()
    clearSession()
    set({ status: 'anon', user: null })
  },

  setUser: (user) => set({ user }),
}))

// A failed refresh during a session (revoked, expired, reuse detected) ends it everywhere in this tab.
onTokenChange(() => {
  const { status } = useAuthStore.getState()
  if (status === 'authed' && getAccessToken() === null) {
    clearSession()
    useAuthStore.setState({ status: 'anon', user: null })
  }
})
