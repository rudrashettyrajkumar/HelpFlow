// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import type { ConversationMessage, ConversationSummary } from '@/lib/types'
import { ConversationView } from './ConversationView'

const api = vi.hoisted(() => ({ fetchConversationMessages: vi.fn() }))
vi.mock('@/lib/api', () => api)

const message = (id: string, body: string): ConversationMessage => ({
  id,
  role: 'user',
  body,
  citations: [],
  confidence: null,
  created_at: '2026-01-01T10:00:00Z',
})

const conversation: ConversationSummary = {
  id: 'c1',
  tenant_id: 't1',
  channel: 'widget',
  status: 'human_assigned',
  assigned_agent: 'Sam',
  customer_email: null,
  last_message_preview: null,
  escalation_reason: null,
  last_activity_at: '2026-01-01T10:00:00Z',
  created_at: '2026-01-01T10:00:00Z',
}

afterEach(() => vi.unstubAllGlobals())

it('shows a message the visitor sends while the chat is open', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  const root = createRoot(host)
  const show = (c: ConversationSummary) =>
    act(async () => root.render(<ConversationView tenantId="t1" conversation={c} onChanged={() => {}} />))

  api.fetchConversationMessages.mockResolvedValue([message('m1', 'I want a refund')])
  await show(conversation)
  expect(host.textContent).toContain('I want a refund')

  api.fetchConversationMessages.mockResolvedValue([
    message('m1', 'I want a refund'),
    message('m2', 'My order number is 1042'),
  ])
  await show({ ...conversation, last_activity_at: '2026-01-01T10:01:00Z' })
  expect(host.textContent).toContain('My order number is 1042')
  await act(async () => root.unmount())
})
