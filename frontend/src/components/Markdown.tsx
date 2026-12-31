import { memo, useMemo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { hasOpenFence, linkCitations, splitBlocks } from '../lib/markdown'

const remarkPlugins = [remarkGfm] // module-level so the array identity is stable

const components: Components = {
  a({ href, children }) {
    if (href?.startsWith('#cite-')) {
      const n = href.slice('#cite-'.length)
      return (
        <a className="cite" href={href} data-cite={n} title={`Source ${n}`}>
          {n}
        </a>
      )
    }
    return (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    )
  },
}

const Block = memo(function Block({ text }: { text: string }) {
  if (hasOpenFence(text)) return <pre className="open-fence">{text}</pre> // no highlighting until it closes
  return (
    <ReactMarkdown remarkPlugins={remarkPlugins} components={components}>
      {text}
    </ReactMarkdown>
  )
})

export const Markdown = memo(function Markdown({ text, citations }: { text: string; citations?: number[] }) {
  const blocks = useMemo(() => {
    const valid = new Set(citations ?? [])
    return splitBlocks(text).map((b) => linkCitations(b, valid))
  }, [text, citations])
  return (
    <div className="markdown">
      {blocks.map((b, i) => (
        <Block key={i} text={b} />
      ))}
    </div>
  )
})
