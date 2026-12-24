'use client'

import { useRouter } from 'next/navigation'
import { useEffect } from 'react'
import { WIDGET_URL } from '@/lib/config'
import { loadLLMConfig } from '@/lib/llmConfig'

type Props = {
  widgetKey: string
  /** Defaults to `auto` (follows OS) — same default as embed.js itself. */
  theme?: 'light' | 'dark' | 'auto'
  /** Setup wizard only: let the widget use the owner's Model Studio settings.
   * Leave off for the public demo, which always runs in demo mode. */
  preview?: boolean
}

function widgetFrames(): HTMLIFrameElement[] {
  return Array.from(document.querySelectorAll<HTMLIFrameElement>('iframe[title="Chat widget"]'))
}

/** Injects the REAL embed.js loader exactly as a client's site would, not a
 * mock. Same script-injection pattern as widget/public/demo.html, so
 * `document.currentScript` resolves correctly inside embed.js. */
export function WidgetEmbed({ widgetKey, theme = 'auto', preview = false }: Props) {
  const router = useRouter()

  useEffect(() => {
    if (!preview) return
    const widgetOrigin = new URL(WIDGET_URL).origin
    const onMessage = (event: MessageEvent) => {
      // The reply contains an API key: answer only our widget, in our own frame.
      if (event.origin !== widgetOrigin) return
      const frame = widgetFrames().find((f) => f.contentWindow === event.source)
      if (!frame) return
      if (event.data?.type === 'hf:llm-config-request') {
        frame.contentWindow?.postMessage(
          { type: 'hf:llm-config', config: loadLLMConfig() },
          widgetOrigin,
        )
      } else if (event.data?.type === 'hf:open-model-studio') {
        router.push('/app/studio')
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [preview, router])

  useEffect(() => {
    if (!widgetKey) return
    const script = document.createElement('script')
    script.src = `${WIDGET_URL}/embed.js`
    script.setAttribute('data-key', widgetKey)
    script.setAttribute('data-theme', theme)
    if (preview) script.setAttribute('data-preview', '')
    document.body.appendChild(script)
    return () => {
      script.remove()
      // embed.js appends its own iframe straight to <body> — clean it up on
      // unmount/re-key so switching workspaces never stacks widgets.
      widgetFrames().forEach((el) => el.remove())
    }
  }, [widgetKey, theme, preview])

  return null
}
