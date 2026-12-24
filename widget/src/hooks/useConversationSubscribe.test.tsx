// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { useConversationSubscribe } from './useConversationSubscribe'

vi.mock('../api/server', () => ({ serverReady: async () => true }))

const open = new Set<object>()
class FakeSource {
  constructor() {
    open.add(this)
  }
  addEventListener() {}
  close() {
    open.delete(this)
  }
}

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'hidden', { value: hidden, configurable: true })
  document.dispatchEvent(new Event('visibilitychange'))
}

function Probe() {
  useConversationSubscribe('c1')
  return null
}

afterEach(() => vi.unstubAllGlobals())

it('disconnects while the tab is hidden, and once it is removed', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('EventSource', FakeSource)
  const root = createRoot(document.createElement('div'))
  await act(async () => root.render(<Probe />))
  expect(open.size).toBe(1)
  await act(async () => setHidden(true))
  expect(open.size).toBe(0)
  await act(async () => setHidden(false))
  expect(open.size).toBe(1)
  await act(async () => root.unmount())
  await act(async () => setHidden(false))
  expect(open.size).toBe(0)
})
