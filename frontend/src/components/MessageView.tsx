import { memo, useState } from 'react'
import { api, persistActiveLeaf } from '../lib/api'
import { resumeRun } from '../lib/chatStream'
import { useChatStore } from '../stores/chatStore'
import { useStreamStore } from '../stores/streamStore'
import { siblingInfo } from '../stores/treeSelectors'
import { ROOT, type AgentStep, type McpToolCall } from '../types/chat'
import { ArtifactCard } from './ArtifactCard'
import { Markdown } from './Markdown'
import { ReadAloud } from './ReadAloud'

function Timeline({ steps }: { steps: AgentStep[] }) {
  if (!steps.length) return null
  const running = steps.some((s) => s.status === 'running')
  return (
    <details className="timeline" open={running}>
      <summary>{running ? 'Working…' : 'Worked'}</summary>
      <ul>
        {steps.map((s) => (
          <li key={s.id} data-status={s.status}>
            {s.label}
          </li>
        ))}
      </ul>
    </details>
  )
}

function ToolChips({ calls }: { calls: McpToolCall[] }) {
  if (!calls.length) return null
  return (
    <div className="chips">
      {calls.map((c) => (
        <span key={c.id} className={`chip chip-${c.status}`} title={c.summary}>
          {c.server} → {c.tool}
          {c.status === 'running' ? ' …' : c.status === 'ok' ? ' ✓' : ' ✕'}
          {c.duration_ms != null ? ` ${c.duration_ms}ms` : ''}
        </span>
      ))}
    </div>
  )
}

function ApprovalCard({ id, prompt, args }: { id: string; prompt: string; args?: unknown }) {
  const [busy, setBusy] = useState(false)
  const answer = (value: 'allow' | 'deny') => {
    setBusy(true)
    void resumeRun(id, value)
  }
  return (
    <div className="approval" role="alertdialog" aria-label="Tool approval">
      <p>{prompt}</p>
      {args ? <pre>{JSON.stringify(args, null, 2)}</pre> : null}
      <button disabled={busy} onClick={() => answer('allow')}>
        Allow
      </button>
      <button disabled={busy} onClick={() => answer('deny')}>
        Deny
      </button>
    </div>
  )
}

function Navigator({ id }: { id: string }) {
  const info = useChatStore((s) => (s.tree?.nodes[id] ? siblingInfo(s.tree, id) : null))
  if (!info || info.count < 2) return null
  const go = (target?: string) => {
    const { tree, selectSibling } = useChatStore.getState()
    if (!tree || !target) return
    selectSibling(tree.nodes[id].parentId ?? ROOT, target)
    persistActiveLeaf(tree.threadId, useChatStore.getState().tree?.activeLeafId ?? null)
  }
  return (
    <span className="nav">
      <button disabled={!info.prevId} onClick={() => go(info.prevId)} aria-label="Previous version">
        ‹
      </button>
      {info.index}/{info.count}
      <button disabled={!info.nextId} onClick={() => go(info.nextId)} aria-label="Next version">
        ›
      </button>
    </span>
  )
}

export interface MessageActions {
  onRegenerate(userMessageId: string): void
  onEdit(messageId: string, content: string): void
  onStop(messageId: string): void
}

export const MessageView = memo(function MessageView({ id, actions }: { id: string; actions: MessageActions }) {
  const node = useChatStore((s) => s.tree?.nodes[id])
  const live = useStreamStore((s) => s.streams[id])
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  if (!node) return null

  const streaming = !!live && live.phase !== 'done' && live.phase !== 'error' && live.phase !== 'aborted'
  const content = live ? live.content : node.content
  const thinking = live ? live.thinking : node.thinking
  const steps = live ? Object.values(live.agentSteps) : node.agentSteps
  const calls = live ? Object.values(live.mcpCalls) : node.mcpToolCalls
  const cites = (live ? live.citations : node.citations).map((c) => c.n)
  const artifacts = live ? live.artifacts : node.artifacts
  const error = live?.error

  if (node.role === 'user') {
    return (
      <div className="msg user">
        {editing ? (
          <>
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} />
            <button
              onClick={() => {
                setEditing(false)
                if (draft.trim()) actions.onEdit(id, draft)
              }}
            >
              Send
            </button>
            <button onClick={() => setEditing(false)}>Cancel</button>
          </>
        ) : (
          <>
            <div className="bubble">{node.content}</div>
            <button
              className="link"
              onClick={() => {
                setDraft(node.content)
                setEditing(true)
              }}
            >
              Edit
            </button>
          </>
        )}
        <Navigator id={id} />
      </div>
    )
  }

  return (
    <div className="msg assistant" data-status={node.status}>
      <Timeline steps={steps} />
      <ToolChips calls={calls} />
      {thinking ? (
        <details className="thinking">
          <summary>Thinking</summary>
          <pre>{thinking}</pre>
        </details>
      ) : null}
      <Markdown text={content} citations={cites} />
      {artifacts.length ? (
        <div className="artifacts">
          {artifacts.map((a) => (
            <ArtifactCard key={a.id} artifact={a} />
          ))}
        </div>
      ) : null}
      {live?.phase === 'interrupted' && live.interrupt ? (
        <ApprovalCard
          id={id}
          prompt={String((live.interrupt as { prompt?: string }).prompt ?? 'Allow this tool call?')}
          args={(live.interrupt as { args?: unknown }).args}
        />
      ) : null}
      {error ? (
        <div className="error">
          {error.message}
          {error.retryable && node.parentId ? (
            <button onClick={() => actions.onRegenerate(node.parentId as string)}>Retry</button>
          ) : null}
        </div>
      ) : null}
      {node.status === 'aborted' || live?.phase === 'aborted' ? <span className="badge">Stopped</span> : null}
      <div className="row">
        {streaming ? (
          <button onClick={() => actions.onStop(id)}>Stop</button>
        ) : node.parentId ? (
          <>
            <button
              onClick={() => actions.onRegenerate(node.parentId as string)}
              aria-label="Regenerate"
            >
              Regenerate
            </button>
            <button onClick={() => void api.feedback(id, node.feedback === 1 ? 0 : 1)} aria-label="Good response">
              👍
            </button>
            <button onClick={() => void api.feedback(id, node.feedback === -1 ? 0 : -1)} aria-label="Bad response">
              👎
            </button>
            {node.status === 'complete' && content.trim() && !node.optimistic ? <ReadAloud messageId={id} /> : null}
          </>
        ) : null}
        <Navigator id={id} />
      </div>
    </div>
  )
})
