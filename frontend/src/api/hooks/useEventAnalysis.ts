import { useQuery } from '@tanstack/react-query'
import { ApiError } from '../client'
import { getEventAnalysis } from '../events'
import { queryKeys } from '../queryKeys'

/**
 * Kendiliğinden tekrar denenmeyen hatalar. 404: olay yok. 503: analiz üretilemiyor (asistan
 * kullanılamıyor). 504: 20 sn'de üretilemedi; tekrar bekleme 40 sn'yi geçerdi. Kullanıcı
 * "Tekrar dene" ile yeniden ister.
 */
const NO_RETRY_STATUSES = new Set([404, 503, 504])

/**
 * Olayın ajan analizi (Gözcü -> İSG Mevzuat -> Koordinatör). Backend ilk istekte üretip saklar
 * (20 sn'ye kadar sürebilir), sonraki istekler hemen döner.
 */
export function useEventAnalysis(id: number | null) {
  return useQuery({
    queryKey: queryKeys.events.analysis(id ?? -1),
    queryFn: ({ signal }) => getEventAnalysis(id!, signal),
    enabled: id !== null,
    retry: (count, error) =>
      !(error instanceof ApiError && NO_RETRY_STATUSES.has(error.status)) && count < 1,
  })
}
