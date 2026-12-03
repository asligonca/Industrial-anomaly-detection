/**
 * Mock modda gerçek backend'in hata durumlarını denemek için açılıp kapanan senaryolar.
 * Başlangıç değeri `.env`'deki `VITE_MOCK_FAULTS` (virgülle ayrılmış), geliştirmede konsoldan da
 * değiştirilebilir: `__mockFault('llm-down', true)`.
 *
 * - `detector-down`: dedektöre ulaşılamıyor. Kameralarda `online: null`, akış 503, Gözcü `down`.
 * - `llm-down`: Gemini kullanılamıyor (anahtar yok). Asistan ve analiz 503, Mevzuat ve Koordinatör
 *   `down`.
 * - `llm-timeout`: Gemini yanıt vermiyor. Asistan ve analiz bir süre bekleyip 504.
 */
const FAULTS = ['detector-down', 'llm-down', 'llm-timeout'] as const

export type MockFault = (typeof FAULTS)[number]

const isFault = (value: string): value is MockFault => (FAULTS as readonly string[]).includes(value)

function initialFaults(): Set<MockFault> {
  const names = (import.meta.env.VITE_MOCK_FAULTS ?? '')
    .split(',')
    .map((name) => name.trim())
    .filter(Boolean)
  const unknown = names.filter((name) => !isFault(name))
  if (unknown.length > 0) {
    console.warn(`[mock] Bilinmeyen VITE_MOCK_FAULTS: ${unknown.join(', ')}. Geçerli: ${FAULTS}`)
  }
  return new Set(names.filter(isFault))
}

const active = initialFaults()

export const hasFault = (fault: MockFault) => active.has(fault)

/** Senaryoyu açar / kapatır; açık senaryoların listesini döner. */
export function setFault(fault: string, on: boolean): MockFault[] {
  if (!isFault(fault)) throw new Error(`Bilinmeyen senaryo: ${fault}. Geçerli: ${FAULTS}`)
  if (on) active.add(fault)
  else active.delete(fault)
  return [...active]
}
