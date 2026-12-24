import { useCallback, useEffect, useRef, useState } from 'react'
import { RecognitionImpl, recognitionErrorText, type Recognition } from './recognition'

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
        setError(recognitionErrorText(event.error))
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
