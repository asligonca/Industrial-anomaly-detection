import { useCallback, useEffect, useRef, useState } from 'react'

/** TypeScript'in DOM tiplerinde `SpeechRecognition` yok; kullandığımız kadarı. */
interface Recognition {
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

const RecognitionImpl: RecognitionConstructor | undefined =
  speechWindow?.SpeechRecognition ?? speechWindow?.webkitSpeechRecognition

const errorMessages: Partial<Record<SpeechRecognitionErrorCode, string>> = {
  'no-speech': 'Ses algılanmadı. Tekrar deneyin.',
  'audio-capture': 'Mikrofon bulunamadı.',
  'not-allowed': 'Mikrofon izni verilmedi. Tarayıcı ayarlarından izin verin ya da yazarak sorun.',
  'service-not-allowed': 'Ses tanıma bu tarayıcıda kapalı. Yazarak sorabilirsiniz.',
  network: 'Ses tanıma için internet bağlantısı gerekiyor. Yazarak sorabilirsiniz.',
}

/**
 * Konuşmayı metne çevirir (Web Speech API, tr-TR). Tek cümle dinler; dinleme bitince `onResult`'u
 * cümlenin tamamıyla bir kez çağırır. Desteklenmeyen tarayıcıda `supported: false` (mikrofon düğmesi gizlenir).
 * Not: Chrome sesi tanıma için Google sunucularına gönderir.
 */
export function useSpeechRecognition(onResult: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const recognition = useRef<Recognition | null>(null)
  const onResultRef = useRef(onResult)

  useEffect(() => {
    onResultRef.current = onResult
  })

  const start = useCallback(() => {
    if (!RecognitionImpl || recognition.current) return
    const r = new RecognitionImpl()
    r.lang = 'tr-TR'
    r.continuous = false
    r.interimResults = false
    r.maxAlternatives = 1
    // Chrome `interimResults: false` iken de yarım metin verebiliyor ("Kamer", ardından "Kamera
    // 2'yi aç"). Son metin tutulur, dinleme bitince bir kez iletilir.
    let transcript = ''
    r.onresult = (event) => {
      transcript = Array.from(event.results, (result) => result[0]?.transcript.trim() ?? '')
        .join(' ')
        .trim()
    }
    r.onerror = (event) => {
      if (event.error !== 'aborted') {
        setError(errorMessages[event.error] ?? 'Ses tanınamadı. Tekrar deneyin.')
      }
    }
    r.onend = () => {
      // Bileşen kalktıysa ref boştur: sonuç iletilmez.
      const active = recognition.current === r
      if (active) recognition.current = null
      setListening(false)
      if (active && transcript) onResultRef.current(transcript)
    }
    recognition.current = r
    setError(null)
    setListening(true)
    try {
      r.start()
    } catch {
      recognition.current = null
      setListening(false)
      setError('Ses tanıma başlatılamadı.')
    }
  }, [])

  const stop = useCallback(() => recognition.current?.stop(), [])

  // Bileşen kalkınca dinleme sürmesin.
  useEffect(
    () => () => {
      const r = recognition.current
      recognition.current = null
      r?.abort()
    },
    [],
  )

  return { supported: Boolean(RecognitionImpl), listening, error, start, stop }
}
