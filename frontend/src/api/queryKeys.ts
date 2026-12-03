import type { EventFilters, EventStatsRange } from '@/types'
import type { InvalidateQueryFilters } from '@tanstack/react-query'
import type { PageQuery } from './pageQuery'

/**
 * Sorgu anahtarları tek yerde. Hiyerarşik: ['events'] geçersiz kılınınca
 * ['events', 'list', ...] ['events', 'stats', ...], ['events', 'detail', id] ve
 * ['events', 'analysis', id] da yenilenir (analizi dışarıda bırakmak için `eventDataFilter`).
 */
export const queryKeys = {
  cameras: {
    all: ['cameras'] as const,
  },
  zones: {
    all: ['zones'] as const,
  },
  agents: {
    all: ['agents'] as const,
    status: ['agents', 'status'] as const,
  },
  users: {
    all: ['users'] as const,
    list: (page: PageQuery) => ['users', 'list', page] as const,
  },
  /** Her yazma işlemi (durum değişikliği, kamera, bölge, kullanıcı) bunu geçersiz kılar. */
  auditLogs: {
    all: ['audit-logs'] as const,
    list: (page: PageQuery) => ['audit-logs', 'list', page] as const,
  },
  events: {
    all: ['events'] as const,
    /** Tüm listeler (filtreden bağımsız). */
    lists: ['events', 'list'] as const,
    list: (filters: EventFilters) => ['events', 'list', filters] as const,
    detail: (id: number) => ['events', 'detail', id] as const,
    analysis: (id: number) => ['events', 'analysis', id] as const,
    /** Tüm istatistikler (aralıktan bağımsız). */
    allStats: ['events', 'stats'] as const,
    stats: (range: EventStatsRange) => ['events', 'stats', range] as const,
  },
}

/**
 * Olay sorgularının hepsi, ajan analizi hariç. Analiz bir kez üretilip saklanır, değişmez. İlk
 * üretimi 20 sn sürebilir: o sırada yenilemek süren isteği iptal edip üretimi baştan başlatırdı.
 */
export const eventDataFilter = {
  queryKey: queryKeys.events.all,
  predicate: (query) => query.queryKey[1] !== 'analysis',
} satisfies InvalidateQueryFilters
