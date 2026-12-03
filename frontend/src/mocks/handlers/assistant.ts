import { isOpenStatus } from '@/lib/eventRules'
import { eventTypeLabel } from '@/lib/labels'
import type { AssistantResponse } from '@/types'
import { http, HttpResponse } from 'msw'
import { addAgentLog, cameraNameOf, cameraOnline, db } from '../db'
import { llmFault } from '../llm'
import type { EventRow } from '../rows'
import { apiPath, authed, errorResponse, invalidBody, readJsonObject } from '../utils'

const isOpen = (e: EventRow) => isOpenStatus(e.status)

const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString()

/** Tasarımdaki kurallar: sorgu küçük harfe çevrilir, ilk eşleşen kural yanıt verir. */
function respond(query: string): AssistantResponse {
  const text = query.toLocaleLowerCase('tr')

  if (/kapat/.test(text)) {
    // Sözleşme: asistan yalnızca önerir, olayı değiştirmez. Onaylanınca ön yüz
    // PATCH /events/{id}/status ile `reviewing` yapar (acknowledge_alarm). En yeni yeni olay.
    const event = db.events
      .filter((e) => e.status === 'new')
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
    if (!event) return { answer: 'İncelemeye alınacak yeni olay yok.', actions: [] }
    return {
      answer: `${event.code}: ${eventTypeLabel(event.type)}, ${cameraNameOf(event.camera_id)}. İncelemeye alınsın mı?`,
      actions: [{ type: 'acknowledge_alarm', event_id: event.id }],
    }
  }

  if (/mevzuat|madde|kkd|kanun/.test(text)) {
    return {
      answer:
        'Baret ve yelek eksikliği 6331 sayılı İSG Kanunu ve KKD Yönetmeliği kapsamındadır. ' +
        'İşveren, gerekli koruyucu donanımın kullanılmasını sağlamakla yükümlüdür.',
      actions: [],
    }
  }

  if (/kamera|çevrimdışı|aktif/.test(text)) {
    const states = db.cameras.map((c) => ({ name: c.name, online: cameraOnline(c) }))
    if (states.some((s) => s.online === null)) {
      return { answer: 'Dedektöre ulaşılamıyor; kameraların durumu bilinmiyor.', actions: [] }
    }
    const online = states.filter((s) => s.online).length
    const offline = states.filter((s) => !s.online).map((s) => s.name)
    return {
      answer: `${online} kamera çevrimiçi. Çevrimdışı: ${offline.length ? offline.join(', ') : 'yok'}.`,
      actions: [],
    }
  }

  if (/ihlal|olay|kaç|son/.test(text)) {
    const todays = db.events.filter((e) => isToday(e.created_at))
    const open = todays.filter(isOpen)
    const summary = `Bugün ${todays.length} olay kaydedildi, ${open.length} tanesi açık`
    if (/saat/.test(text)) {
      const hourAgo = Date.now() - 60 * 60 * 1000
      const lastHour = db.events.filter((e) => new Date(e.created_at).getTime() >= hourAgo)
      const head = lastHour.length
        ? `Son bir saatte ${lastHour.length} ihlal kaydedildi.`
        : 'Son bir saatte ihlal kaydedilmedi.'
      return { answer: `${head} ${summary}.`, actions: [] }
    }
    const list = open
      .map((e) => `${eventTypeLabel(e.type)} (${cameraNameOf(e.camera_id)})`)
      .join(', ')
    return { answer: `${summary}${list ? `: ${list}` : ''}.`, actions: [] }
  }

  return {
    answer: 'Bunu anlayamadım. Olaylar, kameralar veya mevzuat hakkında sorabilirsiniz.',
    actions: [],
  }
}

/** Backend `ASSISTANT_RATE_LIMIT_PER_MINUTE` varsayılanı: kullanıcı başına son 60 sn'de 10 soru. */
const RATE_LIMIT = 10
const RATE_WINDOW_MS = 60_000
const QUERY_MAX_LENGTH = 500

/** Kullanıcı id -> sayılan soruların zamanı (backend'deki kayan pencere). */
const hits = new Map<number, number[]>()

/** Sınır dolmadıysa soruyu sayar ve null döner; dolduysa beklenecek saniye. Reddedilen sayılmaz. */
function hitRateLimit(userId: number): number | null {
  const now = Date.now()
  const recent = (hits.get(userId) ?? []).filter((at) => at > now - RATE_WINDOW_MS)
  hits.set(userId, recent)
  if (recent.length >= RATE_LIMIT) {
    return Math.max(1, Math.ceil((recent[0]! + RATE_WINDOW_MS - now) / 1000))
  }
  recent.push(now)
  return null
}

export const assistantHandlers = [
  http.post(
    apiPath('/assistant/query'),
    authed(async ({ request, user }) => {
      // Backend gibi gövde önce doğrulanır: 422 sınıra sayılmaz, 503 / 504 sayılır.
      const body = await readJsonObject(request)
      if (!body) return invalidBody()
      const query = typeof body.query === 'string' ? body.query.trim() : ''
      if (!query || query.length > QUERY_MAX_LENGTH) {
        return errorResponse(422, `Soru 1–${QUERY_MAX_LENGTH} karakter olmalı`)
      }
      const retryAfter = hitRateLimit(user.id)
      if (retryAfter !== null) {
        return HttpResponse.json(
          { detail: `Çok fazla soru sordunuz; ${retryAfter} saniye sonra tekrar deneyin` },
          { status: 429, headers: { 'Retry-After': String(retryAfter) } },
        )
      }
      const fault = await llmFault()
      if (fault) return fault

      const result = respond(query)
      addAgentLog(user, query, result.answer)
      return HttpResponse.json(result)
    }),
  ),
]
