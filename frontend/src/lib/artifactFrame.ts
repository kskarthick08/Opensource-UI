/**
 * Sandboxed artifact rendering (doc 04, 4.6). Artifact code is untrusted: it runs in an iframe with
 * `sandbox="allow-scripts"` and NEVER `allow-same-origin`, so it gets an opaque origin and cannot read the app's
 * cookies, localStorage or tokens, or call /api as the user. A CSP inside the document also blocks all network access.
 */

/** The only sandbox flags an artifact frame may carry. `allow-same-origin` must never appear here. */
export const FRAME_SANDBOX = 'allow-scripts'

export const FRAME_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:"

/** Types that can be previewed in the frame. Everything else is shown as code. */
export const FRAMEABLE = new Set(['html', 'svg', 'markdown'])

export function canPreviewInFrame(type: string): boolean {
  return FRAMEABLE.has(type)
}

// Written with \x escapes on purpose: literal entity text in source is easy to corrupt and would silently disable escaping.
const HTML_ESCAPES: Record<string, string> = {
  '\x26': '\x26amp;',
  '\x3c': '\x26lt;',
  '\x3e': '\x26gt;',
  '\x22': '\x26quot;',
}

export function escapeHtml(s: string): string {
  return s.replace(/[\x26\x3c\x3e\x22]/g, (c) => HTML_ESCAPES[c])
}

/** Reports the content height to the parent so the frame can size itself. Only posts a number, never reads the parent. */
const RESIZE_SCRIPT = `<script>(function(){function r(){parent.postMessage({moaArtifact:'resize',height:document.documentElement.scrollHeight},'*')}addEventListener('load',r);new ResizeObserver(r).observe(document.documentElement)})()</script>`

const ERROR_SCRIPT = `<script>addEventListener('error',function(e){parent.postMessage({moaArtifact:'error',message:String(e.message||'error')},'*')})</script>`

const CSP_TAG = `<meta http-equiv="Content-Security-Policy" content="${FRAME_CSP}">`

/** Build the complete document for the frame. The CSP meta is always first so nothing before it can run. */
export function buildSrcdoc(type: string, content: string): string {
  if (type === 'svg') {
    return `<!doctype html><html><head>${CSP_TAG}<meta charset="utf-8"></head><body style="margin:0">${content}${ERROR_SCRIPT}${RESIZE_SCRIPT}</body></html>`
  }
  if (type === 'markdown') {
    return `<!doctype html><html><head>${CSP_TAG}<meta charset="utf-8"></head><body style="font:14px system-ui;padding:12px"><pre style="white-space:pre-wrap">${escapeHtml(content)}</pre>${RESIZE_SCRIPT}</body></html>`
  }
  // html: keep the author's document but force our CSP in front of it
  const doc = /<html[\s>]/i.test(content) ? content : `<!doctype html><html><head><meta charset="utf-8"></head><body>${content}</body></html>`
  const withHead = /<head[\s>]/i.test(doc) ? doc.replace(/<head([^>]*)>/i, `<head$1>${CSP_TAG}`) : doc.replace(/<html([^>]*)>/i, `<html$1><head>${CSP_TAG}</head>`)
  const scripts = ERROR_SCRIPT + RESIZE_SCRIPT
  return /<\/body>/i.test(withHead) ? withHead.replace(/<\/body>/i, `${scripts}</body>`) : withHead + scripts
}

export type FrameMessage = { kind: 'resize'; height: number } | { kind: 'error'; message: string }

/** Accept a message only from our own frame, and only the two shapes we emit. Anything else is ignored. */
export function parseFrameMessage(
  event: { source: unknown; data: unknown },
  frameWindow: unknown,
): FrameMessage | null {
  if (!frameWindow || event.source !== frameWindow) return null
  const d = event.data as { moaArtifact?: string; height?: unknown; message?: unknown } | null
  if (!d || typeof d !== 'object') return null
  if (d.moaArtifact === 'resize' && typeof d.height === 'number' && Number.isFinite(d.height)) {
    return { kind: 'resize', height: Math.max(80, Math.min(4000, Math.round(d.height))) }
  }
  if (d.moaArtifact === 'error' && typeof d.message === 'string') {
    return { kind: 'error', message: d.message.slice(0, 500) }
  }
  return null
}
