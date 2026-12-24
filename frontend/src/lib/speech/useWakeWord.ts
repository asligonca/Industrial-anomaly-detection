import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { startWakeListener } from './wakeListener'

interface WakeWordOptions {
  /** Dinlensin mi. Mikrofon düğmesi kullanılırken ve asistan konuşurken `false` verilir. */
  active: boolean
  onWake: () => void
  onCommand: (text: string) => void
  /** Dinleme sürdürülemiyor (izin yok, mikrofon yok); ayar kapatılmalı. */
  onUnavailable: () => void
}

function subscribeVisibility(listener: () => void) {
  document.addEventListener('visibilitychange', listener)
  return () => document.removeEventListener('visibilitychange', listener)
}
const isVisible = () => document.visibilityState === 'visible'

/** "Hey SENTRA" ile uyandırma. Yalnızca sekme görünürken dinler. */
export function useWakeWord(options: WakeWordOptions) {
  const visible = useSyncExternalStore(subscribeVisibility, isVisible)
  const listening = options.active && visible
  /** Uyandıktan sonra duyulan metin; `null`: uyanmadı. */
  const [transcript, setTranscript] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const optionsRef = useRef(options)

  useEffect(() => {
    optionsRef.current = options
  })

  useEffect(() => {
    if (!listening) return
    const stop = startWakeListener({
      onWake: () => {
        setTranscript('')
        optionsRef.current.onWake()
      },
      onTranscript: setTranscript,
      onCommand: (text) => {
        setTranscript(null)
        optionsRef.current.onCommand(text)
      },
      onTimeout: () => setTranscript(null),
      onError: (message, fatal) => {
        setError(message)
        if (fatal) optionsRef.current.onUnavailable()
      },
    })
    return () => {
      stop()
      setTranscript(null)
    }
  }, [listening])

  return {
    /** Mikrofon şu an "Hey SENTRA"yı bekliyor ya da komutu dinliyor. */
    listening: listening && error === null,
    transcript,
    error,
    clearError: () => setError(null),
  }
}
