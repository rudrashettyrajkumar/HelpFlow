// @vitest-environment jsdom
// Regression: the preview's API key used to arrive in the iframe URL. It now
// comes by postMessage, from the portal's origin and window only.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const PORTAL = 'https://portal.example'
const CONFIG = { mode: 'byok', provider: 'groq', model: 'm', apiKey: 'secret-key' }
const portalWindow = { postMessage: vi.fn() }

async function load(search: string) {
  window.history.replaceState(null, '', `/${search}`)
  return import('./llmConfig')
}

function deliver(origin: string, source: unknown, config: unknown = CONFIG) {
  const event = new MessageEvent('message', {
    origin,
    data: { type: 'hf:llm-config', config },
  })
  Object.defineProperty(event, 'source', { value: source })
  window.dispatchEvent(event)
}

beforeEach(() => {
  vi.resetModules()
  vi.stubEnv('VITE_PORTAL_ORIGIN', PORTAL)
  portalWindow.postMessage.mockClear()
  vi.stubGlobal('parent', portalWindow)
  localStorage.clear()
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

it('asks only the portal origin, and uses the config it answers with', async () => {
  const lib = await load('?key=k&preview=1')
  expect(portalWindow.postMessage).toHaveBeenCalledWith({ type: 'hf:llm-config-request' }, PORTAL)
  expect(lib.byokHeaders()).toEqual({})

  const changed = vi.fn()
  lib.onLLMConfigChange(changed)
  deliver(PORTAL, portalWindow)
  expect(changed).toHaveBeenCalledOnce()
  expect(lib.byokHeaders()['X-LLM-Key']).toBe('secret-key')
  expect(localStorage.length).toBe(0) // the key stays in memory
})

it('ignores a config from another origin or another window', async () => {
  const lib = await load('?key=k&preview=1')
  deliver('https://evil.example', portalWindow)
  deliver(PORTAL, {})
  expect(lib.loadLLMConfig().mode).toBe('demo')
})

it('ignores a key in the URL and never asks when embedded on another site', async () => {
  const old = btoa(JSON.stringify(CONFIG))
  const lib = await load(`?key=k&llmConfig=${old}`)
  expect(portalWindow.postMessage).not.toHaveBeenCalled()
  expect(lib.loadLLMConfig().mode).toBe('demo')
})
