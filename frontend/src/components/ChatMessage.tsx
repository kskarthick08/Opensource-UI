import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { PrismLight as SyntaxHighlighter } from 'react-syntax-highlighter'
import python from 'react-syntax-highlighter/dist/esm/languages/prism/python'
import typescript from 'react-syntax-highlighter/dist/esm/languages/prism/typescript'
import javascript from 'react-syntax-highlighter/dist/esm/languages/prism/javascript'
import { oneLight } from 'react-syntax-highlighter/dist/esm/styles/prism'
import { Check, Copy, Pencil, RefreshCw, Sparkles, ThumbsDown, ThumbsUp } from 'lucide-react'
import type { ChatMessage as Message } from '../mocks/mockChats'

SyntaxHighlighter.registerLanguage('python', python)
SyntaxHighlighter.registerLanguage('typescript', typescript)
SyntaxHighlighter.registerLanguage('javascript', javascript)

function CopyButton({ text, code = false }: { text: string; code?: boolean }) {
  const [status, setStatus] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setStatus('Copied')
    } catch {
      setStatus('Copy failed')
    }
    window.setTimeout(() => setStatus(''), 2000)
  }
  const label = status || (code ? 'Copy code' : 'Copy response')
  return <button type="button" className="action-button" onClick={() => void copy()} title={label} aria-label={label}>
    {status === 'Copied' ? <Check size={16} /> : <Copy size={16} />}{code && <span>{label}</span>}
  </button>
}

export function ChatMessage({ message, streaming, lastAssistant, onEdit, onRegenerate }: {
  message: Message
  streaming: boolean
  lastAssistant: boolean
  onEdit: () => void
  onRegenerate: () => void
}) {
  const [rating, setRating] = useState<'good' | 'bad' | null>(null)
  if (message.role === 'user') {
    return <article className="message user-message">
      <div className="user-bubble">{message.content}</div>
      <button className="action-button edit-button" type="button" aria-label="Edit prompt" title="Edit prompt" disabled={streaming} onClick={onEdit}><Pencil size={15} /></button>
    </article>
  }

  return <article className="message assistant-message">
    <div className="sparkle-mark" aria-hidden="true"><Sparkles size={19} /></div>
    <div className="assistant-content">
      {message.content ? <div className="markdown">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
          code({ className, children, ...props }) {
            const language = /language-([\w-]+)/.exec(className ?? '')?.[1]
            if (!language) return <code className={className} {...props}>{children}</code>
            const text = String(children).replace(/\n$/, '')
            return <span className="code-block">
              <span className="code-header"><span>{language}</span><CopyButton text={text} code /></span>
              <SyntaxHighlighter language={language} style={oneLight} PreTag="span" customStyle={{ display: 'block', margin: 0, padding: '18px', background: 'transparent' }}>{text}</SyntaxHighlighter>
            </span>
          },
          pre({ children }) { return <div className="code-container">{children}</div> },
          table({ children }) { return <div className="table-scroll"><table>{children}</table></div> },
          a({ href, children }) { return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> },
        }}>{message.content}</ReactMarkdown>
      </div> : <div className="typing" role="status" aria-label="Generating response"><i /><i /><i /></div>}
      <div className="message-actions">
        <CopyButton text={message.content} />
        <button className={`action-button ${rating === 'good' ? 'selected' : ''}`} type="button" aria-label="Good response" aria-pressed={rating === 'good'} onClick={() => setRating(rating === 'good' ? null : 'good')}><ThumbsUp size={16} /></button>
        <button className={`action-button ${rating === 'bad' ? 'selected' : ''}`} type="button" aria-label="Bad response" aria-pressed={rating === 'bad'} onClick={() => setRating(rating === 'bad' ? null : 'bad')}><ThumbsDown size={16} /></button>
        {lastAssistant && <button className="action-button" type="button" aria-label="Regenerate response" title="Regenerate response" disabled={streaming} onClick={onRegenerate}><RefreshCw size={16} /></button>}
      </div>
    </div>
  </article>
}
