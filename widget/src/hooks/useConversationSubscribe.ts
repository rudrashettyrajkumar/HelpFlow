import { useEffect, useRef, useState } from 'react'
import { serverReady } from '../api/server'
import type { ConversationStatus } from '../api/types'

const API_URL = import.meta.env.VITE_API_URL as string

export type AgentReply = { createdAt: string; body: string }

/** `GET /chat/subscribe` — live human replies + status changes (spec E7 Req 6,
 * ARCHITECTURE §3.3). Uses the browser's native `EventSource` rather than a
 * hand-rolled fetch-stream: this endpoint takes no BYOK/auth headers, and
 * EventSource's built-in auto-reconnect already satisfies "never a raw error,
 * always recovers" (spec Req 7) for a GET-only, header-less stream.
 *
 * `list_messages_since` replays the FULL agent-message history on every fresh
 * connection (no `Last-Event-ID` resume on this endpoint, by backend design —
 * see `channels/subscribe.py`), so replies are de-duped here by `created_at`
 * (the wire shape carries no message id) before being handed to the caller. */
export function useConversationSubscribe(conversationId: string | null) {
  const [replies, setReplies] = useState<AgentReply[]>([])
  const [status, setStatus] = useState<ConversationStatus | null>(null)
  const seenRef = useRef<Set<string>>(new Set())

  useEffect(() => {
    if (!conversationId) return
    seenRef.current = new Set()
    setReplies([])
    setStatus(null)

    let source: EventSource | null = null
    let cancelled = false
    const onMessage = (evt: Event) => {
      const data = JSON.parse((evt as MessageEvent).data) as {
        role: string
        body: string
        created_at: string
      }
      if (seenRef.current.has(data.created_at)) return
      seenRef.current.add(data.created_at)
      setReplies((prev) => [...prev, { createdAt: data.created_at, body: data.body }])
    }
    const onStatus = (evt: Event) => {
      const data = JSON.parse((evt as MessageEvent).data) as { status: ConversationStatus }
      setStatus(data.status)
    }

    // An open stream keeps the server and its database awake, so a forgotten tab would
    // use up the free monthly hours. Hidden tabs disconnect; coming back replays the
    // replies that were missed.
    const connect = async () => {
      if (document.hidden || source) return
      // An EventSource opened against a sleeping server gives up for good.
      const ready = await serverReady()
      if (!ready || cancelled || document.hidden || source) return
      source = new EventSource(
        `${API_URL}/chat/subscribe?conversation_id=${encodeURIComponent(conversationId)}`,
      )
      source.addEventListener('message', onMessage)
      source.addEventListener('status', onStatus)
    }
    const disconnect = () => {
      source?.close()
      source = null
    }
    const onVisibility = () => (document.hidden ? disconnect() : void connect())
    document.addEventListener('visibilitychange', onVisibility)
    void connect()

    return () => {
      cancelled = true
      document.removeEventListener('visibilitychange', onVisibility)
      disconnect()
    }
  }, [conversationId])

  return { replies, status }
}
