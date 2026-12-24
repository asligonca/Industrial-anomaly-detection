/** TypeScript'in DOM tiplerinde `SpeechRecognition` yok; kullandığımız kadarı. */
export interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  maxAlternatives: number
  onresult: ((event: SpeechRecognitionEvent) => void) | null
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type RecognitionConstructor = new () => Recognition

/** Chrome / Safari `webkit` önekiyle sunar. Tip tanımlarında yok: tek yerde daraltılır. */
const speechWindow =
  typeof window === 'undefined'
    ? undefined
    : (window as unknown as Record<string, RecognitionConstructor | undefined>)

export const RecognitionImpl: RecognitionConstructor | undefined =
  speechWindow?.SpeechRecognition ?? speechWindow?.webkitSpeechRecognition

const errorMessages: Partial<Record<SpeechRecognitionErrorCode, string>> = {
  'no-speech': 'Ses algılanmadı. Tekrar deneyin.',
  'audio-capture': 'Mikrofon bulunamadı.',
  'not-allowed': 'Mikrofon izni verilmedi. Tarayıcı ayarlarından izin verin ya da yazarak sorun.',
  'service-not-allowed': 'Ses tanıma bu tarayıcıda kapalı. Yazarak sorabilirsiniz.',
  network: 'Ses tanıma için internet bağlantısı gerekiyor. Yazarak sorabilirsiniz.',
}

export const recognitionErrorText = (code: SpeechRecognitionErrorCode) =>
  errorMessages[code] ?? 'Ses tanınamadı. Tekrar deneyin.'
