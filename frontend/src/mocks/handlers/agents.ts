import { isSameDay } from '@/lib/format'
import type { AgentsStatus } from '@/types'
import { http, HttpResponse } from 'msw'
import { cameraOnline, db } from '../db'
import { MODEL_VERSION } from '../eventResponse'
import { hasFault } from '../faults'
import { apiPath, authed } from '../utils'

/**
 * `GET /agents/status`, backend gibi:
 * - Gözcü dedektörden okunur: `streams` çevrimiçi kamera sayısı; dedektöre ulaşılamazsa `down` ve
 *   `null`. `model` en son olayın modeli. Mock dedektörü fps bildirmez (`null`, uydurma sayı yok).
 * - Gemini yoksa (`llm-down`) Mevzuat ve Koordinatör `down`.
 * - `decisions_today` bugün kaydedilen analiz sayısı, `last_decision` en son analiz.
 * - `busy` gönderilmez (backend henüz göndermiyor).
 */
export const agentHandlers = [
  http.get(
    apiPath('/agents/status'),
    authed(() => {
      const now = new Date()
      const detectorDown = hasFault('detector-down')
      const llmState = hasFault('llm-down') ? 'down' : 'idle'
      const streams = detectorDown ? null : db.cameras.filter((c) => cameraOnline(c)).length
      const zones = db.zones.filter((z) => z.is_active).length
      const analyses = [...db.analyses].map(([event_id, a]) => ({ event_id, ...a }))
      const last = analyses.reduce<(typeof analyses)[number] | null>(
        (latest, a) => (!latest || a.at > latest.at ? a : latest),
        null,
      )

      const body: AgentsStatus = {
        agents: [
          {
            name: 'watcher',
            state: detectorDown ? 'down' : 'idle',
            model: db.events.length > 0 ? MODEL_VERSION : null,
            stats: { streams, fps: null, ms_per_frame: null },
          },
          { name: 'regulation', state: llmState, model: null, stats: { rules: null, zones } },
          {
            name: 'coordinator',
            state: llmState,
            model: null,
            stats: {
              decisions_today: analyses.filter((a) => isSameDay(new Date(a.at), now)).length,
            },
          },
        ],
        last_decision: last,
      }
      return HttpResponse.json(body)
    }),
  ),
]
