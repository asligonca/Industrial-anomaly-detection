import { IconButton } from '@/components/ui/Button'
import { CloseIcon, MicIcon } from '@/components/ui/icons'
import { chipClass } from '@/components/ui/chipStyles'
import { inputClass } from '@/components/ui/inputStyles'
import { Switch } from '@/components/ui/Switch'
import { prepareVoice, speechSupported, stopSpeech } from '@/lib/speech/player'
import { voiceDownloadText } from '@/lib/speech/speechText'
import { useVoiceDownload } from '@/lib/speech/useSpeech'
import { useSpeechRecognition } from '@/lib/speech/useSpeechRecognition'
import { textAfterWakeWord } from '@/lib/speech/wakeWord'
import { useAssistantStore } from '@/store/assistant'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { AssistantMessageItem } from './AssistantMessageItem'
import { ASSISTANT_PANEL_ID, ASSISTANT_QUERY_MAX_LENGTH, ASSISTANT_SUGGESTIONS } from './constants'
import type { AssistantChat } from './useAssistantChat'

/** "Hey SENTRA" ayarı ve durumu; dinleme `AssistantDock`'ta (panel kapalıyken de sürer). */
interface WakeWordControls {
  enabled: boolean
  setEnabled: (enabled: boolean) => void
  /** Söz duyulduktan sonra söylenen; `null`: söz bekleniyor. */
  transcript: string | null
  error: string | null
}

interface AssistantPanelProps {
  chat: AssistantChat
  onClose: () => void
  /** Mikrofon düğmesiyle dinleme başladı / bitti. */
  onListeningChange: (listening: boolean) => void
  /** Tarayıcı ses tanımayı desteklemiyorsa `undefined`: anahtar gizlenir. */
  wakeWord: WakeWordControls | undefined
}

/**
 * Sesli asistan paneli: sağ altta, düğmenin üstünde (dar ekranda tam genişlik). Açılınca odak
 * metin alanına gelir; × kapatır, Escape'i `AssistantDock` dinler (odağı düğmeye geri vermek
 * `onClose`'un işi).
 * Modal değil: arkadaki sayfa kullanılabilir kalır.
 */
