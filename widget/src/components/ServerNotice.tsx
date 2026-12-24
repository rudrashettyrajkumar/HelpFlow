import { useEffect, useState, useSyncExternalStore } from 'react'
import { Loader2 } from 'lucide-react'
import { getServerState, onServerState, serverReady } from '../api/server'

function Waking() {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <>
      <Loader2 className="size-4 shrink-0 animate-spin text-brand" aria-hidden="true" />
      <p>
        <strong>Waking up the server…</strong> <span aria-hidden="true">{seconds}s</span>
        <br />
        It sleeps when nobody is using it and needs one to two minutes. This page continues by itself.
      </p>
    </>
  )
}

/** Explains a cold start. Also starts it as soon as the page opens. */
export function ServerNotice() {
  const state = useSyncExternalStore(onServerState, getServerState, () => 'ready' as const)
  useEffect(() => {
    void serverReady()
  }, [])

  if (state === 'ready') return null
  return (
    <div
      role="status"
      className="mx-3 mb-2 flex items-center gap-3 rounded-2xl border border-border bg-surface px-4 py-3 text-xs text-foreground"
    >
      {state === 'waking' ? (
        <Waking />
      ) : (
        <>
          <p className="flex-1">
            <strong>The server is not responding.</strong> It did not start in time.
          </p>
          <button
            onClick={() => void serverReady()}
            className="shrink-0 rounded-lg border border-border px-3 py-1.5 font-semibold hover:border-brand/40"
          >
            Try again
          </button>
        </>
      )}
    </div>
  )
}
