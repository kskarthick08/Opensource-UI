import { test } from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<!doctype html><button></button><textarea maxlength="100"></textarea><p></p>', { url: 'http://localhost/' })
globalThis.window = dom.window
globalThis.document = dom.window.document
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })

const { mountSpeech } = await import('../src/features/chat/speech.ts')

test('voice input requires consent, updates transcript and stops for review', () => {
  let instance
  class FakeRecognition extends dom.window.EventTarget {
    constructor() { super(); instance = this }
    start() { this.started = true }
    stop() { this.dispatchEvent(new dom.window.Event('end')) }
    abort() { this.dispatchEvent(new dom.window.Event('end')) }
  }
  window.SpeechRecognition = FakeRecognition
  window.confirm = () => false
  const button = document.querySelector('button')
  const input = document.querySelector('textarea')
  const status = document.querySelector('p')
  input.value = 'Draft'
  let updates = 0
  const controller = mountSpeech(button, input, status, () => { updates++ })
  button.click()
  assert.equal(instance, undefined)
  window.confirm = () => true
  button.click()
  assert.equal(instance.started, true)
  assert.equal(input.readOnly, true)
  assert.equal(button.getAttribute('aria-pressed'), 'true')
  const event = new dom.window.Event('result')
  Object.defineProperty(event, 'results', { value: [[{ transcript: 'hello world' }]] })
  instance.dispatchEvent(event)
  assert.equal(input.value, 'Draft hello world')
  button.click()
  assert.equal(input.readOnly, false)
  assert.match(status.textContent, /Review/)
  assert.ok(updates >= 2)
  controller.dispose()
})

test('unsupported browsers disable the microphone', () => {
  delete window.SpeechRecognition
  delete window.webkitSpeechRecognition
  const button = document.createElement('button')
  const input = document.createElement('textarea')
  const status = document.createElement('p')
  const controller = mountSpeech(button, input, status, () => {})
  assert.equal(button.disabled, true)
  assert.match(status.textContent, /unavailable/)
  controller.dispose()
})

test('permission denial is shown without sending a message', () => {
  let instance
  class FakeRecognition extends dom.window.EventTarget {
    constructor() { super(); instance = this }
    start() {}
    stop() {}
    abort() {}
  }
  window.SpeechRecognition = FakeRecognition
  window.confirm = () => true
  const button = document.createElement('button')
  const input = document.createElement('textarea')
  const status = document.createElement('p')
  const controller = mountSpeech(button, input, status, () => {})
  button.click()
  const event = new dom.window.Event('error')
  Object.defineProperty(event, 'error', { value: 'not-allowed' })
  instance.dispatchEvent(event)
  instance.dispatchEvent(new dom.window.Event('end'))
  assert.match(status.textContent, /denied/)
  assert.equal(input.value, '')
  assert.equal(input.readOnly, false)
  controller.dispose()
})
