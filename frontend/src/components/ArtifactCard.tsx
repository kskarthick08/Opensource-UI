import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { isTextArtifact, useArtifactStore } from '../stores/artifactStore'
import type { ArtifactRef } from '../types/chat'

const PREVIEWABLE = new Set(['image/png', 'image/jpeg', 'image/gif'])

/** Only raster images are previewed inline (from a blob). Everything else is a download: nothing renders at our origin. */
export function canPreview(a: Pick<ArtifactRef, 'mime' | 'type'>): boolean {
  return a.type === 'image' && !!a.mime && PREVIEWABLE.has(a.mime)
}

/** A safe download name: no path separators or quotes. */
export function downloadName(title: string): string {
  const cleaned = title.replace(/[^A-Za-z0-9._ -]/g, '_').trim()
  return cleaned || 'artifact'
}

export function ArtifactCard({ artifact }: { artifact: ArtifactRef }) {
  const [src, setSrc] = useState<string | null>(null)
  const [error, setError] = useState(false)
  const preview = canPreview(artifact)

  useEffect(() => {
    if (!preview) return
    let url: string | null = null
    let cancelled = false
    api
      .downloadArtifact(artifact.id)
      .then((blob) => {
        if (cancelled) return
        url = URL.createObjectURL(blob)
        setSrc(url)
      })
      .catch(() => !cancelled && setError(true))
    return () => {
      cancelled = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [artifact.id, preview])

  const save = async () => {
    try {
      const blob = await api.downloadArtifact(artifact.id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = downloadName(artifact.title)
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch {
      setError(true)
    }
  }

  return (
    <figure className="artifact-card">
      {preview && src ? <img src={src} alt={artifact.title} /> : null}
      {preview && !src && !error ? <div className="muted">Loading…</div> : null}
      <figcaption>
        <span>{artifact.title}</span>
        {isTextArtifact(artifact) ? (
          <button onClick={() => useArtifactStore.getState().openArtifact(artifact)}>Open</button>
        ) : null}
        <button onClick={() => void save()}>Download</button>
        {error ? <span role="alert" className="error"> Could not load this file.</span> : null}
      </figcaption>
    </figure>
  )
}
