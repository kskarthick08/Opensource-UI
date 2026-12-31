import template from './landing.html?raw'
import { mountSidebar } from '../../features/sidebar/sidebar'
import { formatAssistantMessage } from '../../features/chat/format'
import { mountSpeech, type SpeechController } from '../../features/chat/speech'
import { UI } from '../../config/constants'
import { ApiError, auth, llm, type GenerationProvider, type LlmMessage, type Provider, type ProviderConfig, type ThreadSummary, type User } from '../../services/api'
import { threadApi, type TurnInput } from '../../services/thread-api'
import './landing.css'

const providerNames: Record<GenerationProvider, string> = {
  openai: 'OpenAI',
  anthropic: 'Claude',
  gemini: 'Gemini (API key)',
  vertex_dev: 'Gemini (Vertex AI — development)',
}

export function renderLanding(root: HTMLElement, user: User, onLogout: () => void): () => void {
  root.innerHTML = template
  const controller = new AbortController()
  const { signal } = controller
  let disposed = false
  let busy = false
  let settingsBusy = false
  let providersLoaded = false
  let conversationSelection = ''
  let providers: ProviderConfig[] = []
  let messages: LlmMessage[] = []
  let threads: ThreadSummary[] = []
  let activeThread: ThreadSummary | null = null
  let pendingTurn: TurnInput | null = null
  let pendingAgent = false
  let streamCursor = -1
  let streamText = ''
  let speech: SpeechController | null = null

  const get = <T extends Element>(selector: string): T => {
    const element = root.querySelector<T>(selector)
    if (!element) throw new Error(`Missing workspace element: ${selector}`)
    return element
  }

  const welcome = get<HTMLElement>('.welcome-stage')
  const page = get<HTMLElement>('.welcome-page')
  const chatPage = get<HTMLElement>('.chat-page')
  const conversation = get<HTMLElement>('.conversation')
  const composer = get<HTMLFormElement>('.chat-composer')
  const input = get<HTMLTextAreaElement>('#chat-message')
  const send = get<HTMLButtonElement>('.send-button')
  const picker = get<HTMLSelectElement>('#chat-model')
  const status = get<HTMLElement>('[data-model-status]')
  const error = get<HTMLElement>('.chat-error')
  const generationStatus = get<HTMLElement>('[data-generation-status]')
  const stopStream = get<HTMLButtonElement>('[data-stop-stream]')
  const agentMode = get<HTMLInputElement>('[data-agent-mode]')
  const agentStatus = get<HTMLElement>('[data-agent-status]')
  const dialog = get<HTMLDialogElement>('.llm-dialog')
  const settingsForm = get<HTMLFormElement>('[data-llm-form]')
  const providerInput = get<HTMLSelectElement>('#llm-provider')
  const keyInput = get<HTMLInputElement>('#llm-key')
  const modelsInput = get<HTMLTextAreaElement>('#llm-models')
  const configured = get<HTMLElement>('[data-llm-configured]')
  const settingsStatus = get<HTMLElement>('[data-llm-status]')
  const deleteButton = get<HTMLButtonElement>('[data-llm-delete]')
  let timer = 0

  root.querySelectorAll<HTMLElement>('[data-name]').forEach((element) => { element.textContent = user.display_name })
  input.maxLength = Math.min(UI.maxMessageLength, 12000)

  function showChat(): void {
    clearTimeout(timer)
    welcome.hidden = true
    chatPage.hidden = false
    page.classList.add('welcome-page--chat')
  }

  function updateControls(): void {
    send.disabled = busy || input.readOnly || (!pendingTurn && (!picker.value || !input.value.trim()))
    input.disabled = busy || pendingTurn !== null
    picker.disabled = busy || pendingTurn !== null || picker.options.length === 0 || !picker.value
    const vertexAvailable = providers.some((item) => item.provider === 'vertex_dev')
    const vertexSelected = vertexAvailable && picker.value !== '' &&
      (JSON.parse(picker.value) as [GenerationProvider, string])[0] === 'vertex_dev'
    agentMode.disabled = busy || pendingTurn !== null || !vertexSelected
    agentStatus.textContent = vertexSelected
      ? (agentMode.checked ? 'ReAct mode enabled for the development Vertex model.' : 'Standard Vertex streaming selected.')
      : 'Available only with Gemini (Vertex AI — development).'
    send.setAttribute('aria-label', pendingTurn ? 'Check or retry pending request' : 'Send message')
    sidebar.setBusy(busy || input.readOnly)
    speech?.setDisabled(busy || pendingTurn !== null)
  }

  function showError(message: string): void {
    error.textContent = message
    error.hidden = !message
  }

  function renderMessages(): void {
    conversation.replaceChildren()
    conversation.hidden = messages.length === 0
    chatPage.classList.toggle('chat-page--started', messages.length > 0)
    for (const message of messages) {
      const article = document.createElement('article')
      article.className = `message message--${message.role === 'assistant' ? 'model' : 'user'}`
      if (message.role === 'assistant') {
        article.append(formatAssistantMessage(message.content))
      } else {
        const text = document.createElement('p')
        text.textContent = message.content
        article.append(text)
      }
      conversation.append(article)
    }
    conversation.scrollTop = conversation.scrollHeight
  }

  function renderPicker(): void {
    const previous = picker.value
    const choices = providers.flatMap((config) => config.models.map((model) => ({
      value: JSON.stringify([config.provider, model]),
      label: `${providerNames[config.provider]} — ${model}`,
    })))
    picker.replaceChildren(...choices.map((choice) => new Option(choice.label, choice.value)))
    if (choices.some((choice) => choice.value === previous)) picker.value = previous
    status.textContent = choices.length ? '' : 'Configure a provider in Settings → LLM providers.'
    updateControls()
  }

  function renderSettings(): void {
    const current = providers.find((item) => item.provider === providerInput.value)
    keyInput.value = ''
    keyInput.required = !current
    modelsInput.value = current?.models.join('\n') ?? ''
    configured.textContent = current ? 'Configured. Leave the key blank to keep the existing key.' : 'Not configured.'
    deleteButton.disabled = settingsBusy || !current
  }

  async function followVertexStream(threadId: string, turn: TurnInput): Promise<void> {
    let terminal = false
    let reconnects = 0
    while (!terminal && !disposed) {
      try {
        await threadApi.streamEvents(threadId, turn.run_id, (event) => {
          if (event.type === 'token') {
            if (typeof event.payload.text !== 'string') throw new Error('Invalid token event.')
            const nextText = streamText + event.payload.text
            if (nextText.length > 12000) throw new Error('Stream response exceeded its limit.')
            const provisional = document.createElement('article')
            provisional.className = 'message message--model'
            provisional.setAttribute('aria-label', 'Partial response')
            provisional.append(formatAssistantMessage(nextText))
            renderMessages()
            const submitted = document.createElement('article')
            submitted.className = 'message message--user'
            const prompt = document.createElement('p')
            prompt.textContent = turn.content
            submitted.append(prompt)
            conversation.append(submitted, provisional)
            streamText = nextText
            conversation.hidden = false
            chatPage.classList.add('chat-page--started')
            conversation.scrollTop = conversation.scrollHeight
          }
          if (['completed', 'failed', 'cancelled', 'expired'].includes(event.type)) terminal = true
          streamCursor = event.sequence
        }, streamCursor, signal)
        reconnects = 0
        if (!terminal) {
          const { run } = await threadApi.run(threadId, turn.run_id)
          if (['completed', 'failed', 'cancelled'].includes(run.status)) terminal = true
        }
      } catch (failure) {
        if (signal.aborted) throw failure
        if (++reconnects > 3) throw failure
        await new Promise((resolve) => window.setTimeout(resolve, 500 * reconnects))
      }
    }
  }

  async function refreshProviders(): Promise<void> {
    const response = await llm.providers()
    if (disposed) return
    providers = response.providers
    providersLoaded = true
    renderPicker()
  }

  async function refreshThreads(): Promise<void> {
    const response = await threadApi.list(100)
    if (disposed) return
    threads = response.threads
    sidebar.renderThreads(threads, activeThread?.id)
    sidebar.setThreadStatus(threads.length === 100 ? 'Showing the 100 most recent chats.' : threads.length ? '' : 'No saved chats yet.')
  }

  async function loadThread(id: string): Promise<void> {
    const thread = await threadApi.get(id)
    const loaded: LlmMessage[] = []
    let after = -1
    let revision = thread.revision
    for (let pageNumber = 0; pageNumber < 10; pageNumber++) {
      const page = await threadApi.messages(id, after, 200)
      revision = page.revision
      loaded.push(...page.messages.map(({ role, content }) => ({ role, content })))
      if (page.messages.length < 200) break
      after = page.messages[page.messages.length - 1].position
      if (pageNumber === 9) {
        const next = await threadApi.messages(id, after, 1)
        if (next.messages.length) throw new Error('This chat is too long to display. Message pagination is required.')
      }
    }
    if (disposed) return
    activeThread = { ...thread, revision }
    messages = loaded
    conversationSelection = ''
    sidebar.renderThreads(threads, activeThread.id)
    renderMessages()
    showChat()
  }

  const sidebar = mountSidebar(get<HTMLElement>('[data-sidebar]'), {
    user,
    signal,
    onNewChat: () => {
      if (busy || input.readOnly) return
      if (pendingTurn) { showError('Resolve the pending run before switching chats.'); return }
      if (input.value.trim() && !window.confirm('Discard the unsent draft?')) return
      activeThread = null
      messages = []
      conversationSelection = ''
      input.value = ''
      showError('')
      sidebar.renderThreads(threads)
      renderMessages()
      updateControls()
      showChat()
      input.focus()
    },
    onSelectThread: (id) => {
      if (busy || input.readOnly || id === activeThread?.id) return
      if (pendingTurn) { showError('Resolve the pending run before switching chats.'); return }
      if (input.value.trim() && !window.confirm('Discard the unsent draft?')) return
      busy = true
      updateControls()
      void loadThread(id).then(() => { input.value = ''; showError('') })
        .catch((failure: unknown) => showError(failure instanceof Error ? failure.message : 'Unable to load chat.'))
        .finally(() => { busy = false; if (!disposed) updateControls() })
    },
    onRename: () => {
      if (busy || input.readOnly || !activeThread) return
      if (pendingTurn) { showError('Resolve the pending run before renaming this chat.'); return }
      const title = window.prompt('Rename chat', activeThread.title)?.trim()
      if (!title || title === activeThread.title) return
      busy = true
      updateControls()
      void threadApi.rename(activeThread.id, title, activeThread.revision)
        .then((updated) => { activeThread = updated; return refreshThreads() })
        .catch((failure: unknown) => showError(failure instanceof Error ? failure.message : 'Unable to rename chat.'))
        .finally(() => { busy = false; if (!disposed) updateControls() })
    },
    onDeleteThread: () => {
      if (busy || input.readOnly || !activeThread) return
      if (pendingTurn) { showError('Resolve the pending run before deleting this chat.'); return }
      if (!window.confirm('Permanently delete this chat and its saved messages?')) return
      const id = activeThread.id
      busy = true
      updateControls()
      void threadApi.remove(id).then(async () => {
        if (disposed) return
        activeThread = null
        messages = []
        conversationSelection = ''
        input.value = ''
        renderMessages()
        sidebar.renderThreads(threads.filter((thread) => thread.id !== id))
        await refreshThreads()
        showError('')
      }).catch((failure: unknown) => {
        if (!disposed) showError(failure instanceof Error ? failure.message : 'Unable to delete chat.')
      }).finally(() => { busy = false; if (!disposed) updateControls() })
    },
    onLogout: () => {
      if (busy) return
      void auth.logout().then(() => { if (!disposed) onLogout() }).catch(() => showError('Unable to log out.'))
    },
    onPasswordChanged: onLogout,
    onFocusPrompt: () => { if (!input.disabled) input.focus() },
    onLlmSettings: () => {
      if (!providersLoaded) {
        status.textContent = 'Loading provider settings…'
        void refreshProviders().then(() => {
          if (disposed) return
          settingsStatus.textContent = ''
          renderSettings()
          if (!dialog.open) dialog.showModal()
        }).catch(() => { if (!disposed) status.textContent = 'Unable to load provider settings.' })
        return
      }
      settingsStatus.textContent = ''
      renderSettings()
      dialog.showModal()
    },
  })

  speech = mountSpeech(
    get<HTMLButtonElement>('.microphone-button'),
    input,
    get<HTMLElement>('[data-speech-status]'),
    updateControls,
  )
  updateControls()

  welcome.addEventListener('click', showChat, { signal })
  timer = window.setTimeout(showChat, UI.welcomeDurationMs)
  providerInput.addEventListener('change', () => { settingsStatus.textContent = ''; renderSettings() }, { signal })
  get<HTMLButtonElement>('[data-llm-close]').addEventListener('click', () => { if (!settingsBusy) dialog.close() }, { signal })
  dialog.addEventListener('cancel', (event) => { if (settingsBusy) event.preventDefault() }, { signal })
  dialog.addEventListener('close', () => { keyInput.value = '' }, { signal })

  settingsForm.addEventListener('submit', async (event) => {
    event.preventDefault()
    if (settingsBusy || !settingsForm.reportValidity()) return
    const models = modelsInput.value.split(/\r?\n/).map((value) => value.trim()).filter(Boolean)
    if (!models.length) { settingsStatus.textContent = 'Enter at least one model ID.'; return }
    settingsBusy = true
    providerInput.disabled = true
    keyInput.disabled = true
    modelsInput.disabled = true
    const buttons = settingsForm.querySelectorAll<HTMLButtonElement>('button')
    buttons.forEach((button) => { button.disabled = true })
    try {
      await llm.save(providerInput.value as Provider, models, keyInput.value || undefined)
      keyInput.value = ''
      await refreshProviders()
      renderSettings()
      settingsStatus.textContent = 'Provider saved.'
    } catch (failure) {
      settingsStatus.textContent = failure instanceof Error ? failure.message : 'Unable to save provider.'
    } finally {
      settingsBusy = false
      providerInput.disabled = false
      keyInput.disabled = false
      modelsInput.disabled = false
      buttons.forEach((button) => { button.disabled = false })
      deleteButton.disabled = !providers.some((item) => item.provider === providerInput.value)
    }
  }, { signal })

  deleteButton.addEventListener('click', async () => {
    if (settingsBusy || !window.confirm('Delete this provider configuration and its saved API key?')) return
    settingsBusy = true
    providerInput.disabled = true
    keyInput.disabled = true
    modelsInput.disabled = true
    deleteButton.disabled = true
    try {
      await llm.remove(providerInput.value as Provider)
      await refreshProviders()
      renderSettings()
      settingsStatus.textContent = 'Provider deleted.'
    } catch (failure) {
      settingsStatus.textContent = failure instanceof Error ? failure.message : 'Unable to delete provider.'
    } finally {
      settingsBusy = false
      providerInput.disabled = false
      keyInput.disabled = false
      modelsInput.disabled = false
      deleteButton.disabled = !providers.some((item) => item.provider === providerInput.value)
    }
  }, { signal })

  stopStream.addEventListener('click', () => {
    if (!activeThread || !pendingTurn || pendingTurn.provider !== 'vertex_dev') return
    stopStream.disabled = true
    void threadApi.cancelRun(activeThread.id, pendingTurn.run_id).catch(() => {
      if (!disposed) showError('Unable to request cancellation. The run may still be active.')
    }).finally(() => { if (!disposed) stopStream.disabled = false })
  }, { signal })

  input.addEventListener('input', updateControls, { signal })
  picker.addEventListener('change', updateControls, { signal })
  agentMode.addEventListener('change', updateControls, { signal })
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      composer.requestSubmit()
    }
  }, { signal })
  composer.addEventListener('submit', async (event) => {
    event.preventDefault()
    const text = input.value.trim()
    if (busy || input.readOnly || (!pendingTurn && (!text || !picker.value))) return
    const selection = pendingTurn ? JSON.stringify([pendingTurn.provider, pendingTurn.model]) : picker.value
    if (!pendingTurn && messages.length && selection !== conversationSelection &&
        !window.confirm('Recent conversation history will be sent to the selected model and provider. Continue?')) return
    busy = true
    updateControls()
    showError('')
    generationStatus.textContent = 'Waiting for the model response…'
    generationStatus.hidden = false
    try {
      if (!activeThread) {
        activeThread = await threadApi.create()
        await refreshThreads().catch(() => sidebar.setThreadStatus('Unable to refresh chat history.'))
      }
      if (!pendingTurn) {
        const [provider, model] = JSON.parse(selection) as [GenerationProvider, string]
        pendingAgent = provider === 'vertex_dev' && agentMode.checked
        pendingTurn = {
          run_id: crypto.randomUUID(),
          message_id: crypto.randomUUID(),
          revision: activeThread.revision,
          provider,
          model,
          content: text,
        }
      }
      const threadId = activeThread.id
      let result
      try {
        if (pendingAgent) {
          result = await threadApi.agentTurn(threadId, pendingTurn)
        } else if (pendingTurn.provider === 'vertex_dev') {
          await threadApi.startStream(threadId, pendingTurn)
          stopStream.hidden = false
          await followVertexStream(threadId, pendingTurn)
          const status = await threadApi.run(threadId, pendingTurn.run_id)
          result = { run: status.run, revision: activeThread.revision }
        } else {
          result = await threadApi.turn(threadId, pendingTurn)
        }
      } catch (failure) {
        try {
          const status = await threadApi.run(threadId, pendingTurn.run_id)
          result = { run: status.run, revision: activeThread.revision }
        } catch (lookupFailure) {
          if (failure instanceof ApiError && failure.status >= 400 && failure.status < 500 &&
              failure.status !== 408 && lookupFailure instanceof ApiError && lookupFailure.status === 404) {
            pendingTurn = null
            await loadThread(threadId)
          }
          throw failure
        }
      }
      if (disposed) return
      if (result.run.status === 'running' || result.run.status === 'queued') {
        showError('The request is still running. Press Send to check its status.')
        return
      }
      await loadThread(threadId)
      pendingTurn = null
      pendingAgent = false
      streamCursor = -1
      streamText = ''
      await refreshThreads().catch(() => sidebar.setThreadStatus('Unable to refresh chat history.'))
      if (result.run.status === 'completed') {
        conversationSelection = selection
        input.value = ''
      } else if (result.run.status === 'cancelled') {
        showError('Generation was stopped. Partial output is not shown in the conversation, but remains in run events. Your draft is retained.')
      } else {
        showError('The request failed or expired. Your draft is retained; review it before trying again.')
      }
    } catch (failure) {
      if (!disposed) showError(pendingTurn
        ? 'The request outcome is unknown. Press Send to check or safely retry the same run.'
        : failure instanceof Error ? failure.message : 'Unable to start the chat.')
    } finally {
      busy = false
      if (!disposed) {
        generationStatus.hidden = true
        generationStatus.textContent = ''
        stopStream.hidden = true
        stopStream.disabled = false
        updateControls()
      }
    }
  }, { signal })

  void refreshThreads().catch(() => {
    if (!disposed) sidebar.setThreadStatus('Unable to load chat history.')
  })
  status.textContent = 'Loading models…'
  void refreshProviders().catch(() => {
    if (!disposed) { status.textContent = 'Unable to load provider settings.'; updateControls() }
  })

  return () => {
    disposed = true
    speech?.dispose()
    clearTimeout(timer)
    keyInput.value = ''
    controller.abort()
  }
}
