import { camerasQuery } from '@/api/hooks/useCameras'
import { eventsQuery } from '@/api/hooks/useEvents'
import { OPEN_EVENTS_LIMIT } from '@/api/hooks/useOpenEvents'
import { navItems } from '@/components/layout/navItems'
import { cameraFocusState } from '@/features/live/cameraFocus'
import { cameraHighlights } from '@/features/live/cameraHighlights'
import { OPEN_STATUSES } from '@/lib/eventRules'
import { cameraCode, eventTypeLabel } from '@/lib/labels'
import { useAuthStore } from '@/store/auth'
import type { AssistantResponse } from '@/types'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import type { AssistantCommand } from './commands'

/**
 * Komutu uygular ve asistanın yanıtını döner (backend'in asistan yanıtıyla aynı şekil). Sayfa
 * açma dışında bir şey değiştirmez: "Son olayı üstlen" yalnızca onay kartı çıkarır.
 */
export function useAssistantCommands() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  return useCallback(
    async (command: AssistantCommand): Promise<AssistantResponse> => {
      switch (command.type) {
        case 'open_page': {
          const item = navItems.find(({ to }) => to === command.to)!
          if (item.role && item.role !== useAuthStore.getState().user?.role) {
            return { answer: `${item.label} sayfası yalnızca yöneticilere açık.`, actions: [] }
          }
          await navigate(item.to)
          return { answer: `${item.label} sayfası açıldı.`, actions: [] }
        }

        case 'open_camera': {
          const code = cameraCode(command.cameraId)
          const cameras = await queryClient.fetchQuery(camerasQuery)
          if (!cameras.some(({ id }) => id === command.cameraId)) {
            return { answer: `${code} kodlu kamera yok.`, actions: [] }
          }
          // Olaylar önbellekten değil: az önce kapanan olay açılmasın.
          const { items } = await queryClient.fetchQuery({
            ...eventsQuery({
              camera_id: command.cameraId,
              status: OPEN_STATUSES,
              limit: OPEN_EVENTS_LIMIT,
            }),
            staleTime: 0,
          })
          // Canlı izlemedeki kart hangi olaya gidiyorsa o: en önemli, eşitse en yeni.
          const highlight = cameraHighlights(items).get(command.cameraId)
          if (!highlight) {
            await navigate('/', { state: cameraFocusState(command.cameraId) })
            return {
              answer: `${code} kamerasında açık olay yok, canlı izlemede gösteriliyor.`,
              actions: [],
            }
          }
          const { event, others } = highlight
          await navigate(`/events/${event.id}`)
          const more = others > 0 ? ` Bu kamerada ${others} açık olay daha var.` : ''
          return {
            answer: `${code} kamerasının olayı açıldı: ${event.code}, ${eventTypeLabel(event.type)}.${more}`,
            actions: [],
          }
        }

        case 'claim_latest_event': {
          const { items } = await queryClient.fetchQuery({
            ...eventsQuery({ status: 'new', sort: '-created_at', limit: 1 }),
            staleTime: 0,
          })
          const event = items[0]
          if (!event) return { answer: 'İncelemeye alınacak yeni olay yok.', actions: [] }
          return {
            answer: `${event.code}: ${eventTypeLabel(event.type)}, ${event.camera.name}. İncelemeye alınsın mı?`,
            actions: [{ type: 'acknowledge_alarm', event_id: event.id }],
          }
        }
      }
    },
    [navigate, queryClient],
  )
}
