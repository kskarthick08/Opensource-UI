import template from './tools.html?raw'
import { API_PATHS } from '../../config/api'
import { UI } from '../../config/constants'
import { request } from '../../services/api'
import { USE_MOCK_DATA } from '../../mocks/mockService'
import './tools.css'

interface DocumentItem { id: string; title: string }
interface MemoryData {
  enabled: boolean
  auto_extract: boolean
  auto_extract_available: boolean
  memories: { key: string; value: string }[]
}

export function mountChatTools(container: HTMLElement, authenticated: boolean, signal: AbortSignal): void {
  container.innerHTML = template
  const get = <T extends Element>(selector: string): T => {
    const element = container.querySelector<T>(selector)
    if (!element) throw new Error(`Missing chat tool element: ${selector}`)
    return element
  }
  const documents = get<HTMLDetailsElement>('[data-documents]')
  const memory = get<HTMLDetailsElement>('[data-memory]')
  if (USE_MOCK_DATA) {
    const documentNotice = documents.querySelector('p')
    const memoryNotice = memory.querySelector('p')
    const extractionNotice = memory.querySelector<HTMLElement>('[data-extraction-warning]')
    if (documentNotice) documentNotice.textContent = 'Preview documents stay in this browser session and reset on reload. They are not indexed or sent to a provider.'
    if (memoryNotice) memoryNotice.textContent = 'Preview memories stay in this browser session and reset on reload. They are not sent to a provider.'
    if (extractionNotice) extractionNotice.textContent = 'Automatic extraction is simulated and does not extract preferences.'
  }
  const documentForm = get<HTMLFormElement>('[data-document-form]')
  const documentFile = documentForm.elements.namedItem('file') as HTMLInputElement
  const memoryForm = get<HTMLFormElement>('[data-memory-form]')
  const title = documentForm.elements.namedItem('title') as HTMLInputElement
  const content = documentForm.elements.namedItem('content') as HTMLTextAreaElement
  const key = memoryForm.elements.namedItem('key') as HTMLInputElement
  const value = memoryForm.elements.namedItem('value') as HTMLInputElement
  const documentError = get<HTMLElement>('[data-document-error]')
  const memoryError = get<HTMLElement>('[data-memory-error]')
  let memoryData: MemoryData | null = null
  let documentBusy = false
  let memoryBusy = false
  let documentReadVersion = 0

  title.maxLength = UI.maxDocumentTitleLength
  content.maxLength = UI.maxDocumentTextLength
  value.maxLength = UI.maxMemoryValueLength

  function message(target: HTMLElement, text: string): void {
    target.textContent = text
    target.hidden = !text
  }

  async function run(kind: 'document' | 'memory', operation: () => Promise<void>, fallback: string): Promise<void> {
    if (!authenticated || (kind === 'document' ? documentBusy : memoryBusy)) return
    const panel = kind === 'document' ? documents : memory
    const target = kind === 'document' ? documentError : memoryError
    if (kind === 'document') documentBusy = true
    else memoryBusy = true
    message(target, '')
    panel.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLTextAreaElement>('button, input, textarea').forEach((element) => { element.disabled = true })
    try { await operation() }
    catch { if (!signal.aborted) message(target, fallback) }
    finally {
      if (kind === 'document') documentBusy = false
      else memoryBusy = false
      if (!signal.aborted) panel.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLTextAreaElement>('button, input, textarea').forEach((element) => { element.disabled = false })
    }
  }

  async function loadDocuments(): Promise<void> {
    const data = await request<{ documents: DocumentItem[] }>(API_PATHS.chat.documents)
    if (signal.aborted) return
    const list = get<HTMLElement>('[data-document-list]')
    list.replaceChildren()
    for (const item of data.documents) {
      const li = document.createElement('li')
      const label = document.createElement('span')
      label.textContent = item.title
      const remove = document.createElement('button')
      remove.type = 'button'
      remove.textContent = 'Delete'
      remove.addEventListener('click', () => {
        if (!window.confirm('Delete this document?')) return
        void run('document', async () => {
          await request(API_PATHS.chat.document(item.id), { method: 'DELETE' })
          await loadDocuments()
        }, 'Unable to delete document.')
      }, { signal })
      li.append(label, ' ', remove)
      list.append(li)
    }
  }

  async function loadMemory(): Promise<void> {
    memoryData = await request<MemoryData>(API_PATHS.chat.memory)
    if (signal.aborted) return
    get<HTMLElement>('[data-memory-content]').hidden = false
    get<HTMLButtonElement>('[data-memory-toggle]').textContent = memoryData.enabled ? 'Disable and delete memories' : 'Enable memory'
    get<HTMLElement>('[data-memory-enabled]').hidden = !memoryData.enabled
    const extraction = get<HTMLButtonElement>('[data-extraction-toggle]')
    extraction.hidden = !(memoryData.auto_extract_available || memoryData.auto_extract)
    extraction.textContent = memoryData.auto_extract ? 'Disable automatic extraction' : 'Enable automatic extraction'
    get<HTMLElement>('[data-extraction-warning]').hidden = extraction.hidden
    const list = get<HTMLElement>('[data-memory-list]')
    list.replaceChildren()
    for (const item of memoryData.memories) {
      const li = document.createElement('li')
      const label = document.createElement('span')
      label.textContent = `${item.key}: ${item.value}`
      const remove = document.createElement('button')
      remove.type = 'button'
      remove.textContent = 'Delete'
      remove.setAttribute('aria-label', `Delete ${item.key}`)
      remove.addEventListener('click', () => {
        void run('memory', async () => {
          await request(API_PATHS.chat.memoryEntry(item.key), { method: 'DELETE' })
          await loadMemory()
        }, 'Unable to delete memory.')
      }, { signal })
      li.append(label, ' ', remove)
      list.append(li)
    }
  }

  documents.addEventListener('toggle', () => {
    if (documents.open) void run('document', loadDocuments, 'Document retrieval is unavailable.')
  }, { signal })
  memory.addEventListener('toggle', () => {
    if (memory.open) void run('memory', loadMemory, 'Memory is unavailable. Contact your administrator.')
  }, { signal })
  documentFile.addEventListener('change', async () => {
    const version = ++documentReadVersion
    const file = documentFile.files?.[0]
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.txt') || file.size > UI.maxDocumentFileBytes) {
      message(documentError, 'Choose a .txt file within the supported size limit.')
      documentFile.value = ''
      return
    }
    if ((title.value.trim() || content.value.trim()) && !window.confirm('Replace the current document draft with this file?')) {
      documentFile.value = ''
      return
    }
    const previousTitle = title.value
    const previousContent = content.value
    try {
      const text = await file.text()
      if (signal.aborted || version !== documentReadVersion) return
      if (title.value !== previousTitle || content.value !== previousContent || documentBusy) {
        message(documentError, 'The draft changed while the file was being read. Select the file again to replace it.')
        documentFile.value = ''
        return
      }
      if (!text.trim() || text.length > UI.maxDocumentTextLength || text.includes('\0')) {
        message(documentError, `Choose a nonempty text file with at most ${UI.maxDocumentTextLength} characters.`)
        documentFile.value = ''
        return
      }
      title.value = file.name.slice(0, -4).slice(0, UI.maxDocumentTitleLength)
      content.value = text
      message(documentError, '')
    } catch {
      if (!signal.aborted && version === documentReadVersion) {
        message(documentError, 'Unable to read this file. Choose it again.')
        documentFile.value = ''
      }
    }
  }, { signal })
  documentForm.addEventListener('submit', (event) => {
    event.preventDefault()
    if (!title.value.trim() || !content.value.trim()) return
    documentReadVersion++
    void run('document', async () => {
      await request(API_PATHS.chat.documents, { method: 'POST', body: JSON.stringify({ title: title.value.trim(), content: content.value.trim() }) })
      documentForm.reset()
      await loadDocuments()
    }, 'Unable to index document.')
  }, { signal })
  memoryForm.addEventListener('submit', (event) => {
    event.preventDefault()
    if (!memoryForm.reportValidity() || !value.value.trim()) return
    void run('memory', async () => {
      await request(API_PATHS.chat.memory, { method: 'PUT', body: JSON.stringify({ key: key.value, value: value.value.trim() }) })
      memoryForm.reset()
      await loadMemory()
    }, 'Unable to save memory.')
  }, { signal })
  get<HTMLButtonElement>('[data-memory-toggle]').addEventListener('click', () => {
    if (!memoryData) return
    const enabled = !memoryData.enabled
    if (!enabled && !window.confirm('Disable memory and delete all your saved memories?')) return
    void run('memory', async () => {
      await request(API_PATHS.chat.memorySettings, { method: 'PUT', body: JSON.stringify({ enabled }) })
      await loadMemory()
    }, 'Unable to update memory settings.')
  }, { signal })
  get<HTMLButtonElement>('[data-extraction-toggle]').addEventListener('click', () => {
    if (!memoryData) return
    const enabled = !memoryData.auto_extract
    void run('memory', async () => {
      await request(API_PATHS.chat.memoryExtraction, { method: 'PUT', body: JSON.stringify({ enabled }) })
      await loadMemory()
    }, 'Unable to update automatic extraction settings.')
  }, { signal })

  if (!authenticated) container.hidden = true
}
