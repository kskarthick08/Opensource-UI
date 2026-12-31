import DOMPurify from 'dompurify'
import { marked } from 'marked'

/** Render untrusted model output without executing HTML or loading remote media. */
export function formatAssistantMessage(text: string): DocumentFragment {
  const html = marked.parse(text, { async: false, gfm: true, breaks: true })
  const fragment = DOMPurify.sanitize(html, {
    RETURN_DOM_FRAGMENT: true,
    ALLOWED_TAGS: [
      'p', 'br', 'strong', 'em', 'del', 'blockquote', 'pre', 'code',
      'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'hr',
      'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a',
    ],
    ALLOWED_ATTR: ['href', 'title', 'start'],
    ALLOW_DATA_ATTR: false,
  })
  if (!fragment) {
    const fallback = document.createDocumentFragment()
    fallback.append(document.createTextNode(text))
    return fallback
  }
  for (const link of fragment.querySelectorAll('a')) {
    const href = link.getAttribute('href')
    try {
      if (!href) throw new Error('Missing URL')
      const url = new URL(href)
      if (url.protocol !== 'https:' && url.protocol !== 'http:') throw new Error('Unsupported URL')
      link.setAttribute('href', url.href)
      link.setAttribute('target', '_blank')
      link.setAttribute('rel', 'noopener noreferrer')
    } catch {
      link.removeAttribute('href')
    }
  }
  return fragment
}
