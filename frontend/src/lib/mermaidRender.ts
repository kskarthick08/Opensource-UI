/**
 * Mermaid artifacts: the diagram source is untrusted, so it is rendered with `securityLevel: 'strict'` (Mermaid
 * sanitises labels and disables click handlers) and the resulting SVG is shown inside the same sandboxed,
 * network-blocked iframe as every other artifact. Mermaid is loaded on demand so it stays out of the main bundle.
 */
let counter = 0
let initialised = false

export async function renderMermaid(source: string): Promise<string> {
  const mermaid = (await import('mermaid')).default
  if (!initialised) {
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'default' })
    initialised = true
  }
  const id = `moa-mermaid-${(counter += 1)}`
  try {
    const { svg } = await mermaid.render(id, source)
    return svg
  } finally {
    // Mermaid leaves a scratch element behind when a diagram fails to parse
    document.getElementById(id)?.remove()
    document.getElementById(`d${id}`)?.remove()
  }
}

/** A short, display-safe message for a failed render. */
export function mermaidErrorMessage(e: unknown): string {
  const raw = e instanceof Error ? e.message : String(e)
  return raw.split('\n')[0].slice(0, 200) || 'The diagram could not be rendered.'
}
