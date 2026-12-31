/** Browser-provided speech recognition; availability and processing depend on the browser. */

interface SpeechAlternative { transcript: string }
interface SpeechResult {
  readonly isFinal: boolean
  readonly length: number
  [index: number]: SpeechAlternative
}
interface SpeechResultList {
  readonly length: number
  [index: number]: SpeechResult
}
interface SpeechRecognitionResultEvent extends Event {
  readonly resultIndex: number
  readonly results: SpeechResultList
}
interface SpeechRecognitionErrorEvent extends Event { readonly error: string }
interface Recognition extends EventTarget {
  continuous: boolean
  interimResults: boolean
  lang: string
  start(): void
  stop(): void
  abort(): void
}
type RecognitionConstructor = new () => Recognition
type SpeechWindow = Window & {
  SpeechRecognition?: RecognitionConstructor
  webkitSpeechRecognition?: RecognitionConstructor
}

export interface SpeechController {
  setDisabled(disabled: boolean): void
  dispose(): void
}

export function mountSpeech(
  button: HTMLButtonElement,
  input: HTMLTextAreaElement,
  status: HTMLElement,
  onInput: () => void,
): SpeechController {
  const Speech = (window as SpeechWindow).SpeechRecognition ?? (window as SpeechWindow).webkitSpeechRecognition
  let recognition: Recognition | null = null
  let listening = false
  let disabled = false
  let disposed = false
  let baseText = ''

  function showStatus(message: string): void {
    status.textContent = message
    status.hidden = !message
  }

  function render(): void {
    button.disabled = disabled || !Speech
    button.setAttribute('aria-pressed', String(listening))
    button.setAttribute('aria-label', listening ? 'Stop voice input' : 'Start voice input')
    button.title = !Speech ? 'Speech recognition is not supported in this browser.' :
      listening ? 'Stop voice input' : 'Start voice input'
  }

  if (!Speech) showStatus('Voice input is unavailable in this browser.')
  const onClick = (): void => {
    if (!Speech || disabled || disposed) return
    if (listening) {
      recognition?.stop()
      return
    }
    if (!window.confirm('Your browser or its speech service may process microphone audio. Start voice input?')) return
    const instance = new Speech()
    recognition = instance
    baseText = input.value
    instance.continuous = true
    instance.interimResults = true
    instance.lang = navigator.language || 'en-US'
    instance.addEventListener('result', (event) => {
      if (disposed || recognition !== instance) return
      const results = (event as SpeechRecognitionResultEvent).results
      let transcript = ''
      for (let index = 0; index < results.length; index++) {
        const result = results[index]
        if (result.length) transcript += result[0].transcript
      }
      const separator = baseText && transcript && !/\s$/.test(baseText) ? ' ' : ''
      input.value = (baseText + separator + transcript).slice(0, input.maxLength > 0 ? input.maxLength : undefined)
      onInput()
    })
    instance.addEventListener('error', (event) => {
      if (disposed || recognition !== instance) return
      const reason = (event as SpeechRecognitionErrorEvent).error
      showStatus(reason === 'not-allowed' || reason === 'service-not-allowed'
        ? 'Microphone or speech recognition permission was denied.'
        : `Voice input stopped (${reason || 'recognition error'}).`)
    })
    instance.addEventListener('end', () => {
      if (recognition !== instance) return
      recognition = null
      listening = false
      if (!disposed) {
        input.readOnly = false
        if (status.textContent === 'Listening… Click the microphone again to stop.') {
          showStatus('Voice input stopped. Review the transcript before sending.')
        }
        render()
        onInput()
      }
    })
    try {
      input.readOnly = true
      instance.start()
      listening = true
      showStatus('Listening… Click the microphone again to stop.')
      render()
      onInput()
    } catch {
      recognition = null
      listening = false
      input.readOnly = false
      showStatus('Unable to start voice input. Check microphone permissions.')
      render()
      onInput()
    }
  }
  button.addEventListener('click', onClick)
  render()
  return {
    setDisabled(value) {
      disabled = value
      if (value && recognition) recognition.abort()
      render()
    },
    dispose() {
      disposed = true
      button.removeEventListener('click', onClick)
      recognition?.abort()
      recognition = null
      input.readOnly = false
    },
  }
}
