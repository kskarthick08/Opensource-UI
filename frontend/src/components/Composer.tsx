import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api } from '../lib/api'
import {
  hasPendingUpload,
  readyUploadIds,
  validateAttachment,
  type PendingAttachment,
} from '../lib/attachments'
import { useMcpStore } from '../stores/mcpStore'
import { activeToolNames, useUiStore, type ComposerTools } from '../stores/uiStore'
import { MicIcon, PlusIcon, SendIcon } from './ReferenceIcons'

const PILLS: Array<{ key: keyof ComposerTools; label: string }> = [
  { key: 'webSearch', label: 'Web search' },
  { key: 'deepResearch', label: 'Deep research' },
  { key: 'sandbox', label: 'Code execution' },
  { key: 'mcpTools', label: 'MCP tools' },
]

const ENABLED_PILLS = new Set<keyof ComposerTools>(['webSearch', 'deepResearch', 'sandbox', 'mcpTools'])

type MicState = 'idle' | 'recording' | 'transcribing'

export function Composer({
  busy,
  onSend,
  onStop,
  prompt,
  onPromptConsumed,
}: {
  busy: boolean
  onSend(content: string, tools: string[], attachments: Array<{ upload_id: string }>): void
  onStop(): void
  prompt?: string | null
  onPromptConsumed?(): void
}) {
  const [text, setText] = useState('')
  const [files, setFiles] = useState<PendingAttachment[]>([])
  const [notice, setNotice] = useState<string | null>(null)
  const [mic, setMic] = useState<MicState>('idle')
  const recorder = useRef<MediaRecorder | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const tools = useUiStore((s) => s.composerTools)
  const toggleTool = useUiStore((s) => s.toggleTool)
  const temporary = useUiStore((s) => s.temporaryChat)
  const setTemporary = useUiStore((s) => s.setTemporaryChat)
  const selected = useUiStore((s) => s.selectedCollections)
  const toggleCollection = useUiStore((s) => s.toggleCollection)
  const { data: collections } = useQuery({ queryKey: ['collections'], queryFn: api.collections })
  const items = collections?.items ?? []
  const { data: mcp } = useQuery({ queryKey: ['mcp-servers'], queryFn: api.mcpServers })
  const mcpServers = (mcp?.items ?? []).filter((s) => s.is_enabled && s.preference.is_enabled)
  const excluded = useMcpStore((s) => s.excluded)
  const toggleMcp = useMcpStore((s) => s.toggle)
  const uploading = hasPendingUpload(files)
  const activeTools = activeToolNames(tools).length
  const activeMcpServers = mcpServers.filter((s) => !excluded.includes(s.name)).length
  const canSend = (!!text.trim() || files.some((f) => f.status === 'ready')) && !uploading && mic === 'idle'

  useEffect(() => {
    if (prompt === undefined || prompt === null) return
    setText(prompt)
    onPromptConsumed?.()
    document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
  }, [prompt, onPromptConsumed])

  const submit = () => {
    const content = text.trim()
    if ((!content && readyUploadIds(files).length === 0) || busy || uploading) return
    const attachments = readyUploadIds(files)
    setText('')
    setFiles([])
    setNotice(null)
    onSend(content, activeToolNames(tools), attachments)
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    } else if (e.key === 'Escape' && busy) {
      onStop()
    }
  }

  const addFiles = (list: FileList | null) => {
    if (!list) return
    setNotice(null)
    let count = files.length
    for (const file of Array.from(list)) {
      const problem = validateAttachment(file, count)
      if (problem) {
        setNotice(problem)
        continue
      }
      count += 1
      const key = `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`
      setFiles((cur) => [...cur, { key, name: file.name, status: 'uploading' }])
      api
        .uploadAttachment(file)
        .then((r) =>
          setFiles((cur) => cur.map((f) => (f.key === key ? { ...f, status: 'ready', uploadId: r.upload_id, kind: r.kind } : f))),
        )
        .catch((e: unknown) =>
          setFiles((cur) =>
            cur.map((f) =>
              f.key === key ? { ...f, status: 'error', error: e instanceof Error ? e.message : 'Upload failed' } : f,
            ),
          ),
        )
    }
    if (fileInput.current) fileInput.current.value = ''
  }

  const removeFile = (f: PendingAttachment) => {
    setFiles((cur) => cur.filter((x) => x.key !== f.key))
    if (f.uploadId) void api.deleteUpload(f.uploadId).catch(() => undefined)
  }

  const toggleMic = async () => {
    if (mic === 'recording') {
      recorder.current?.stop()
      return
    }
    if (mic !== 'idle') return
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setNotice('Voice input is not supported in this browser.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream)
      const chunks: Blob[] = []
      rec.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data)
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        setMic('transcribing')
        api
          .transcribe(new Blob(chunks, { type: rec.mimeType || 'audio/webm' }))
          .then((r) => r.text && setText((cur) => (cur ? `${cur} ${r.text}` : r.text)))
          .catch(() => setNotice('Could not transcribe that recording. Try again.'))
          .finally(() => setMic('idle'))
      }
      recorder.current = rec
      rec.start()
      setMic('recording')
      setNotice(null)
    } catch {
      setNotice('Microphone access was denied.')
    }
  }

  return (
    <div className="composer">
      <input
        ref={fileInput}
        type="file"
        multiple
        hidden
        onChange={(e) => addFiles(e.target.files)}
        aria-label="Attach files"
      />

      {files.length > 0 ? (
        <ul className="attachment-chips" aria-label="Attachments">
          {files.map((f) => (
            <li key={f.key} className={`chip ${f.status}`}>
              <span title={f.error ?? f.name}>{f.name}</span>
              {f.status === 'uploading' ? <span className="muted"> uploading…</span> : null}
              {f.status === 'error' ? <span className="error"> failed</span> : null}
              <button type="button" onClick={() => removeFile(f)} aria-label={`Remove ${f.name}`}>
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {notice ? (
        <p role="alert" className="error composer-notice">
          {notice}
        </p>
      ) : null}

      <div className="input-row">
        <button
          type="button"
          className="composer-icon-button"
          onClick={() => fileInput.current?.click()}
          aria-label="Attach files"
          title="Attach files"
        >
          <PlusIcon size={20} />
        </button>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          placeholder="Ask me anything…"
          aria-label="Message MOA Chat"
          rows={1}
        />
        <button
          type="button"
          className={`composer-icon-button mic-button${mic === 'recording' ? ' recording' : ''}`}
          onClick={() => void toggleMic()}
          disabled={mic === 'transcribing'}
          aria-pressed={mic === 'recording'}
          aria-label={mic === 'recording' ? 'Stop recording' : mic === 'transcribing' ? 'Transcribing' : 'Dictate'}
          title={mic === 'recording' ? 'Stop recording' : mic === 'transcribing' ? 'Transcribing…' : 'Dictate'}
        >
          {mic === 'recording' ? '■' : mic === 'transcribing' ? '…' : <MicIcon size={19} />}
        </button>
        {busy ? (
          <button type="button" className="send-button stop-button" onClick={onStop} aria-label="Stop generating">
            ■
          </button>
        ) : (
          <button
            type="button"
            className="send-button"
            onClick={submit}
            disabled={!canSend}
            aria-label="Send message"
            title="Send message"
          >
            <SendIcon size={19} />
          </button>
        )}
      </div>

      <div className="composer-footer">
        <div className="quick-tools" aria-label="Quick capabilities">
          {PILLS.filter((p) => p.key !== 'mcpTools').map((p) => (
            <button
              key={p.key}
              type="button"
              className={`quick-tool${tools[p.key] ? ' is-active' : ''}`}
              aria-pressed={tools[p.key]}
              onClick={() => toggleTool(p.key)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <details className="tools-menu">
          <summary className={`pill${activeTools || selected.length ? ' on' : ''}`}>
            <span aria-hidden="true">✦</span>
            Tools
            {activeTools + selected.length > 0 ? <span className="tool-count">{activeTools + selected.length}</span> : null}
          </summary>
          <div className="tools-panel">
            <strong>Capabilities</strong>
            {PILLS.map((p) => (
              <label className="tool-option" key={p.key} title={ENABLED_PILLS.has(p.key) ? undefined : 'Available in a later release'}>
                <input
                  type="checkbox"
                  checked={tools[p.key]}
                  disabled={!ENABLED_PILLS.has(p.key)}
                  onChange={() => toggleTool(p.key)}
                />
                <span>{p.label}</span>
              </label>
            ))}

            {items.length > 0 ? (
              <>
                <strong>Knowledge collections</strong>
                {items.map((c) => (
                  <label className="tool-option" key={c.id}>
                    <input type="checkbox" checked={selected.includes(c.id)} onChange={() => toggleCollection(c.id)} />
                    <span>{c.name}</span>
                    <small>{c.document_count ?? 0} docs</small>
                  </label>
                ))}
              </>
            ) : null}

            {tools.mcpTools && mcpServers.length > 0 ? (
              <>
                <strong>MCP servers <small>{activeMcpServers}/{mcpServers.length} enabled for this chat</small></strong>
                {mcpServers.map((s) => (
                  <label className="tool-option" key={s.id}>
                    <input type="checkbox" checked={!excluded.includes(s.name)} onChange={() => toggleMcp(s.name)} />
                    <span>{s.display_name}</span>
                  </label>
                ))}
              </>
            ) : null}

            <label className="tool-option temporary-option">
              <input type="checkbox" checked={temporary} onChange={(e) => setTemporary(e.target.checked)} />
              <span>Temporary chat</span>
            </label>
          </div>
        </details>

        <span className="composer-hint">Enter to send · Shift+Enter for a new line</span>
      </div>
    </div>
  )
}
