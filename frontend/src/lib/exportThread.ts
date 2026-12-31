import type { ServerMessage } from '../types/chat'

/** The messages from the root to `leafId`, following parent links. Falls back to the newest message. */
export function activePath(messages: ServerMessage[], leafId: string | null): ServerMessage[] {
  const byId = new Map(messages.map((m) => [m.id, m]))
  let cur = leafId ? byId.get(leafId) : undefined
  if (!cur) {
    cur = [...messages].sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1)
  }
  const path: ServerMessage[] = []
  const seen = new Set<string>()
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id)
    path.unshift(cur)
    cur = cur.parent_id ? byId.get(cur.parent_id) : undefined
  }
  return path.filter((m) => m.role === 'user' || m.role === 'assistant')
}

const ROLE_LABEL: Record<string, string> = { user: 'You', assistant: 'Assistant' }

export function toMarkdown(title: string, path: ServerMessage[]): string {
  const parts = [`# ${title || 'Conversation'}`, '']
  for (const m of path) {
    parts.push(`## ${ROLE_LABEL[m.role] ?? m.role}`, '', m.content.trim(), '')
    const cites = m.citations ?? []
    if (cites.length) {
      parts.push('Sources:', '')
      for (const c of cites) parts.push(`${c.n}. ${c.url ? `[${c.title}](${c.url})` : c.title}`)
      parts.push('')
    }
  }
  return parts.join('\n').trimEnd() + '\n'
}

export function toJson(title: string, path: ServerMessage[]): string {
  return JSON.stringify(
    {
      title,
      exported_at: new Date().toISOString(),
      messages: path.map((m) => ({
        role: m.role,
        content: m.content,
        model: m.model ?? null,
        created_at: m.created_at,
        citations: m.citations ?? [],
      })),
    },
    null,
    2,
  )
}

/** A safe file name: no path separators or characters Windows rejects. */
export function exportFileName(title: string, ext: 'md' | 'json'): string {
  const base = (title || 'conversation').replace(/[^A-Za-z0-9._ -]/g, '_').trim().slice(0, 80) || 'conversation'
  return `${base}.${ext}`
}

export function downloadText(name: string, text: string, mime: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: mime }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
