import type { RefObject } from 'react'
import type { Chat } from '../mocks/mockChats'
import { ChatMessage } from './ChatMessage'

export function Conversation({ chat, streaming, endRef, onEdit, onRegenerate }: {
  chat: Chat
  streaming: boolean
  endRef: RefObject<HTMLDivElement | null>
  onEdit: (id: string, content: string) => void
  onRegenerate: () => void
}) {
  const assistants = chat.messages.filter(message => message.role === 'assistant')
  const lastAssistant = assistants[assistants.length - 1]?.id
  return <section className="conversation content-width" aria-label="Conversation">
    {chat.messages.map(message => <ChatMessage key={message.id} message={message} lastAssistant={message.id === lastAssistant} streaming={streaming}
      onEdit={() => onEdit(message.id, message.content)} onRegenerate={onRegenerate} />)}
    <div ref={endRef} />
  </section>
}
