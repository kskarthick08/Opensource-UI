import template from './landing.html?raw'
import { mountSidebar } from '../../features/sidebar/sidebar'
import { DEMO_LOGIN, UI, TEXT } from '../../config/constants'
import { auth, chat, type Model, type Thread, type ThreadSummary, type User } from '../../services/api'
import { mountChatTools } from '../../features/chat-tools/tools'
import './landing.css'

export function renderLanding(root: HTMLElement, user: User | null, onLogout: () => void): () => void {
  root.innerHTML = template
  const controller = new AbortController()
  const signal = controller.signal
  let timer = 0
  let disposed = false
  let busy = false
  let uncertain = false
  let thread: Thread | null = null
  let threads: ThreadSummary[] = []
  let model: Model | null = null
  let image: File | null = null
  let activeStream: AbortController | null = null

  function get<T extends Element>(selector: string): T {
    const node = root.querySelector<T>(selector)
    if (!node) throw new Error(`Missing workspace element: ${selector}`)
    return node
  }

  const welcome = get<HTMLElement>('.welcome-stage')
  const page = get<HTMLElement>('.welcome-page')
  const chatPage = get<HTMLElement>('.chat-page')
  const conversation = get<HTMLElement>('.conversation')
  const composer = get<HTMLFormElement>('.chat-composer')
  const input = get<HTMLTextAreaElement>('#chat-message')
  const send = composer.querySelector<HTMLButtonElement>('button[type="submit"]')!
  const status = get<HTMLElement>('[data-model-status]')
  const modelPicker = get<HTMLSelectElement>('#chat-model')
  const error = get<HTMLElement>('.chat-error')
  const reload = get<HTMLButtonElement>('[data-action="reload"]')
  const imageInput = get<HTMLInputElement>('[data-image]')
  const imageStatus = get<HTMLElement>('[data-image-status]')
  const attachmentPreview = get<HTMLElement>('.attachment-preview')
  const attachmentToggle = get<HTMLButtonElement>('.attachment-toggle')
  const attachmentMenu = get<HTMLElement>('.attachment-menu')
  const attachImage = get<HTMLButtonElement>('[data-action="attach-image"]')
  const openDocuments = get<HTMLButtonElement>('[data-action="documents"]')
  const removeImage = get<HTMLButtonElement>('[data-action="remove-image"]')
  const stop = get<HTMLButtonElement>('[data-action="stop"]')
  function closeAttachmentMenu(): void {
    attachmentMenu.hidden = true
    attachmentToggle.setAttribute('aria-expanded', 'false')
  }
  attachmentToggle.addEventListener('click', () => {
    attachmentMenu.hidden = !attachmentMenu.hidden
    attachmentToggle.setAttribute('aria-expanded', String(!attachmentMenu.hidden))
  }, { signal })
  attachImage.addEventListener('click', () => {
    closeAttachmentMenu()
    if (!imageInput.disabled) imageInput.click()
  }, { signal })
  openDocuments.addEventListener('click', () => {
    closeAttachmentMenu()
    const documents = root.querySelector<HTMLDetailsElement>('[data-documents]')
    if (!user || !documents) return
    documents.open = true
    documents.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'nearest' })
    documents.querySelector<HTMLElement>('summary')?.focus()
  }, { signal })
  removeImage.addEventListener('click', () => {
    image = null
    imageInput.value = ''
    imageStatus.textContent = ''
    attachmentPreview.hidden = true
    updateControls()
  }, { signal })
  document.addEventListener('pointerdown', (event) => {
    if (event.target instanceof Node && !get<HTMLElement>('.composer-shell').contains(event.target)) closeAttachmentMenu()
  }, { signal })
  get<HTMLElement>('.composer-shell').addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !attachmentMenu.hidden) {
      event.preventDefault()
      event.stopPropagation()
      closeAttachmentMenu()
      attachmentToggle.focus()
    }
  }, { signal })
  stop.addEventListener('click', () => activeStream?.abort(), { signal })
  imageInput.addEventListener('change', () => {
    const file = imageInput.files?.[0] ?? null
    if (file && (!(UI.acceptedImageTypes as readonly string[]).includes(file.type) || file.size > UI.maxImageBytes)) {
      image = null
      imageInput.value = ''
      imageStatus.textContent = 'Choose a JPEG, PNG or WebP image no larger than 3 MiB.'
      attachmentPreview.hidden = false
    } else {
      image = file
      imageStatus.textContent = file ? `Attached: ${file.name}` : ''
      attachmentPreview.hidden = !file
    }
    updateControls()
  }, { signal })

  root.querySelectorAll<HTMLElement>('[data-name]').forEach((element) => { element.textContent = user?.display_name ?? DEMO_LOGIN.displayName })
  get<HTMLElement>('[data-login-description]').textContent = user ? `Logged in as ${user.email}` : ''
  input.maxLength = UI.maxMessageLength
  mountChatTools(get<HTMLElement>('[data-chat-tools]'), Boolean(user), signal)

  const sidebar = mountSidebar(get<HTMLElement>('[data-sidebar]'), {
    user,
    signal,
    onNewChat: () => { void newChat() },
    onSelectThread: (id) => { void selectThread(id) },
    onRename: () => { void renameChat() },
    onLogout: () => { void logout() },
    onFocusPrompt: () => { if (!input.disabled) input.focus() },
  })

  function showError(message: string): void {
    error.textContent = message
    error.hidden = !message
  }
  function updateControls(): void {
    const canSend = user ? Boolean(model?.available && model.model) : DEMO_LOGIN.enabled
    send.disabled = busy || uncertain || !canSend || !input.value.trim() || Boolean(image && (input.value.trim().length > UI.maxImagePromptLength || !model?.streaming || !model.accepts_image_input))
    input.disabled = busy
    modelPicker.disabled = busy || uncertain || !model?.available || model.provider !== 'OpenAI' || (model.allowed_models?.length ?? 0) < 2
    imageInput.disabled = busy || !user || !model?.streaming || !model.accepts_image_input
    attachImage.disabled = imageInput.disabled
    openDocuments.disabled = busy || !user
    attachmentToggle.disabled = busy
    removeImage.disabled = busy
    chatPage.classList.toggle('chat-page--typing', Boolean(input.value.trim()) && !chatPage.classList.contains('chat-page--started'))
    reload.hidden = !uncertain || !thread
    stop.hidden = !activeStream
    sidebar.setBusy(busy || uncertain)
    conversation.querySelectorAll<HTMLButtonElement>('[data-edit]').forEach((button) => {
      button.disabled = busy || uncertain || !model?.available || !model.model
    })
  }
  function showChat(): void {
    if (welcome.hidden || welcome.classList.contains('welcome-stage--leaving')) return
    clearTimeout(timer)
    welcome.classList.add('welcome-stage--leaving')
    const delay = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : UI.welcomeExitMs
    timer = window.setTimeout(() => {
      if (disposed) return
      welcome.hidden = true
      chatPage.hidden = false
      page.classList.add('welcome-page--chat')
    }, delay)
  }
  welcome.addEventListener('click', showChat, { signal })
  timer = window.setTimeout(showChat, UI.welcomeDurationMs)

  function renderThreads(): void {
    sidebar.renderThreads(threads, thread?.id)
  }
  function remember(item: ThreadSummary): void {
    threads = [item, ...threads.filter((existing) => existing.id !== item.id)]
    renderThreads()
  }
  function createMessageAction(label: string, icon: 'copy' | 'edit'): HTMLButtonElement {
    const button = document.createElement('button')
    button.type = 'button'
    button.setAttribute('aria-label', label)
    button.title = label
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    svg.setAttribute('viewBox', '0 0 24 24')
    svg.setAttribute('fill', 'none')
    svg.setAttribute('stroke', 'currentColor')
    svg.setAttribute('stroke-width', '1.6')
    svg.setAttribute('stroke-linecap', 'round')
    svg.setAttribute('stroke-linejoin', 'round')
    svg.setAttribute('aria-hidden', 'true')
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
    path.setAttribute('d', icon === 'copy'
      ? 'M8 8h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2v-8a2 2 0 0 1 1-2ZM16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h1'
      : 'M4 20l4-.8L19 8.2 15.8 5 4.8 16zM14.5 6.3l3.2 3.2')
    svg.append(path)
    button.append(svg)
    return button
  }
  function renderConversation(): void {
    conversation.replaceChildren()
    const messages = thread?.messages ?? []
    conversation.hidden = messages.length === 0
    chatPage.classList.toggle('chat-page--started', messages.length > 0)
    for (const [index, message] of messages.entries()) {
      const article = document.createElement('article')
      article.className = `message message--${message.role}`
      const text = document.createElement('p')
      text.textContent = message.text
      article.append(text)
      const actions = document.createElement('div')
      actions.className = 'message-actions'
      const copy = createMessageAction(message.role === 'user' ? 'Copy prompt' : 'Copy response', 'copy')
      const copyStatus = document.createElement('span')
      copyStatus.className = 'message-copy-status'
      copyStatus.setAttribute('role', 'status')
      copy.addEventListener('click', () => {
        void navigator.clipboard.writeText(message.text).then(() => { copyStatus.textContent = 'Copied' }).catch(() => { copyStatus.textContent = 'Unable to copy' })
      }, { signal })
      actions.append(copy)
      if (message.role === 'user') {
        const edit = createMessageAction('Edit prompt', 'edit')
        edit.dataset.edit = ''
        edit.disabled = busy || uncertain
        edit.addEventListener('click', async () => {
          if (!thread || !model?.available || !model.model || busy || uncertain) return
          const text = window.prompt('Edit prompt', message.text)
          if (text === null) return
          if (!text.trim() || text.length > UI.maxMessageLength) {
            showError('Enter a valid prompt within the message limit.')
            return
          }
          if (index + 2 < messages.length && !window.confirm('Updating this prompt will remove later messages after the new response is generated. Continue?')) return
          const current = thread
          const expected = { provider: model.provider, model: model.model, fallback_model: model.fallback_model ?? null }
          busy = true
          updateControls()
          showError('')
          try {
            const updated = await chat.turn(current.id, text.trim(), current.revision, expected, message.id)
            if (disposed) return
            thread = updated
            remember(updated)
            renderConversation()
          } catch {
            if (!disposed) {
              uncertain = true
              showError(TEXT.chatError)
            }
          } finally {
            busy = false
            if (!disposed) updateControls()
          }
        }, { signal })
        actions.append(edit)
      }
      actions.append(copyStatus)
      article.append(actions)
      conversation.append(article)
    }
    conversation.scrollTop = conversation.scrollHeight
    renderThreads()
  }

  async function selectThread(id: string): Promise<void> {
    if (!user || busy) return
    if (uncertain && thread?.id !== id) {
      showError('Reload the current chat before switching; a previous request may have completed.')
      return
    }
    if ((input.value.trim() || image) && !window.confirm('Reload or switch chats and discard the current draft and attachment?')) return
    busy = true
    updateControls()
    showError('')
    try {
      const selected = await chat.get(id)
      if (disposed) return
      thread = selected
      uncertain = false
      input.value = ''
      image = null
      imageInput.value = ''
      imageStatus.textContent = ''
      attachmentPreview.hidden = true
      remember(selected)
      renderConversation()
      showChat()
    } catch {
      if (!disposed) showError('Unable to load this chat. Please try again.')
    } finally {
      busy = false
      if (!disposed) updateControls()
    }
  }

  async function newChat(): Promise<void> {
    if (busy) return
    if (uncertain) {
      showError('Reload the current chat before starting a new one; a previous request may have completed.')
      return
    }
    if ((input.value.trim() || image) && !window.confirm('Start a new chat and discard the current draft and attachment?')) return
    input.value = ''
    image = null
    imageInput.value = ''
    imageStatus.textContent = ''
    attachmentPreview.hidden = true
    closeAttachmentMenu()
    thread = null
    uncertain = false
    showError('')
    renderConversation()
    updateControls()
    showChat()
    input.focus()
  }
  async function renameChat(): Promise<void> {
    if (!user || !thread || busy || uncertain) return
    const selected = thread
    const title = window.prompt('Rename chat', selected.title)
    if (title === null || title.trim() === selected.title) return
    if (!title.trim() || title.trim().length > UI.maxChatTitleLength) {
      showError('Enter a chat title between 1 and 120 characters.')
      return
    }
    busy = true
    updateControls()
    showError('')
    try {
      const updated = await chat.rename(selected.id, title.trim(), selected.revision)
      if (disposed) return
      thread = { ...selected, ...updated }
      remember(updated)
    } catch {
      if (!disposed) {
        uncertain = true
        showError('Unable to confirm the rename. Reload this chat before retrying.')
      }
    } finally {
      busy = false
      if (!disposed) updateControls()
    }
  }
  reload.addEventListener('click', () => { if (thread) void selectThread(thread.id) }, { signal })
  input.addEventListener('input', () => {
    input.style.height = 'auto'
    input.style.height = `${Math.min(input.scrollHeight, UI.maxComposerHeight)}px`
    updateControls()
  }, { signal })
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      composer.requestSubmit()
    }
  }, { signal })

  composer.addEventListener('submit', async (event) => {
    event.preventDefault()
    const text = input.value.trim()
    if (busy || uncertain || !text) return
    if (!user && DEMO_LOGIN.enabled) {
      const composerArea = get<HTMLElement>('.composer-area')
      const previousTop = composerArea.getBoundingClientRect().top
      conversation.hidden = false
      chatPage.classList.add('chat-page--started')
      chatPage.classList.remove('chat-page--typing')
      const pending = document.createElement('article')
      pending.className = 'message message--user message--pending'
      const prompt = document.createElement('p')
      prompt.textContent = text
      pending.append(prompt)
      const notice = document.createElement('p')
      notice.className = 'chat-local-status'
      notice.setAttribute('role', 'status')
      notice.textContent = TEXT.signInRequired
      conversation.append(pending, notice)
      input.value = ''
      input.style.height = ''
      updateControls()
      conversation.scrollTop = conversation.scrollHeight
      if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        const offset = previousTop - composerArea.getBoundingClientRect().top
        composerArea.animate([{ transform: `translateY(${offset}px)` }, { transform: 'translateY(0)' }], { duration: UI.composerTransitionMs, easing: 'cubic-bezier(.2,.7,.2,1)' })
      }
      return
    }
    if (!user || !model?.available || !model.model || (image && (text.length > UI.maxImagePromptLength || !model.streaming || !model.accepts_image_input))) return
    const expected = { provider: model.provider, model: model.model, fallback_model: model.fallback_model ?? null }
    const composerArea = get<HTMLElement>('.composer-area')
    const previousTop = composerArea.getBoundingClientRect().top
    conversation.hidden = false
    chatPage.classList.add('chat-page--started')
    chatPage.classList.remove('chat-page--typing')
    const pending = document.createElement('article')
    pending.className = 'message message--user message--pending'
    const prompt = document.createElement('p')
    prompt.textContent = text
    pending.append(prompt)
    const answer = document.createElement('article')
    answer.className = 'message message--model message--loading'
    answer.setAttribute('role', 'status')
    answer.setAttribute('aria-label', 'Waiting for a response')
    const answerText = document.createElement('p')
    answer.append(answerText)
    conversation.append(pending, answer)
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const offset = previousTop - composerArea.getBoundingClientRect().top
      composerArea.animate([{ transform: `translateY(${offset}px)` }, { transform: 'translateY(0)' }], { duration: UI.composerTransitionMs, easing: 'cubic-bezier(.2,.7,.2,1)' })
    }
    busy = true
    updateControls()
    showError('')
    let sent = false
    try {
      if (!thread) {
        const created = await chat.create()
        if (disposed) return
        thread = { ...created, messages: [] }
        remember(created)
      }
      let payload: { data: string; type: string } | undefined
      if (image) {
        const file = image
        const encoded = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => typeof reader.result === 'string' ? resolve(reader.result) : reject(new Error('Image read failed'))
          reader.onerror = () => reject(new Error('Image read failed'))
          reader.readAsDataURL(file)
        })
        payload = { data: encoded.slice(encoded.indexOf(',') + 1), type: file.type }
      }
      if (disposed) return
      sent = true
      let updated: Thread
      if (model.streaming) {
        activeStream = new AbortController()
        updateControls()
        updated = await chat.stream(thread.id, text, thread.revision, expected, (token) => {
          answer.classList.remove('message--loading')
          answer.removeAttribute('role')
          answer.removeAttribute('aria-label')
          answerText.textContent += token
          conversation.scrollTop = conversation.scrollHeight
        }, activeStream.signal, payload)
      } else {
        updated = await chat.turn(thread.id, text, thread.revision, expected)
      }
      if (disposed) return
      thread = updated
      input.value = ''
      image = null
      imageInput.value = ''
      imageStatus.textContent = ''
      attachmentPreview.hidden = true
      remember(updated)
      renderConversation()
    } catch {
      if (!disposed) {
        uncertain = sent
        answer.remove()
        if (!sent) {
          pending.remove()
          renderConversation()
        }
        showError(sent ? TEXT.chatError : 'Unable to create a chat. Please try again.')
      }
    } finally {
      activeStream = null
      busy = false
      if (!disposed) updateControls()
    }
  }, { signal })

  async function logout(): Promise<void> {
    try {
      if (busy) {
        showError('Wait for the current chat request to finish before logging out.')
        return
      }
      if (user) await auth.logout()
      if (!disposed) onLogout()
    } catch {
      if (!disposed) showError('Unable to log out. Please try again.')
    }
  }

  modelPicker.addEventListener('change', () => {
    if (!model || busy || uncertain || model.provider !== 'OpenAI' || !model.allowed_models?.includes(modelPicker.value)) return
    model = { ...model, model: modelPicker.value, fallback_model: null }
    status.textContent = `Current selection: ${model.provider} / ${model.model}.`
  }, { signal })
  status.textContent = user ? TEXT.modelLoading : TEXT.signInRequired
  if (!user) modelPicker.replaceChildren(new Option('Sign in to use chat', ''))
  updateControls()
  if (user) {
    void chat.model().then((result) => {
      if (disposed) return
      model = result
      const choices = result.provider === 'OpenAI' && result.allowed_models?.length
        ? result.allowed_models
        : result.model ? [result.model] : []
      modelPicker.replaceChildren(...choices.map((name) => new Option(name, name, false, name === result.model)))
      if (!choices.length) modelPicker.add(new Option('No model available', ''))
      status.textContent = result.available ? `Current selection: ${result.provider} / ${result.model ?? 'model unspecified'}.` : TEXT.noModel
      updateControls()
    }).catch(() => {
      if (!disposed) {
        status.textContent = TEXT.modelUnavailable
        modelPicker.replaceChildren(new Option('Model unavailable', ''))
      }
    })
    void chat.list().then((result) => {
      if (disposed) return
      threads = result.threads
      renderThreads()
    }).catch(() => { if (!disposed) showError(TEXT.historyError) })
  }

  return () => {
    disposed = true
    clearTimeout(timer)
    activeStream?.abort()
    controller.abort()
  }
}
