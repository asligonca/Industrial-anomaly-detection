import { ApiError, isConflict } from '@/api/client'
import { useAssistantQuery } from '@/api/hooks/useAssistantQuery'
import { useUpdateEventStatus } from '@/api/hooks/useUpdateEventStatus'
import { assistantActions } from '@/lib/eventRules'
import { eventCode } from '@/lib/labels'
import { useSpeech } from '@/lib/speech/useSpeech'
import { useAssistantStore, type AssistantProposal, type ProposalRef } from '@/store/assistant'
import { useUiStore } from '@/store/ui'
import type { AssistantAction } from '@/types'
import { useCallback, useState } from 'react'
import { parseAssistantCommand } from './commands'
import { ASSISTANT_QUERY_MAX_LENGTH } from './constants'
import { useAssistantCommands } from './useAssistantCommands'

/** Sorunun yanıtı alınamadığında asistanın balonu (ve sesli okuması). */
function askErrorText(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 0:
        return 'Sunucuya ulaşılamadı. Bağlantıyı kontrol edip tekrar deneyin.'
      // Dakikalık soru sınırı. `detail` kaç saniye bekleneceğini söyler (`Retry-After` başlığı
      // CORS'ta açık olmadığından tarayıcıdan okunamıyor).
      case 429:
        return error.message.replace(/\.?$/, '.')
      case 422:
        return `Soru boş olamaz ve en fazla ${ASSISTANT_QUERY_MAX_LENGTH} karakter olabilir.`
      case 503:
        return 'Asistan şu anda kullanılamıyor.'
      case 504:
        return 'Yanıt zaman aşımına uğradı, tekrar deneyin.'
    }
  }
  return 'Asistana ulaşılamadı. Biraz sonra tekrar deneyin.'
}

/**
 * Asistan konuşmasının mantığı: soru gönder, yanıtı ekle ve (açıksa) sesli oku, öneriyi onayla.
 * Metin bir komutsa ("Olaylar sayfasını aç") backend'e gitmez, ön yüzde uygulanır.
 * Öneri yalnızca kullanıcı onaylarsa uygulanır (`PATCH /events/{id}/status`).
 */
export function useAssistantChat() {
  const query = useAssistantQuery()
  const updateStatus = useUpdateEventStatus()
  const runCommand = useAssistantCommands()
  const [commandRunning, setCommandRunning] = useState(false)
  const { speak, stop } = useSpeech()
  const addMessage = useAssistantStore((s) => s.addMessage)
  const setProposalState = useAssistantStore((s) => s.setProposalState)

  /** Panel kapandıktan sonra okunmaz (okumayı durduracak kimse kalmaz). */
  const say = useCallback(
    (text: string) => {
      const { voiceEnabled } = useAssistantStore.getState()
      if (voiceEnabled && useUiStore.getState().assistantOpen) void speak(text)
    },
    [speak],
  )

  const reply = useCallback(
    (text: string, actions?: AssistantAction[]) => {
      addMessage('bot', text, actions)
      say(text)
    },
    [addMessage, say],
  )

  const { mutateAsync: askAsync } = query
  const pending = query.isPending || commandRunning
  const ask = useCallback(
    (raw: string) => {
      const text = raw.trim()
      if (!text || pending) return
      stop()
      addMessage('user', text)
      const command = parseAssistantCommand(text)
      if (command) {
        setCommandRunning(true)
        runCommand(command)
          .then(
            (result) => reply(result.answer, result.actions),
            () => reply('Komut uygulanamadı. Bağlantıyı kontrol edip tekrar deneyin.'),
          )
          .finally(() => setCommandRunning(false))
        return
      }
      askAsync(text).then(
        (response) => reply(response.answer, response.actions),
        (error: unknown) => reply(askErrorText(error)),
      )
    },
    [addMessage, askAsync, pending, reply, runCommand, stop],
  )

  const { mutateAsync: updateAsync } = updateStatus
  const approve = useCallback(
    async (ref: ProposalRef, proposal: AssistantProposal) => {
      const action = assistantActions[proposal.type]
      const code = eventCode(proposal.event_id)
      setProposalState(ref, 'saving')
      try {
        await updateAsync({
          id: proposal.event_id,
          status: action.status,
          note: 'Sesli asistan önerisi onaylandı',
        })
        // Sonuç önerinin altında yazar; ayrıca balon eklenmez, yalnızca okunur.
        setProposalState(ref, 'done')
        say(`${code} ${action.done}.`)
      } catch (error) {
        const stale = isConflict(error)
        setProposalState(ref, stale ? 'stale' : 'failed')
        say(
          stale
            ? `${code} durumu bu arada değişmiş; öneri uygulanmadı.`
            : `${code} kaydedilemedi. Tekrar deneyin.`,
        )
      }
    },
    [say, setProposalState, updateAsync],
  )

  const dismiss = useCallback(
    (ref: ProposalRef) => setProposalState(ref, 'dismissed'),
    [setProposalState],
  )

  /** `stopSpeaking`: yalnızca asistanın kendi okumasını durdurur. */
  return { ask, pending, approve, dismiss, stopSpeaking: stop }
}

export type AssistantChat = ReturnType<typeof useAssistantChat>