export function AssistantPanel({
  chat,
  onClose,
  onListeningChange,
  wakeWord,
}: AssistantPanelProps) {
  const messages = useAssistantStore((s) => s.messages)
  const voiceEnabled = useAssistantStore((s) => s.voiceEnabled)
  const setVoiceEnabled = useAssistantStore((s) => s.setVoiceEnabled)
  const { ask, pending, approve, dismiss, stopSpeaking } = chat
  const download = useVoiceDownload()
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)

  // Yanıt beklenirken gelen sesli soru kaybolmasın: metin alanına yazılır, kullanıcı gönderir.
  const recognition = useSpeechRecognition((said) => {
    // Alışkanlıkla düğmeye basıp "Hey SENTRA, ..." diyen de olur: söz soruya karışmasın.
    const text = textAfterWakeWord(said) || said
    if (pending) setDraft(text)
    else ask(text)
  })

  const { listening } = recognition
  useEffect(() => {
    onListeningChange(listening)
    return () => onListeningChange(false)
  }, [listening, onListeningChange])

  // Panel açılınca odak metin alanına. Sesle açıldıysa ve kullanıcı o sırada başka bir alana
  // yazıyorsa odağı alınmaz.
  useEffect(() => {
    if (!document.activeElement?.matches('input, textarea, select')) inputRef.current?.focus()
  }, [])

  // Panel kapanınca asistan susar.
  useEffect(() => stopSpeaking, [stopSpeaking])

  // Sesli yanıt açıksa model şimdiden insin; ilk yanıt beklemesin.
  useEffect(() => {
    if (voiceEnabled && speechSupported) void prepareVoice()
  }, [voiceEnabled])

  // Yeni mesajda en alta kaydır.
  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [messages.length, pending, listening, wakeWord?.transcript])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (pending) return
    ask(draft)
    setDraft('')
  }

  const toggleListening = () => {
    if (recognition.listening) {
      recognition.stop()
      return
    }
    if (pending) return
    // Mikrofon hiçbir okumayı duymasın: asistanınki de, sayfadaki sesli özet de durur.
    stopSpeech()
    recognition.start()
  }

  // Onay düğmeleri kalkınca odak `body`'ye düşer; kullanıcı başka yere geçmediyse metin alanına.
  const refocusInput = () => {
    if (!document.activeElement || document.activeElement === document.body) {
      inputRef.current?.focus()
    }
  }

  const toggleVoice = () => {
    if (voiceEnabled) stopSpeaking()
    setVoiceEnabled(!voiceEnabled)
  }

  const subtitle = download !== null ? voiceDownloadText(download) : 'Eller serbest · Türkçe'

  return (
    <section
      id={ASSISTANT_PANEL_ID}
      role="dialog"
      aria-labelledby="assistant-title"
      className="fixed inset-x-4 bottom-24 z-30 flex h-[520px] max-h-[calc(100dvh-120px)] flex-col overflow-hidden rounded-card border border-zinc-200 bg-white shadow-popover sm:inset-x-auto sm:right-6 sm:w-[380px]"
    >
      <header className="flex items-center justify-between gap-3 border-b border-zinc-100 py-4 pr-3 pl-5">
        <div className="min-w-0">
          <h2 id="assistant-title" className="text-[15px] font-semibold">
            Sesli asistan
          </h2>
          <p className="text-xs text-zinc-500">{subtitle}</p>
        </div>
        <div className="flex items-center gap-1">
          {speechSupported && (
            <IconButton
              onClick={toggleVoice}
              aria-pressed={voiceEnabled}
              label="Yanıtları sesli oku"
              title={voiceEnabled ? 'Sesli yanıt açık' : 'Sesli yanıt kapalı'}
            >
              <SpeakerIcon muted={!voiceEnabled} />
            </IconButton>
          )}
          <IconButton onClick={onClose} label="Asistanı kapat">
            <CloseIcon />
          </IconButton>
        </div>
      </header>

      {/* `role="log"` liste öğesine konamaz (liste anlamı kaybolur): saran kutuda. */}
      <div
        ref={listRef}
        role="log"
        aria-live="polite"
        aria-label="Konuşma"
        className="flex-1 overflow-y-auto p-5"
      >
        <ol className="flex flex-col gap-3">
          {messages.map((message) => (
            <AssistantMessageItem
              key={message.id}
              message={message}
              onApprove={(ref, proposal) => void approve(ref, proposal).then(refocusInput)}
              onDismiss={(ref) => {
                dismiss(ref)
                inputRef.current?.focus()
              }}
            />
          ))}
          {pending && (
            <li className="self-start rounded-xl bg-zinc-100 px-3.5 py-2.5 text-sm text-zinc-500">
              Yanıtlanıyor…
            </li>
          )}
          {(listening || wakeWord?.transcript != null) && (
            <li className="self-end text-right text-[13px] text-danger">
              Dinleniyor…{wakeWord?.transcript && ` ${wakeWord.transcript}`}
            </li>
          )}
        </ol>
      </div>

      <div className="flex flex-col gap-3 border-t border-zinc-100 px-4 py-3">
        <div role="group" aria-label="Önerilen sorular" className="flex flex-wrap gap-2">
          {ASSISTANT_SUGGESTIONS.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              aria-disabled={pending || undefined}
              onClick={() => ask(suggestion)}
              className={chipClass('sm')}
            >
              {suggestion}
            </button>
          ))}
        </div>

        <form onSubmit={submit} className="flex gap-2">
          <input
            ref={inputRef}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={ASSISTANT_QUERY_MAX_LENGTH}
            placeholder="Bir şey sorun"
            aria-label="Asistana sorun"
            enterKeyHint="send"
            autoComplete="off"
            className={inputClass('md', 'min-w-0 flex-1')}
          />
          {recognition.supported && (
            <IconButton
              onClick={toggleListening}
              // Yanıt beklenirken yeni soru sorulamaz; dinleme sürüyorsa durdurulabilir.
              aria-disabled={(pending && !recognition.listening) || undefined}
              aria-pressed={recognition.listening}
              label={recognition.listening ? 'Dinlemeyi durdur' : 'Sesle sor'}
              variant={recognition.listening ? 'alert' : 'outline'}
              size="md"
            >
              <MicIcon size={18} />
            </IconButton>
          )}
        </form>
        {recognition.error && (
          <p role="alert" className="text-[13px] text-danger">
            {recognition.error}
          </p>
        )}

        {wakeWord && (
          <div className="flex items-center justify-between gap-3 border-t border-zinc-100 pt-3">
            <div className="min-w-0">
              <p className="text-[13px] font-medium">“Hey SENTRA” ile uyandır</p>
              <p id="wake-word-note" className="text-xs text-zinc-500">
                {wakeWord.enabled
                  ? 'Mikrofon sürekli açık; ses Google’a gönderiliyor.'
                  : 'Açınca mikrofon sürekli dinler, ses Google’a gönderilir.'}
              </p>
              {wakeWord.error && (
                <p role="alert" className="text-xs text-danger">
                  {wakeWord.error}
                </p>
              )}
            </div>
            <Switch
              checked={wakeWord.enabled}
              onCheckedChange={wakeWord.setEnabled}
              aria-label="“Hey SENTRA” ile uyandır"
              aria-describedby="wake-word-note"
            />
          </div>
        )}
      </div>
    </section>
  )
}

function SpeakerIcon({ muted }: { muted: boolean }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M11 5 6 9H3v6h3l5 4z" />
      {muted ? (
        <path d="m16 9 5 6M21 9l-5 6" />
      ) : (
        <path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />
      )}
    </svg>
  )
}
