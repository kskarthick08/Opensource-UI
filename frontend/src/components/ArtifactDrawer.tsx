import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { buildSrcdoc, canPreviewInFrame, FRAME_SANDBOX, parseFrameMessage } from '../lib/artifactFrame'
import { mermaidErrorMessage, renderMermaid } from '../lib/mermaidRender'
import { isTextArtifact, useArtifactStore } from '../stores/artifactStore'
import { downloadName } from './ArtifactCard'

/** Sandboxed preview. The frame has an opaque origin (no allow-same-origin) and a CSP that blocks all network access. */
function PreviewFrame({ type, content }: { type: string; content: string }) {
  const ref = useRef<HTMLIFrameElement>(null)
  const [height, setHeight] = useState(320)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setError(null)
    const onMessage = (e: MessageEvent) => {
      const msg = parseFrameMessage(e, ref.current?.contentWindow)
      if (!msg) return
      if (msg.kind === 'resize') setHeight(msg.height)
      else setError(msg.message)
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [content])

  return (
    <div className="artifact-preview">
      <iframe
        ref={ref}
        title="Artifact preview"
        sandbox={FRAME_SANDBOX}
        srcDoc={buildSrcdoc(type, content)}
        style={{ width: '100%', height, border: 0 }}
        referrerPolicy="no-referrer"
      />
      {error ? (
        <p role="alert" className="error">
          Script error: {error}
        </p>
      ) : null}
    </div>
  )
}

/** Renders Mermaid source to SVG (strict mode), then shows it in the same sandboxed frame as other previews. */
function MermaidPreview({ content }: { content: string }) {
  const [svg, setSvg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setSvg(null)
    setError(null)
    renderMermaid(content)
      .then((s) => !cancelled && setSvg(s))
      .catch((e: unknown) => !cancelled && setError(mermaidErrorMessage(e)))
    return () => {
      cancelled = true
    }
  }, [content])

  if (error) {
    return (
      <p role="alert" className="error">
        Could not render this diagram: {error}
      </p>
    )
  }
  if (svg === null) return <p className="muted">Rendering diagram…</p>
  return <PreviewFrame type="svg" content={svg} />
}

export function ArtifactDrawer() {
  const artifact = useArtifactStore((s) => s.open)
  const version = useArtifactStore((s) => s.version)
  const tab = useArtifactStore((s) => s.tab)
  const draft = useArtifactStore((s) => s.draft)
  const store = useArtifactStore.getState
  const qc = useQueryClient()
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const id = artifact?.id ?? ''
  const text = artifact ? isTextArtifact(artifact) : false

  // Metadata exists only once the message is persisted; while streaming we fall back to the inline content.
  const meta = useQuery({ queryKey: ['artifact', id], queryFn: () => api.artifact(id), enabled: !!artifact && text, retry: false })
  const latest = meta.data?.versions.at(-1)?.version ?? null
  const viewing = version ?? latest
  const body = useQuery({
    queryKey: ['artifact', id, viewing],
    queryFn: () => api.artifactVersion(id, viewing as number),
    enabled: !!artifact && text && viewing !== null,
    retry: false,
  })

  if (!artifact) return null

  const content = draft ?? body.data?.content ?? artifact.content ?? ''
  const editing = draft !== null
  const previewable = canPreviewInFrame(artifact.type) || artifact.type === 'mermaid'
  const isOld = latest !== null && viewing !== null && viewing !== latest

  const save = async () => {
    if (draft === null) return
    setSaving(true)
    setFailure(null)
    try {
      await api.addArtifactVersion(id, draft)
      await qc.invalidateQueries({ queryKey: ['artifact', id] })
      store().discardEdit()
      store().setVersion(null)
    } catch {
      setFailure('Could not save this version.')
    } finally {
      setSaving(false)
    }
  }

  const download = async () => {
    try {
      const blob = await api.downloadArtifact(id, viewing ?? undefined)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = downloadName(artifact.title)
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      setFailure('Could not download this file.')
    }
  }

  return (
    <aside className="artifact-drawer" aria-label="Artifact">
      <header>
        <strong title={artifact.title}>{artifact.title}</strong>
        <button onClick={() => store().close()} aria-label="Close artifact">
          ×
        </button>
      </header>

      {text ? (
        <div className="artifact-toolbar">
          <div role="tablist">
            {previewable ? (
              <button role="tab" aria-selected={tab === 'preview'} onClick={() => store().setTab('preview')}>
                Preview
              </button>
            ) : null}
            <button role="tab" aria-selected={tab === 'code' || !previewable} onClick={() => store().setTab('code')}>
              Code
            </button>
          </div>
          {meta.data && meta.data.versions.length > 1 ? (
            <select
              aria-label="Version"
              value={viewing ?? ''}
              onChange={(e) => store().setVersion(Number(e.target.value))}
            >
              {meta.data.versions.map((v) => (
                <option key={v.version} value={v.version}>
                  v{v.version} {v.source === 'user' ? '(edited)' : ''}
                </option>
              ))}
            </select>
          ) : null}
          {editing ? (
            <>
              <button disabled={saving || draft === body.data?.content} onClick={() => void save()}>
                {saving ? 'Saving…' : 'Save as new version'}
              </button>
              <button disabled={saving} onClick={() => store().discardEdit()}>
                Discard
              </button>
            </>
          ) : (
            <button disabled={!meta.data} title={meta.data ? undefined : 'Available once the reply has finished'} onClick={() => store().startEdit(content)}>
              Edit
            </button>
          )}
          <button onClick={() => void download()} disabled={!meta.data}>
            Download
          </button>
        </div>
      ) : (
        <div className="artifact-toolbar">
          <p className="muted">This is a file. Download it to open it.</p>
          <button onClick={() => void download()}>Download</button>
        </div>
      )}

      {isOld && !editing ? <p className="muted">You are viewing an older version. Editing starts from it.</p> : null}
      {failure ? (
        <p role="alert" className="error">
          {failure}
        </p>
      ) : null}

      <div className="artifact-body">
        {!text ? null : tab === 'preview' && previewable && !editing ? (
          artifact.type === 'mermaid' ? (
            <MermaidPreview content={content} />
          ) : (
            <PreviewFrame type={artifact.type} content={content} />
          )
        ) : editing ? (
          <textarea
            aria-label="Artifact source"
            value={draft ?? ''}
            spellCheck={false}
            onChange={(e) => store().setDraft(e.target.value)}
          />
        ) : (
          <>
            {artifact.type === 'react' ? (
              <p className="muted">React artifacts are shown as source: running them needs a bundled runtime.</p>
            ) : null}
            <pre>
              <code>{content}</code>
            </pre>
          </>
        )}
      </div>
    </aside>
  )
}
