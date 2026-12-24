import type { EventFilters } from '@/types'
import { keepPreviousData, queryOptions, useQuery } from '@tanstack/react-query'
import { getEvents } from '../events'
import { queryKeys } from '../queryKeys'

/** Olay listesi sorgusu; bileşen dışında da (`queryClient.fetchQuery`) aynı önbellek kullanılır. */
export const eventsQuery = (filters: EventFilters = {}) =>
  queryOptions({
    queryKey: queryKeys.events.list(filters),
    queryFn: ({ signal }) => getEvents(filters, signal),
  })

export function useEvents(filters: EventFilters = {}) {
  return useQuery({
    ...eventsQuery(filters),
    // Sayfa/filtre değişince yeni veri gelene kadar eski liste ekranda kalır.
    placeholderData: keepPreviousData,
  })
}
