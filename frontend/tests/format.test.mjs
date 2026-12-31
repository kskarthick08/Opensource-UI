import { test } from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/',
})
globalThis.window = dom.window
globalThis.document = dom.window.document

const { formatAssistantMessage } = await import('../src/features/chat/format.ts')

function render(text) {
  const container = document.createElement('div')
  container.append(formatAssistantMessage(text))
  return container
}

test('renders common Markdown structures', () => {
  const container = render('# Heading\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n```js\nconst x = 1\n```')
  assert.equal(container.querySelector('h1')?.textContent, 'Heading')
  assert.equal(container.querySelectorAll('li').length, 2)
  assert.equal(container.querySelector('table td')?.textContent, '1')
  assert.match(container.querySelector('pre code')?.textContent ?? '', /const x = 1/)
})

test('removes scripts, event handlers and remote media', () => {
  const container = render('<script>alert(1)</script><img src="https://example.com/a" onerror="alert(2)"><p onclick="alert(3)">Safe</p><iframe src="https://example.com"></iframe>')
  assert.equal(container.querySelector('script, img, iframe, [onclick], [onerror]'), null)
  assert.match(container.textContent, /Safe/)
})

test('allows only HTTP(S) links and protects new windows', () => {
  const container = render('[safe](https://example.com/path) [bad](javascript:alert%281%29) [mail](mailto:test@example.com)')
  const links = [...container.querySelectorAll('a')]
  const safe = links.find((link) => link.textContent === 'safe')
  assert.equal(safe?.getAttribute('href'), 'https://example.com/path')
  assert.equal(safe?.getAttribute('target'), '_blank')
  assert.equal(safe?.getAttribute('rel'), 'noopener noreferrer')
  for (const link of links.filter((item) => item.textContent !== 'safe')) {
    assert.equal(link.hasAttribute('href'), false)
  }
})
