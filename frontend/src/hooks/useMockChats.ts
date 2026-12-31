import { useCallback, useEffect, useRef, useState } from 'react'
import { mockChats, mockReply, type Chat, type ChatMessage } from '../mocks/mockChats'

export const USE_MOCK_DATA = true

const copySamples = (): Chat[] => structuredClone(mockChats)
const newId = () => crypto.randomUUID()

/** Session-only preview state. Replace this hook with an API-backed implementation when available. */
export function useMockChats() {
  const [chats, setChats] = useState<Chat[]>(copySamples)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [streaming, setStreaming] = useState(false)
  const timer = useRef<number | null>(null)
  const generation = useRef(0)
  const pending = useRef<{ chatId: string; messageId: string } | null>(null)

  const stop = useCallback(() => {
    generation.current += 1
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = null
    const stopped = pending.current
    pending.current = null
    if (stopped) {
      setChats(previous => previous.map(chat => chat.id !== stopped.chatId ? chat : {
        ...chat,
        messages: chat.messages.map(message => message.id === stopped.messageId && !message.content
          ? { ...message, content: 'Response stopped.' }
          : message),
      }))
    }
    setStreaming(false)
  }, [])

  useEffect(() => () => {
    generation.current += 1
    if (timer.current !== null) window.clearTimeout(timer.current)
  }, [])

  const selectChat = (id: string | null) => {
    stop()
    setActiveId(id)
  }

  const streamReply = (chatId: string, assistantId: string, prompt: string) => {
    const reply = mockReply(prompt)
    const current = ++generation.current
    pending.current = { chatId, messageId: assistantId }
    const lines = reply.split('\n')
    const chunks: string[] = []
    let block: string[] = []
    let inCode = false
    for (const line of lines) {
      if (/^\s*```/.test(line)) inCode = !inCode
      if (!line.trim() && !inCode && block.length) {
        chunks.push(block.join('\n'))
        block = []
      } else {
        block.push(line)
      }
    }
    if (block.length) chunks.push(block.join('\n'))
    let position = 0
    setStreaming(true)
    const tick = () => {
      if (current !== generation.current) return
      position += 1
      const content = chunks.slice(0, position).join('\n\n')
      setChats(previous => previous.map(chat => chat.id !== chatId ? chat : {
        ...chat,
        messages: chat.messages.map(message => message.id === assistantId ? { ...message, content } : message),
      }))
      if (position < chunks.length) timer.current = window.setTimeout(tick, 400)
      else {
        timer.current = null
        pending.current = null
        setStreaming(false)
      }
    }
    timer.current = window.setTimeout(tick, 250)
  }

  const send = (raw: string, editId?: string) => {
    const prompt = raw.trim()
    if (!prompt || streaming) return
    const chatId = activeId ?? newId()
    const user: ChatMessage = { id: newId(), role: 'user', content: prompt }
    const assistant: ChatMessage = { id: newId(), role: 'assistant', content: '' }
    setChats(previous => {
      const existing = previous.find(chat => chat.id === chatId)
      const editIndex = existing?.messages.findIndex(message => message.id === editId) ?? -1
      const prior = editIndex >= 0 ? existing!.messages.slice(0, editIndex) : existing?.messages ?? []
      const updated: Chat = {
        id: chatId,
        title: existing?.title ?? (prompt.length > 40 ? `${prompt.slice(0, 40)}…` : prompt),
        pinned: existing?.pinned ?? false,
        updatedAt: Date.now(),
        messages: [...prior, user, assistant],
      }
      return [updated, ...previous.filter(chat => chat.id !== chatId)]
    })
    setActiveId(chatId)
    streamReply(chatId, assistant.id, prompt)
  }

  const regenerate = () => {
    if (streaming || !activeId) return
    const chat = chats.find(item => item.id === activeId)
    if (!chat) return
    const lastUser = [...chat.messages].reverse().find(message => message.role === 'user')
    if (lastUser) send(lastUser.content, lastUser.id)
  }

  const rename = (id: string, title: string) => {
    const trimmed = title.trim()
    if (trimmed) setChats(previous => previous.map(chat => chat.id === id ? { ...chat, title: trimmed } : chat))
  }

  const togglePin = (id: string) => {
    setChats(previous => previous.map(chat => chat.id === id ? { ...chat, pinned: !chat.pinned } : chat))
  }

  const remove = (id: string) => {
    if (activeId === id) selectChat(null)
    setChats(previous => previous.filter(chat => chat.id !== id))
  }

  const reset = () => {
    stop()
    setChats(copySamples())
    setActiveId(null)
  }

  return { chats, activeId, activeChat: chats.find(chat => chat.id === activeId) ?? null, streaming, selectChat, send, stop, regenerate, rename, togglePin, remove, reset }
}
