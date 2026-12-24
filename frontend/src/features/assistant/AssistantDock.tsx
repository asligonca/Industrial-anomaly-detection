import { playChime } from '@/lib/speech/chime'
import { stopSpeech } from '@/lib/speech/player'
import { RecognitionImpl } from '@/lib/speech/recognition'
import { useSpeaking } from '@/lib/speech/useSpeech'
import { useWakeWord } from '@/lib/speech/useWakeWord'
import { useAssistantStore } from '@/store/assistant'
import { useUiStore } from '@/store/ui'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AssistantButton } from './AssistantButton'
import { AssistantPanel } from './AssistantPanel'
import { useAssistantChat } from './useAssistantChat'

/**
 * Escape'i önce alması gereken açık pencere ya da menü. `:popover-open` desteklemeyen tarayıcıda
 * (Firefox < 125, Safari < 17) seçici SyntaxError atar; o tarayıcılarda yalnızca `<dialog>`a bakılır.
 */
const OVERLAY_SELECTOR =
  typeof CSS !== 'undefined' && CSS.supports('selector(:popover-open)')
    ? 'dialog[open], :popover-open'
    : 'dialog[open]'

/**
 * Asistan düğmesi ve paneli. Panel kapanınca odak düğmeye elle verilir: panel içeriği kalkınca
 * odak `body`'ye düşer, tarayıcı geri vermez (FE-9 `Dialog` dersi).
 * Escape panel açıkken sayfanın her yerinde paneli kapatır; ama önce açık pencere (`<dialog>`) ya
 * da menü (popover) varsa Escape onlarındır, panel kapanmaz.
 * "Hey SENTRA" açıksa panel kapalıyken de dinlenir: söz duyulunca panel açılır, sonrası komuttur.
 */
export function AssistantDock() {
  const open = useUiStore((s) => s.assistantOpen)
  const toggle = useUiStore((s) => s.toggleAssistant)
  const close = useUiStore((s) => s.closeAssistant)
  const openPanel = useUiStore((s) => s.openAssistant)
  const wakeWordEnabled = useAssistantStore((s) => s.wakeWordEnabled)
  const setWakeWordEnabled = useAssistantStore((s) => s.setWakeWordEnabled)
  const chat = useAssistantChat()
  const speaking = useSpeaking()
  /** Paneldeki mikrofon düğmesiyle dinleniyor. */
  const [micInUse, setMicInUse] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)

  const wake = useWakeWord({
    // Mikrofon tek: düğmeyle dinlenirken ya da asistan konuşurken (kendi sesini duyar) beklenir.
    active: wakeWordEnabled && !micInUse && !chat.pending && !speaking,
    onWake: () => {
      stopSpeech()
      if (useAssistantStore.getState().voiceEnabled) playChime()
      openPanel()
    },
    onCommand: chat.ask,
    onUnavailable: () => setWakeWordEnabled(false),
  })

  const closePanel = useCallback(() => {
    close()
    buttonRef.current?.focus()
  }, [close])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      if (document.querySelector(OVERLAY_SELECTOR)) return
      closePanel()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, closePanel])

  return (
    <>
      <AssistantButton
        ref={buttonRef}
        open={open}
        onToggle={toggle}
        wakeWordListening={wake.listening}
      />
      {open && (
        <AssistantPanel
          chat={chat}
          onClose={closePanel}
          onListeningChange={setMicInUse}
          wakeWord={
            RecognitionImpl && {
              enabled: wakeWordEnabled,
              setEnabled: (enabled) => {
                wake.clearError()
                setWakeWordEnabled(enabled)
              },
              transcript: wake.transcript,
              error: wake.error,
            }
          }
        />
      )}
    </>
  )
}
