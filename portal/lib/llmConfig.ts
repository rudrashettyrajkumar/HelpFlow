// BYOK model configuration. The portal (Model Studio) writes it; the widget
// (widget/src/lib/llmConfig.ts) reads it. They are different origins, so the
// live preview hands it over with postMessage (components/WidgetEmbed.tsx).

const STORAGE_KEY = 'hf_llm_config_v1'
const CHANGE_EVENT = 'hf-llm-config-changed'

export type LLMConfig = {
  mode: 'demo' | 'byok'
  provider: string
  model: string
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

export function loadLLMConfig(): LLMConfig {
  if (typeof window === 'undefined') return DEMO_CONFIG
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEMO_CONFIG
    const parsed = JSON.parse(raw) as Partial<LLMConfig>
    if (parsed.mode !== 'byok' || !parsed.provider || !parsed.apiKey) return DEMO_CONFIG
    return { ...DEMO_CONFIG, ...parsed, mode: 'byok' }
  } catch {
    return DEMO_CONFIG
  }
}

export function saveLLMConfig(config: LLMConfig): void {
  if (config.mode === 'demo') {
    localStorage.removeItem(STORAGE_KEY)
  } else {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(config))
  }
  window.dispatchEvent(new Event(CHANGE_EVENT))
}

export function onLLMConfigChange(listener: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, listener)
  return () => window.removeEventListener(CHANGE_EVENT, listener)
}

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
