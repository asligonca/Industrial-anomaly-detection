import type { AgentName } from './event-analysis'

/**
 * `GET /agents/status` yanıtı. Bilinmeyen sayı `null` döner, arayüz o parçayı gizler (uydurma
 * sayı yazılmaz).
 */

/**
 * `idle`: bekliyor, `busy`: şu an bir olayı işliyor ("YANITLIYOR"; backend henüz göndermiyor),
 * `down`: çalışmıyor (Gözcü: dedektöre ulaşılamıyor; Mevzuat ve Koordinatör: Gemini anahtarı yok).
 */
export type AgentState = 'idle' | 'busy' | 'down'

interface AgentBase<Name extends AgentName, Stats> {
  name: Name
  state: AgentState
  /** Kullanılan model (Gözcü: en son olayın modeli, "yolo11s-helmet-v1"); bilinmiyorsa `null`. */
  model: string | null
  stats: Stats
}

export type WatcherAgent = AgentBase<
  'watcher',
  {
    /** Dedektörün çevrimiçi bildirdiği kamera sayısı; dedektöre ulaşılamazsa `null`. */
    streams: number | null
    /** Ortalama; dedektöre ulaşılamazsa `null`. */
    fps: number | null
    /** Backend şimdilik `null`. */
    ms_per_frame: number | null
  }
>

export type RegulationAgent = AgentBase<
  'regulation',
  {
    /** Backend şimdilik `null`. */
    rules: number | null
    /** Aktif bölge */
    zones: number | null
  }
>

export type CoordinatorAgent = AgentBase<
  'coordinator',
  {
    /**
     * Bugün (tesis saatiyle) kaydedilen analiz sayısı; bugünkü olay sayısı değil. Analiz olay
     * ilk açıldığında üretilir.
     */
    decisions_today: number | null
  }
>

export type AgentStatus = WatcherAgent | RegulationAgent | CoordinatorAgent

export interface AgentsStatus {
  /** Hat sırasıyla: Gözcü -> İSG Mevzuat -> Koordinatör */
  agents: AgentStatus[]
  /** En son kaydedilen analiz (`at`: kaydedildiği an); hiç yoksa `null`. */
  last_decision: { event_id: number; at: string; total_ms: number } | null
}
