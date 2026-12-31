import { useEffect, useRef, useState } from 'react'
import { useShallow } from 'zustand/react/shallow'
import { useChatStore } from '../stores/chatStore'
import { useStreamStore } from '../stores/streamStore'
import { resolveActivePath } from '../stores/treeSelectors'
import { MessageView, type MessageActions } from './MessageView'
import { SparkleIcon } from './ReferenceIcons'

const STARTERS = [
  { title: 'Write something', prompt: 'Help me write a clear, polished message about ' },
  { title: 'Explore an idea', prompt: 'Help me think through this idea: ' },
  { title: 'Learn something', prompt: 'Explain this topic in a clear, step-by-step way: ' },
  { title: 'Work with a file', prompt: 'Summarize the key points in the file I attach.' },
]

export function MessageList({ actions, onPrompt }: { actions: MessageActions; onPrompt(prompt: string): void }) {
  const ids = useChatStore(useShallow((s) => resolveActivePath(s.tree)))
  const streamLen = useStreamStore((s) => Object.values(s.streams).reduce((n, x) => n + x.content.length, 0))
  const bottom = useRef<HTMLDivElement>(null)
  const [pinned, setPinned] = useState(true)

  // Pin to bottom only while the sentinel is visible, so a manual scroll up detaches.
  useEffect(() => {
    const el = bottom.current
    if (!el) return
    const io = new IntersectionObserver(([e]) => setPinned(e.isIntersecting), { rootMargin: '80px' })
    io.observe(el)
    return () => io.disconnect()
  }, [])

  useEffect(() => {
    if (pinned) bottom.current?.scrollIntoView({ block: 'end' })
  }, [ids.length, streamLen, pinned])

  return (
    <div className={`messages${ids.length === 0 ? ' messages-empty' : ''}`}>
      {ids.length === 0 ? (
        <section className="welcome" aria-label="Start a conversation">
          <div className="welcome-mark" aria-hidden="true"><SparkleIcon size={24} /></div>
          <h1>How can I help you today?</h1>
          <p>Ask a question, explore an idea, or attach a file to get started.</p>
          <div className="starter-grid">
            {STARTERS.map((starter) => (
              <button key={starter.title} type="button" onClick={() => onPrompt(starter.prompt)}>
                <strong>{starter.title}</strong>
                <span>{starter.prompt.replace(/[: ]+$/, '')}</span>
              </button>
            ))}
          </div>
        </section>
      ) : null}
      {ids.map((id) => (
        <MessageView key={id} id={id} actions={actions} />
      ))}
      <div ref={bottom} />
      {!pinned && (
        <button className="jump" onClick={() => bottom.current?.scrollIntoView({ block: 'end' })}>
          Jump to latest
        </button>
      )}
    </div>
  )
}
