import { queryOptions, useQuery } from '@tanstack/react-query'
import { getCameras } from '../cameras'
import { queryKeys } from '../queryKeys'

/**
 * Kameraların `online` durumu dedektörden okunur ve değişebilir: liste bu aralıkla yeniden çekilir
 * (sekme arka plandayken çekilmez). Backend durumu ~5 sn önbellekler.
 */
const ONLINE_REFETCH_MS = 30_000

/** Kamera listesi sorgusu; bileşen dışında da (`queryClient.fetchQuery`) aynı önbellek kullanılır. */
export const camerasQuery = queryOptions({
  queryKey: queryKeys.cameras.all,
  queryFn: async ({ signal }) => (await getCameras(signal)).items,
})

export function useCameras() {
  return useQuery({ ...camerasQuery, refetchInterval: ONLINE_REFETCH_MS })
}
