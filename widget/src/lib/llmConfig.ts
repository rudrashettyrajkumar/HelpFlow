// BYOK model configuration — read-only here (E8's Model Studio is the writer).
// Demo mode (no config) sends no BYOK headers at all; the backend then serves
// its own env-configured models under the daily demo budget (ARCHITECTURE
// §4.3/§4.4).
//
// The portal and this widget are different origins, so they cannot share
// localStorage. In the portal's live preview (`?preview=1`) the widget asks its
// parent window for the config with postMessage. Both sides check the other's
// origin and window. The config holds an API key, so it must never travel in a
// URL (history, server logs, Referer), and here it stays in memory only.
// Third-party embeds never run in preview mode.

const STORAGE_KEY = 'hf_llm_config_v1'

export type LLMConfig = {
  mode: 'demo' | 'byok'
  provider: string
  model: string
  /** Display name of the model, denormalized for the TierChip. */
  modelName: string
  apiKey: string
  byokEmbeddings: boolean
  embedProvider: string
  embedModel: string
  embedApiKey: string
}

export const DEMO_CONFIG: LLMConfig = {
  mode: 'demo',
  provider: '',
  model: '',
  modelName: 'Free demo',
  apiKey: '',
  byokEmbeddings: false,
  embedProvider: '',
  embedModel: '',
  embedApiKey: '',
}

const PORTAL_ORIGIN = (import.meta.env.VITE_PORTAL_ORIGIN as string | undefined)?.replace(/\/+$/, '')

/** True only inside the portal's own live preview. */
export const IS_PORTAL_PREVIEW =
  new URLSearchParams(window.location.search).get('preview') === '1' &&
  window.parent !== window &&
  !!PORTAL_ORIGIN

let previewConfig: LLMConfig | null = null
const previewListeners = new Set<() => void>()

function asByokConfig(value: unknown): LLMConfig | null {
  const parsed = (value ?? {}) as Partial<LLMConfig>
  if (parsed.mode !== 'byok' || !parsed.provider || !parsed.apiKey) return null
  return { ...DEMO_CONFIG, ...parsed, mode: 'byok' }
}

/** Send to the portal, and to no other site that might frame this page. */
function postToPortal(type: string): void {
  if (IS_PORTAL_PREVIEW && PORTAL_ORIGIN) window.parent.postMessage({ type }, PORTAL_ORIGIN)
}

export function openModelStudio(): void {
  postToPortal('hf:open-model-studio')
}

if (IS_PORTAL_PREVIEW) {
  window.addEventListener('message', (event: MessageEvent) => {
    if (event.origin !== PORTAL_ORIGIN || event.source !== window.parent) return
    if (event.data?.type !== 'hf:llm-config') return
    previewConfig = asByokConfig(event.data.config)
    previewListeners.forEach((notify) => notify())
  })
  postToPortal('hf:llm-config-request')
}

export function loadLLMConfig(): LLMConfig {
  if (IS_PORTAL_PREVIEW) return previewConfig ?? DEMO_CONFIG

  try {
    return asByokConfig(JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null')) ?? DEMO_CONFIG
  } catch {
    return DEMO_CONFIG
  }
}

export function onLLMConfigChange(listener: () => void): () => void {
  const handler = (e: StorageEvent) => {
    if (e.key === null || e.key === STORAGE_KEY) listener()
  }
  window.addEventListener('storage', handler)
  previewListeners.add(listener)
  return () => {
    window.removeEventListener('storage', handler)
    previewListeners.delete(listener)
  }
}

/** The BYOK request headers for the current config ({} in demo mode). */
export function byokHeaders(): Record<string, string> {
  const config = loadLLMConfig()
  if (config.mode !== 'byok' || !config.apiKey) return {}
  const headers: Record<string, string> = {
    'X-LLM-Provider': config.provider,
    'X-LLM-Model': config.model,
    'X-LLM-Key': config.apiKey,
  }
  if (config.byokEmbeddings && config.embedProvider && config.embedApiKey) {
    headers['X-Embed-Provider'] = config.embedProvider
    headers['X-Embed-Model'] = config.embedModel
    headers['X-Embed-Key'] = config.embedApiKey
  }
  return headers
}

/** Deep-link back into the portal's Model Studio (hidden on external embeds —
 * only rendered when the widget detects it's running inside the portal preview
 * iframe, spec Req 3). */
export const MODEL_STUDIO_PATH = '/model-studio'
