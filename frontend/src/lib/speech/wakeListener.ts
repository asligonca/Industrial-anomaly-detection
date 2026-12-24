import { RecognitionImpl, recognitionErrorText, type Recognition } from './recognition'
import { textAfterWakeWord } from './wakeWord'

/** Uyandıktan sonra hiç konuşulmazsa beklemeye dönme süresi. */
const AWAKE_TIMEOUT_MS = 8_000
/**
 * Metin bu süre değişmezse komut bitmiş sayılır. Chrome kesinleşti dediği metni de sonradan
 * uzatabiliyor; bu yüzden kesin sonuçta da kısa bir süre beklenir.
 */
const SETTLE_FINAL_MS = 700
const SETTLE_INTERIM_MS = 1_800

/** Chrome oturumu kendisi kapatır (sessizlik, süre sınırı): yeniden açma aralığı, hatada uzar. */
const RESTART_MS = 250
const RESTART_MAX_MS = 30_000

/** Yeniden denemenin işe yaramadığı hatalar: dinleme kapanır. */
const FATAL_ERRORS: SpeechRecognitionErrorCode[] = [
  'not-allowed',
  'service-not-allowed',
  'audio-capture',
  'language-not-supported',
]

export interface WakeHandlers {
  /** "Hey SENTRA" duyuldu; komut bekleniyor. */
  onWake: () => void
  /** Uyandıktan sonra o ana kadar duyulan metin (ekranda göstermek için). */
  onTranscript: (text: string) => void
  /** Komut bitti. */
  onCommand: (text: string) => void
  /** Komut söylenmedi; yeniden "Hey SENTRA" bekleniyor. */
  onTimeout: () => void
  /** `null`: hata geçti. `fatal`: dinleme durdu, yeniden denenmez. */
  onError: (message: string | null, fatal: boolean) => void
}

/**
 * Sürekli dinler, "Hey SENTRA" duyunca sonrasını komut olarak iletir. Uyanmadan önce duyulan
 * hiçbir metin dışarı verilmez. Komut aynı oturumda dinlenir: arada mikrofon kapanıp ilk kelime
 * kaçmasın. Dönen işlev dinlemeyi durdurur.
 * Not: Chrome sesi tanıma için Google sunucularına gönderir; dinleme sürdükçe ses gider.
 */
export function startWakeListener(handlers: WakeHandlers): () => void {
  let recognition: Recognition | null = null
  let restartTimer: ReturnType<typeof setTimeout> | undefined
  let settleTimer: ReturnType<typeof setTimeout> | undefined
  let restartDelay = RESTART_MS
  let stopped = false

  let awake = false
  /** Bu oturumda uyandırma sözünün geçtiği sonuç; söz önceki oturumda geçtiyse `null`. */
  let wakeIndex: number | null = null
  /** Komut sürerken kapanan oturumda duyulan kısım. */
  let carried = ''
  let command = ''

  const sleep = () => {
    clearTimeout(settleTimer)
    awake = false
    wakeIndex = null
    carried = command = ''
  }

  const settle = () => {
    const text = command
    sleep()
    // Oturumun eski metni yeni komuta karışmasın: oturum kapanır, `onend` yenisini açar.
    recognition?.abort()
    if (text) handlers.onCommand(text)
    else handlers.onTimeout()
  }

  const waitFor = (ms: number) => {
    clearTimeout(settleTimer)
    settleTimer = setTimeout(settle, ms)
  }

  const hear = (event: SpeechRecognitionEvent) => {
    const textFrom = (index: number) =>
      Array.from(event.results)
        .slice(index)
        .map((result) => result[0]?.transcript.trim() ?? '')
        .join(' ')
        .trim()

    let heard: string
    if (!awake) {
      // "Hey" ile "SENTRA" ayrı sonuçlara bölünebilir: bir önceki sonuç da katılır.
      const index = Math.max(0, event.resultIndex - 1)
      const rest = textAfterWakeWord(textFrom(index))
      if (rest === null) return
      awake = true
      wakeIndex = index
      heard = rest
      handlers.onWake()
      waitFor(AWAKE_TIMEOUT_MS)
    } else {
      const text = textFrom(wakeIndex ?? 0)
      // Ara sonuç sonradan "hey santa ..." diye düzeltilebilir: o zaman ilk iki kelime atılır.
      heard =
        textAfterWakeWord(text) ?? (wakeIndex === null ? text : text.replace(/^\S+\s*\S*\s*/, ''))
    }

    command = `${carried} ${heard}`.trim()
    handlers.onTranscript(command)
    if (!command) return
    const last = event.results[event.results.length - 1]
    waitFor(last?.isFinal ? SETTLE_FINAL_MS : SETTLE_INTERIM_MS)
  }

  const listen = () => {
    if (!RecognitionImpl || stopped) return
    const r = new RecognitionImpl()
    r.lang = 'tr-TR'
    r.continuous = true
    r.interimResults = true
    r.maxAlternatives = 1
    r.onresult = (event) => {
      if (stopped) return
      restartDelay = RESTART_MS
      handlers.onError(null, false)
      hear(event)
    }
    r.onerror = (event) => {
      if (stopped) return
      // Sessizlik olağan (hizmete ulaşılıyor demek); `onend` yeniden açar.
      if (event.error === 'no-speech') {
        restartDelay = RESTART_MS
        handlers.onError(null, false)
        return
      }
      if (FATAL_ERRORS.includes(event.error)) {
        stop()
        handlers.onError(recognitionErrorText(event.error), true)
        return
      }
      // Kendi kapattığımız ya da başka bir dinlemenin kestiği oturum: hata değil.
      if (event.error === 'aborted') return
      restartDelay = Math.min(RESTART_MAX_MS, Math.max(1_000, restartDelay * 2))
      handlers.onError(recognitionErrorText(event.error), false)
    }
    r.onend = () => {
      if (stopped || recognition !== r) return
      recognition = null
      carried = command
      wakeIndex = null
      restartTimer = setTimeout(listen, restartDelay)
    }
    recognition = r
    try {
      r.start()
    } catch {
      stop()
      handlers.onError('Ses tanıma başlatılamadı.', true)
    }
  }

  const stop = () => {
    stopped = true
    clearTimeout(restartTimer)
    clearTimeout(settleTimer)
    recognition?.abort()
    recognition = null
  }

  listen()
  return stop
}
