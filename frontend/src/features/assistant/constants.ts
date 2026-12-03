/** Düğmenin `aria-controls`'u ile panelin `id`'si. */
export const ASSISTANT_PANEL_ID = 'assistant-panel'

/** Backend soruyu kırptıktan sonra 1–500 karakter kabul eder; uzunsa 422. */
export const ASSISTANT_QUERY_MAX_LENGTH = 500

/** Tasarımdaki öneri çipleri. */
export const ASSISTANT_SUGGESTIONS = [
  'Son bir saatte kaç ihlal oldu?',
  'Hangi kameralar çevrimiçi?',
  'Baret mevzuatı nedir?',
  'Açık olayı kapat',
] as const
