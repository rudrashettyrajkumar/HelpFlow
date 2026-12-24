// @vitest-environment jsdom
// Regression: react-markdown stripped the old `citation:` links, so sources
// could not be opened from an answer.
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import type { ChatItem } from '../api/types'
import { Message } from './Message'

it('renders a citation as a button and drops numbers without a source', () => {
  const item = {
    kind: 'assistant',
    id: 'a',
    text: 'Three days [1]. Unknown [7].',
    streamState: 'done',
    sources: [{ n: 1, source_url: 'https://x.co', page_title: 'X', snippet: 's', cited: true }],
  } as unknown as ChatItem
  const html = renderToStaticMarkup(
    <Message
      item={item}
      isFirstAgentReply={false}
      canOpenModelStudio={false}
      onCitationClick={() => {}}
      onRetry={() => {}}
    />,
  )
  expect(html).toMatch(/<button[^>]*aria-label="View source 1"/)
  expect(html).not.toContain('7')
})
