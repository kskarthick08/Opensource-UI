/** Split markdown into top-level blocks on blank lines, ignoring blank lines inside fenced code (doc 04, 4.4). */
export function splitBlocks(src: string): string[] {
  const blocks: string[] = []
  let cur: string[] = []
  let fence: string | null = null
  for (const line of src.split('\n')) {
    const m = /^\s*(`{3,}|~{3,})/.exec(line)
    if (m) {
      if (fence === null) fence = m[1][0]
      else if (m[1][0] === fence) fence = null
    }
    if (fence === null && line.trim() === '' && cur.length) {
      blocks.push(cur.join('\n'))
      cur = []
    } else if (fence !== null || line.trim() !== '') {
      cur.push(line)
    }
  }
  if (cur.length) blocks.push(cur.join('\n'))
  return blocks
}

/** True when the block ends inside an unclosed code fence (render as plain text, skip highlighting). */
export function hasOpenFence(block: string): boolean {
  let fence: string | null = null
  for (const line of block.split('\n')) {
    const m = /^\s*(`{3,}|~{3,})/.exec(line)
    if (!m) continue
    if (fence === null) fence = m[1][0]
    else if (m[1][0] === fence) fence = null
  }
  return fence !== null
}

const CODE = /(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`)/

/** Turn [n] into a #cite-n link, only for registered citations and never inside code. */
export function linkCitations(src: string, valid: Set<number>): string {
  if (valid.size === 0) return src
  return src
    .split(CODE)
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part.replace(/\[(\d+)\](?!\()/g, (m, d: string) => (valid.has(Number(d)) ? `[${d}](#cite-${d})` : m)),
    )
    .join('')
}
