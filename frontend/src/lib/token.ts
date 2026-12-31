/** In-memory access token and single-flight refresh (doc 04, 4.5). The refresh token lives in an httpOnly cookie. */
let accessToken: string | null = null
let inflight: Promise<string | null> | null = null
const listeners = new Set<() => void>()

export function getAccessToken(): string | null {
  return accessToken
}

export function setAccessToken(token: string | null): void {
  accessToken = token
  listeners.forEach((l) => l())
}

export function onTokenChange(fn: () => void): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

async function doRefresh(): Promise<string | null> {
  try {
    const res = await fetch('/api/auth/refresh', { method: 'POST', credentials: 'same-origin' })
    if (!res.ok) return null
    return ((await res.json()) as { access_token: string }).access_token
  } catch {
    return null
  }
}

/** One in-flight refresh per tab. Across tabs, navigator.locks serialises it so rotation does not race. */
export function refreshAccessToken(): Promise<string | null> {
  if (!inflight) {
    const locked: Promise<string | null> = (async () => {
      if (typeof navigator !== 'undefined' && 'locks' in navigator) {
        return (await navigator.locks.request('moa-refresh', () => doRefresh())) as string | null
      }
      return doRefresh()
    })()
    inflight = locked
      .then((t) => {
        setAccessToken(t)
        return t
      })
      .finally(() => {
        inflight = null
      })
  }
  return inflight
}
