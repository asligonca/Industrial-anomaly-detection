import { delay } from 'msw'
import { hasFault } from './faults'
import { errorResponse } from './utils'

/** Backend Gemini'yi 20 sn bekler; mock `llm-timeout`'ta beklemeyi kısaltır. */
const LLM_TIMEOUT_DELAY_MS = 3_000

/**
 * Asistan ve analiz uçlarının Gemini hataları (backend `ASSISTANT_RESPONSES`): `llm-down`'da 503,
 * `llm-timeout`'ta bekleyip 504. Senaryo kapalıysa `null`.
 */
export async function llmFault(): Promise<Response | null> {
  if (hasFault('llm-down')) return errorResponse(503, 'Asistan şu anda kullanılamıyor')
  if (hasFault('llm-timeout')) {
    await delay(LLM_TIMEOUT_DELAY_MS)
    return errorResponse(504, 'Asistan zamanında yanıt vermedi')
  }
  return null
}
