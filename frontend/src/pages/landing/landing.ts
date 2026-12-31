import template from './landing.html?raw'
import { mountSidebar } from '../../features/sidebar/sidebar'
import { UI } from '../../config/constants'
import { auth, llm, type GenerationProvider, type LlmMessage, type Provider, type ProviderConfig, type User } from '../../services/api'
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
    send.disabled = busy || !picker.value || !input.value.trim()
    input.disabled = busy
    picker.disabled = busy || picker.options.length === 0 || !picker.value
    sidebar.setBusy(busy)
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
      const text = document.createElement('p')
      text.textContent = message.content
      article.append(text)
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

  async function refreshProviders(): Promise<void> {
    const response = await llm.providers()
    if (disposed) return
    providers = response.providers
    providersLoaded = true
    renderPicker()
  }

  const sidebar = mountSidebar(get<HTMLElement>('[data-sidebar]'), {
    user,
    signal,
    onNewChat: () => {
      if (busy) return
      if ((messages.length || input.value.trim()) && !window.confirm('Start a new chat and discard this unsaved conversation?')) return
      messages = []
      conversationSelection = ''
      input.value = ''
      showError('')
      renderMessages()
      updateControls()
      showChat()
      input.focus()
    },
    onSelectThread: () => {},
    onRename: () => {},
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

  input.addEventListener('input', updateControls, { signal })
  picker.addEventListener('change', updateControls, { signal })
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      composer.requestSubmit()
    }
  }, { signal })
  composer.addEventListener('submit', async (event) => {
    event.preventDefault()
    const text = input.value.trim()
    if (busy || !text || !picker.value) return
    const selection = picker.value
    if (messages.length && conversationSelection && selection !== conversationSelection &&
        !window.confirm('The current conversation will be sent to the selected model and provider. Continue?')) return
    const [provider, model] = JSON.parse(selection) as [GenerationProvider, string]
    const next: LlmMessage[] = [...messages, { role: 'user', content: text }]
    if (next.length > 30 || next.reduce((total, message) => total + message.content.length, 0) > 60000) {
      showError('Conversation limit reached. Start a new chat.')
      return
    }
    busy = true
    updateControls()
    showError('')
    try {
      const result = await llm.generate(provider, model, next)
      if (disposed) return
      messages = [...next, { role: 'assistant', content: result.text }]
      conversationSelection = selection
      input.value = ''
      renderMessages()
    } catch (failure) {
      if (!disposed) showError(failure instanceof Error ? failure.message : 'Unable to generate a response.')
    } finally {
      busy = false
      if (!disposed) updateControls()
    }
  }, { signal })

  status.textContent = 'Loading models…'
  void refreshProviders().catch(() => {
    if (!disposed) { status.textContent = 'Unable to load provider settings.'; updateControls() }
  })

  return () => {
    disposed = true
    clearTimeout(timer)
    keyInput.value = ''
    controller.abort()
  }
}
